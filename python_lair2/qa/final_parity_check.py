#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""2.2.0 regression gates: real disk duplication, exact action methods, optional Qt."""
from __future__ import annotations

import ast
import codecs
import importlib.util
import os
import sys
from pathlib import Path
import stat
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

# Reuse the existing development helpers without changing application imports.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import document_integrity_check as base
import editor_unicode_check as unicode_checks
import file_lifecycle_check as lifecycle
from python_lair2.services import file_io as io


Controller, CTX = base.actual_class("controllers/file_actions.py", "FileActionsController", {
    "duplicate_module", "duplicate_editor_module", "_duplicate_script", "_regular_state",
    "_editor_page", "_normalise_script_name", "_warn", "_request_rescan",
})
CTX.update(QInputDialog=lifecycle.Input, QMessageBox=lifecycle.Box,
           current_file_state=io.current_file_state, FileStateChangedError=io.FileStateChangedError,
           read_regular_file=io.read_regular_file, path_lexists=io.path_lexists,
           duplicate_regular_file=io.duplicate_regular_file)


class DuplicateTests(unittest.TestCase):
    def setUp(self):
        env = self.env = lifecycle.Lifecycle()
        env.setUp()
        self.addCleanup(env.doCleanups)
        self.root, self.path, self.module, self.page = env.root, env.path, env.module, env.page
        self.destination = self.root / "sample-copy.py"
        self.actions = Controller()
        self.actions.__dict__.update(env.actions.__dict__)
        lifecycle.Input.name = self.destination.name
        self.baseline = self.page.file_disk_snapshot
        self.old_bytes = self.path.read_bytes()

    def assert_original_unchanged(self):
        self.assertEqual(self.path.read_bytes(), self.old_bytes)
        self.assertEqual(self.page.file_disk_snapshot, self.baseline)
        self.assertIs(self.env.states.get(self.path, exact=True).editor_page, self.page)
        self.assertEqual(self.module.path, self.path)
        self.assertFalse(list(self.root.glob(".python-lair-duplicate-*")))

    def change_disk(self):
        old = self.path.stat()
        self.path.write_bytes(codecs.BOM_UTF8+b"print(9)\r\n")
        os.utime(self.path, ns=(old.st_atime_ns, old.st_mtime_ns))

    def test_dirty_editor_copy_preserves_format_and_state(self):
        self.env.dirty()
        os.chmod(self.path, 0o750)
        self.baseline = self.page.file_disk_snapshot = self.page._current_disk_snapshot(self.path)
        self.assertEqual(self.actions.duplicate_editor_module(self.module), self.destination)
        self.assertEqual(self.destination.read_bytes(), codecs.BOM_UTF8+b"print(2)\r\n")
        self.assertTrue(self.page.editor.is_modified)
        self.assertTrue(self.module.dirty)
        self.assert_original_unchanged()
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(self.destination.stat().st_mode), 0o750)
        self.assertEqual(len(self.env.rescans), 1)

    def test_saved_disk_copy_does_not_use_dirty_cached_editor(self):
        self.env.dirty()
        self.assertEqual(self.actions.duplicate_module(self.module), self.destination)
        self.assertEqual(self.destination.read_bytes(), self.old_bytes)
        self.assertTrue(self.page.editor.is_modified)
        self.assert_original_unchanged()

    def test_clean_editor_copy_preserves_original(self):
        self.assertEqual(self.actions.duplicate_editor_module(self.module), self.destination)
        self.assertEqual(self.destination.read_bytes(), self.old_bytes)
        self.assertFalse(self.page.editor.is_modified)
        self.assert_original_unchanged()
        self.assertEqual(self.page.file_bom, codecs.BOM_UTF8)

    def test_external_change_requires_consent(self):
        self.env.dirty(); self.change_disk()
        self.assertIsNone(self.actions.duplicate_editor_module(self.module))
        self.assertFalse(self.destination.exists())
        lifecycle.Box.choice = "Yes"
        self.assertEqual(self.actions.duplicate_editor_module(self.module), self.destination)
        self.assertEqual(self.destination.read_bytes(), codecs.BOM_UTF8+b"print(2)\r\n")
        self.assertEqual(self.path.read_bytes(), codecs.BOM_UTF8+b"print(9)\r\n")
        self.assertEqual(self.page.file_disk_snapshot, self.baseline)
        self.assertTrue(self.page.editor.is_modified)

    def test_second_change_after_confirmation_refused(self):
        self.change_disk(); lifecycle.Box.choice = "Yes"
        lifecycle.Input.on_get = lambda: self.path.write_bytes(b"second change")
        self.assertIsNone(self.actions.duplicate_editor_module(self.module))
        self.assertFalse(self.destination.exists())

    def test_source_changes_during_filename_dialog_disk_copy_refused(self):
        lifecycle.Input.on_get = self.change_disk
        self.assertIsNone(self.actions.duplicate_module(self.module))
        self.assertFalse(self.destination.exists())

    def test_cancel_filename(self):
        lifecycle.Input.accepted = False
        self.assertIsNone(self.actions.duplicate_editor_module(self.module))
        self.assertFalse(self.destination.exists())
        self.assert_original_unchanged()

    def test_unencodable_buffer(self):
        self.page.file_encoding = "ascii"; self.page.file_bom = b""
        self.page.editor.text = "😀"
        self.assertIsNone(self.actions.duplicate_editor_module(self.module))
        self.assertFalse(self.destination.exists())

    def test_recovery_and_missing_buffer_refused(self):
        self.page._recovery_text = "recovery"
        self.assertIsNone(self.actions.duplicate_editor_module(self.module))
        self.page._recovery_text = None
        self.module.scan_missing = True
        self.assertIsNone(self.actions.duplicate_editor_module(self.module))
        self.assertFalse(self.destination.exists())

    def test_stale_module_or_replaced_page_refused(self):
        stale = base.module_for(self.path)
        self.assertIsNone(self.actions.duplicate_editor_module(stale))
        lifecycle.Input.on_get = lambda: setattr(self.env.state, "editor_page", object())
        self.assertIsNone(self.actions.duplicate_editor_module(self.module))
        self.assertFalse(self.destination.exists())

    def test_invalid_name_and_self_destination(self):
        for name in ("../outside.py", self.path.name, "sub/copy.py"):
            lifecycle.Input.name = name
            self.assertIsNone(self.actions.duplicate_editor_module(self.module))
        self.assertEqual(self.path.read_bytes(), self.old_bytes)

    def test_existing_and_registered_missing_destination(self):
        self.destination.write_bytes(b"existing")
        self.assertIsNone(self.actions.duplicate_editor_module(self.module))
        self.assertEqual(self.destination.read_bytes(), b"existing")
        self.destination.unlink()
        self.env.repo.add(base.module_for(self.destination))
        self.assertIsNone(self.actions.duplicate_editor_module(self.module))
        self.assertFalse(self.destination.exists())

    @unittest.skipUnless(hasattr(os, "symlink"), "symlinks unavailable")
    def test_dangling_destination_symlink_refused(self):
        try: self.destination.symlink_to(self.root/"missing.py")
        except OSError as error: self.skipTest(str(error))
        self.assertIsNone(self.actions.duplicate_editor_module(self.module))
        self.assertTrue(self.destination.is_symlink())
        self.assertFalse((self.root/"missing.py").exists())

    def test_destination_race_no_clobber(self):
        install = io.install_new_file_from_temp
        def race(temp, dest):
            dest.write_bytes(b"new external file")
            install(temp, dest)
        with patch.object(io, "install_new_file_from_temp", side_effect=race):
            self.assertIsNone(self.actions.duplicate_editor_module(self.module))
        self.assertEqual(self.destination.read_bytes(), b"new external file")
        self.assert_original_unchanged()

    def test_source_change_during_staging_aborts_and_cleans_up(self):
        verify = io._stable_file_digest
        def changed(path, expected):
            if path.name.startswith(".python-lair-duplicate-"):
                self.path.write_bytes(b"changed during staging")
            return verify(path, expected)
        with patch.object(io, "_stable_file_digest", side_effect=changed):
            self.assertIsNone(self.actions.duplicate_editor_module(self.module))
        self.assertFalse(self.destination.exists())
        self.assertFalse(list(self.root.glob(".python-lair-duplicate-*")))

    def test_exclusive_install_fallback_preserves_bytes(self):
        with patch.object(io.os, "link", side_effect=OSError("no hardlinks")):
            self.assertEqual(self.actions.duplicate_module(self.module), self.destination)
        self.assertEqual(self.destination.read_bytes(), self.old_bytes)
        self.assert_original_unchanged()

    def test_large_disk_copy_without_editor_size_limit(self):
        with self.path.open("wb") as f:
            f.truncate(26*1024*1024)
        # The saved-file route is intentionally independent of the editor size cap.
        with patch.object(io, "read_regular_file", side_effect=AssertionError("must stream")):
            self.assertEqual(self.actions.duplicate_module(self.module), self.destination)
        self.assertEqual(self.destination.stat().st_size, self.path.stat().st_size)
        self.assertEqual(io._stable_file_digest(self.destination, io.current_file_state(self.destination)),
                         io._stable_file_digest(self.path, io.current_file_state(self.path)))


class Action:
    def __init__(self): self.enabled = True; self.checked = False
    def setEnabled(self, value): self.enabled = value
    def blockSignals(self, value): pass
    def setChecked(self, value): self.checked = value
    def setReadOnly(self, value): self.read_only = value


Page, PAGE_NS = base.actual_class("widgets/editor_page.py", "EditorPage", {
    "_sync_mutation_actions", "_emit_undo_redo_state", "toggle_view_only", "_update_cursor_position",
})
PAGE_NS.update(QMessageBox=lifecycle.Box)
Main, _ = base.actual_class("widgets/main_window.py", "MainWindow", {
    "_sync_editor_mutation_actions", "_on_editor_history_changed", "_duplicate_current",
})


class ActionTests(unittest.TestCase):
    def setUp(self):
        self.page = Page()
        self.history = SimpleNamespace(undo=False, redo=False)
        self.doc = SimpleNamespace(isUndoAvailable=lambda: self.history.undo,
                                   isRedoAvailable=lambda: self.history.redo)
        self.read = False
        self.page.editor = SimpleNamespace(isReadOnly=lambda: self.read, document=lambda: self.doc,
                                           set_view_only=lambda v: setattr(self, "read", v))
        self.page.view_only = False
        self.page._recovery_text = None
        self.page.status_message = base.Signal()
        self.page.preferences_changed = base.Signal()
        self.page.undo_redo_changed = base.Signal()
        self.main = Main()
        self.main._current_page = lambda: self.page
        self.page_actions = ("undo_action", "redo_action", "cut_action", "paste_action", "delete_action",
                             "comment_action", "delete_line_action", "duplicate_line_action", "replace_action",
                             "replace_all_action", "view_only_action", "replace_input")
        self.main_actions = ("undo_action", "redo_action", "cut_action", "paste_action", "delete_text_action",
                             "comment_action", "delete_line_action", "duplicate_line_action",
                             "replace_current_action", "replace_all_action", "view_only_action")
        for name in self.page_actions: setattr(self.page, name, Action())
        for name in self.main_actions: setattr(self.main, name, Action())
        lifecycle.Box.choice = "Yes"
        lifecycle.Box.on_exec = None

    def test_initial_history_reflects_document(self):
        self.page._sync_mutation_actions()
        self.assertFalse(self.page.undo_action.enabled)
        self.assertFalse(self.page.redo_action.enabled)
        self.history.undo = True
        self.page._emit_undo_redo_state()
        self.assertTrue(self.page.undo_action.enabled)

    def test_view_only_toggle_rechecks_history(self):
        self.history.redo = True
        self.page.toggle_view_only(True)
        self.assertTrue(self.read)
        self.assertFalse(self.page.redo_action.enabled)
        self.assertFalse(self.page.cut_action.enabled)
        self.page.toggle_view_only(False)
        self.assertFalse(self.read)
        self.assertFalse(self.page.undo_action.enabled)
        self.assertTrue(self.page.redo_action.enabled)
        self.assertTrue(self.page.cut_action.enabled)

    def test_cancel_disable_view_only_keeps_protection(self):
        self.page.toggle_view_only(True)
        lifecycle.Box.choice = "No"
        self.page.toggle_view_only(False)
        self.assertTrue(self.read)
        self.assertTrue(self.page.view_only)
        self.assertFalse(self.page.cut_action.enabled)

    def test_background_history_cannot_enable_active_protected_editor(self):
        self.page.view_only = self.read = True
        self.main._on_editor_history_changed(True, True)
        self.assertFalse(self.main.undo_action.enabled)
        self.assertFalse(self.main.redo_action.enabled)
        self.assertFalse(self.main.delete_line_action.enabled)
        self.assertTrue(self.main.view_only_action.checked)

    def test_background_history_cannot_disable_available_active_history(self):
        self.history.undo = True
        self.main._on_editor_history_changed(False, False)
        self.assertTrue(self.main.undo_action.enabled)
        self.assertFalse(self.main.redo_action.enabled)

    def test_recovery_disables_mutation_and_view_toggle(self):
        self.page._recovery_text = "recovery"
        self.page._sync_mutation_actions()
        self.main._sync_editor_mutation_actions()
        self.assertFalse(self.main.cut_action.enabled)
        self.assertFalse(self.page.cut_action.enabled)
        self.assertFalse(self.main.view_only_action.enabled)
        self.assertTrue(self.main.view_only_action.checked)
        self.assertFalse(self.page.view_only_action.enabled)
        self.assertTrue(self.page.view_only_action.checked)
        self.assertTrue(self.page.replace_input.read_only)

    def test_no_editor_disables_actions(self):
        self.main._current_page = lambda: None
        self.main._on_editor_history_changed(True, True)
        for name in self.main_actions: self.assertFalse(getattr(self.main, name).enabled)

    def test_current_duplicate_dispatches_editor_route(self):
        module=object(); calls=[]
        self.main._current_module=lambda:module
        self.main.file_actions=SimpleNamespace(duplicate_editor_module=lambda m:calls.append(m))
        self.main._duplicate_current()
        self.assertEqual(calls, [module])

    def test_total_characters_independent_of_cursor(self):
        e=unicode_checks.editor_for("a😀\nxy",start=0)
        p=unicode_checks.page_for(e)
        p._update_cursor_position()
        self.assertEqual(p.position_label.text, "Ln 1/2, Col 1, Char 6")
        cursor=e.textCursor(); cursor.setPosition(3); e.setTextCursor(cursor)
        p._update_cursor_position()
        self.assertEqual(p.position_label.text, "Ln 1/2, Col 3, Char 6")

    def test_loaded_bom_visible(self):
        env=base.IntegrityTests(); env.setUp(); self.addCleanup(env.doCleanups)
        self.assertTrue(env.page.load_from_disk())
        self.assertEqual(env.page.encoding_status_label.text, "UTF-8 BOM")
        env.path.write_bytes(b"print(1)\n")
        self.assertTrue(env.page.load_from_disk())
        self.assertEqual(env.page.encoding_status_label.text, "UTF-8")


class FakeEditor:
    def __init__(self):
        self.read_only=True
        self.view_only_edit_attempt=base.Signal()
        self.go_to_line_requested=base.Signal()
        self.calls=[]
    def isReadOnly(self): return self.read_only
    def undo(self): self.calls.append("undo")
    def redo(self): self.calls.append("redo")
    def cut(self): self.calls.append("cut")
    def keyPressEvent(self, event): self.calls.append("key")
    def _is_mutating_key_event(self, event): return False

editor_source=base.ROOT/"python_lair2/widgets/code_editor.py"
tree=ast.parse(editor_source.read_bytes())
node=next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name=="CodeEditor")
node.bases=[ast.Name(id="FakeEditor",ctx=ast.Load())]
node.body=[n for n in node.body if isinstance(n, ast.FunctionDef) and n.name in {"keyPressEvent","undo","redo","cut"}]
qt=SimpleNamespace(Key=SimpleNamespace(Key_G=1, Key_Insert=2),
                   KeyboardModifier=SimpleNamespace(ControlModifier=1,NoModifier=0,KeypadModifier=2))
ns=dict(FakeEditor=FakeEditor,Qt=qt,QKeyEvent=object)
exec(compile(ast.fix_missing_locations(ast.Module(body=[node],type_ignores=[])),str(editor_source),"exec"),ns)
GuardedEditor=ns["CodeEditor"]


class DirectActionTests(unittest.TestCase):
    def test_programmatic_cut_undo_redo_read_only(self):
        e=GuardedEditor()
        for method in ("cut","undo","redo"): getattr(e,method)()
        self.assertEqual(e.calls,[])
        self.assertEqual(len(e.view_only_edit_attempt.calls),3)
        e.read_only=False
        for method in ("cut","undo","redo"): getattr(e,method)()
        self.assertEqual(e.calls,["cut","undo","redo"])

    def test_ctrl_g_before_read_only_guard(self):
        e=GuardedEditor()
        e.keyPressEvent(SimpleNamespace(modifiers=lambda:1,key=lambda:1))
        self.assertEqual(len(e.go_to_line_requested.calls),1)
        self.assertFalse(e.calls)


@unittest.skipUnless(importlib.util.find_spec("PyQt6"), "PyQt6 unavailable: native acceptance outstanding")
class NativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
        from PyQt6.QtWidgets import QApplication
        cls.app=QApplication.instance() or QApplication([])

    def test_native_read_only_direct_mutations_and_go_to(self):
        from PyQt6.QtCore import Qt
        from PyQt6.QtTest import QTest
        from python_lair2.widgets.code_editor import CodeEditor
        editor=CodeEditor(); editor.load_text("a😀")
        editor.selectAll(); editor.set_view_only(True)
        goto=[]; editor.go_to_line_requested.connect(lambda:goto.append(True))
        editor.cut(); editor.undo(); editor.redo()
        QTest.keyClick(editor,Qt.Key.Key_G,Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(editor.toPlainText(),"a😀")
        self.assertEqual(goto,[True])

    def test_native_status_and_history(self):
        from python_lair2.models.module_repository import ModuleRepository
        from python_lair2.services.config_service import ConfigService
        from python_lair2.widgets.editor_page import EditorPage
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); path=root/"a.py"; path.write_bytes(codecs.BOM_UTF8+"a😀".encode())
            repo=ModuleRepository(); module=base.module_for(path); repo.add(module)
            config=ConfigService(root/"config.json")
            page=EditorPage(module,repo,config)
            self.assertTrue(page.load_from_disk())
            self.assertIn("Char 3",page.position_label.text())
            self.assertEqual(page.encoding_status_label.text(),"UTF-8 BOM")
            self.assertFalse(page.undo_action.isEnabled())
            from PyQt6.QtGui import QTextCursor
            page.editor.moveCursor(QTextCursor.MoveOperation.End)
            page.editor.insertPlainText("x")
            self.assertIn("Char 4",page.position_label.text())
            self.assertTrue(page.undo_action.isEnabled())
            page.toggle_view_only(True)
            self.assertFalse(page.undo_action.isEnabled())


if __name__=="__main__":
    unittest.main(verbosity=2)
