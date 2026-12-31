#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""2.1.8 actual-method preflight checks with real temporary files.

Headless cases model Qt dialog decisions and launch boundaries; optional native
cases exercise a real EditorPage but do not run user scripts.
"""
from __future__ import annotations

import codecs
import importlib.util
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import document_integrity_check as base
from python_lair2.services.file_io import current_file_state, FileSnapshot, read_regular_file


class Box(base.Box):
    answer = base.Box.StandardButton.No
    questions = []
    on_question = None

    @classmethod
    def question(cls, *args):
        cls.questions.append(args[1:])
        if cls.on_question is not None:
            cls.on_question()
        return cls.answer


Page, PAGE_NS = base.actual_class("widgets/editor_page.py", "EditorPage", {
    "_decode_source", "_looks_binary_text", "_detect_newline_style", "load_from_disk",
    "_default_created_file_mode", "_current_disk_snapshot", "_external_change_action",
    "_editor_payload", "_save_copy", "_write_payload", "save_to_disk",
    "_script_action_unavailable", "_script_action_snapshot",
    "prepare_saved_script_action", "prepare_script_action", "_keep_editor_version",
})
PAGE_NS["QMessageBox"] = Box
Main, MAIN_NS = base.actual_class("widgets/main_window.py", "MainWindow", {
    "_prepare_module_for_run", "_launch_module", "_dispatch_script_editor_action",
    "_syntax_lint_check", "_clear_syntax_lint_dialog", "_close_syntax_lint_dialog", "_run_current", "_run_terminal",
})
MAIN_NS.update(EditorPage=Page, QMessageBox=Box, current_file_state=current_file_state)
Actions, ACTION_NS = base.actual_class("controllers/file_actions.py", "FileActionsController", {
    "open_external_editor", "_editor_page", "_warn", "_error",
})
ACTION_NS.update(QMessageBox=Box, current_file_state=current_file_state)


class PreflightTests(unittest.TestCase):
    def setUp(self):
        self.env = base.IntegrityTests()
        self.env.setUp()
        self.addCleanup(self.env.doCleanups)
        self.root, self.path, self.module, self.repo = (
            self.env.root, self.env.path, self.env.module, self.env.repo
        )
        self.page = Page()
        self.page.__dict__.update(self.env.page.__dict__)
        self.baseline = self.page.file_disk_snapshot
        self.entries = {self.path: SimpleNamespace(editor_page=self.page)}
        self.state_queries = []
        def state_get(path, *, exact=False):
            self.state_queries.append((path, exact))
            return self.entries.get(path)
        self.states = SimpleNamespace(get=state_get)
        self.calls, self.errors = [], []
        self.main = Main()
        self.main._closing = False
        self.main._syntax_lint_dialog = None
        self.main._syntax_lint_preparing = False
        self.main.repository = self.repo
        self.main.states = self.states
        self.main._current_module = lambda: self.module
        self.main._show_launch_error = lambda message: self.errors.append(message)
        self.main._resolved_working_directory = lambda module: self.root
        self.main._interpreter_override = lambda: "python-test"
        self.main._active_environment = lambda profile=None: {"PROFILE": profile or "Default"}
        self.main.process_manager = SimpleNamespace(
            launch=lambda path, **kw: self.record("managed", path, **kw),
            launch_in_terminal=lambda path, **kw: self.record("terminal", path, **kw),
        )
        self.main.runtime_launcher = SimpleNamespace(
            resolve_interpreter=lambda *args: ("python-test", (), "test"),
            subprocess_environment=lambda environment: environment,
            find_host_executable=lambda name: None,
        )
        self.actions = Actions()
        self.actions.repository = self.repo
        self.actions.states = self.states
        self.actions.parent_widget = None
        self.actions.status_message = base.Signal()
        self.actions.runtime_launcher = SimpleNamespace(
            open_in_external_editor=lambda path: self.record("external", path)
        )
        Box.answer = Box.StandardButton.No
        Box.on_question = None
        Box.questions.clear()
        self.addCleanup(self.reset_box)

    @staticmethod
    def reset_box():
        Box.on_question = None
        Box.questions.clear()
        base.Box.on_exec = None

    def record(self, mode, path, **kwargs):
        self.calls.append((mode, path, kwargs, path.read_bytes() if path.is_file() and path.stat().st_size < 1000 else None))
        return True

    def dirty(self):
        self.page.editor.text = "print(2)\n"
        self.page.editor.is_modified = True
        self.repo.set_dirty(self.path, True)

    def external_change(self):
        old = self.path.stat()
        self.path.write_bytes(codecs.BOM_UTF8 + b"print(9)\r\n")
        os.utime(self.path, ns=(old.st_atime_ns, old.st_mtime_ns))

    def assert_clean_matches_disk(self):
        self.assertFalse(self.page.editor.is_modified)
        self.assertEqual(self.page.file_disk_snapshot, read_regular_file(self.path, self.page.MAX_FILE_BYTES)[1])

    def test_clean_launch_unchanged(self):
        self.assertTrue(self.main._launch_module(self.module))
        self.assertEqual(self.calls[0][:2], ("managed", self.path))
        self.assertEqual(self.page.file_disk_snapshot, self.baseline)
        self.assertFalse(Box.questions)
        self.assertTrue(all(exact for _, exact in self.state_queries))

    def test_clean_same_size_restored_mtime_cancel(self):
        self.external_change()
        self.assertFalse(self.page._external_change_pending)
        self.assertFalse(self.main._launch_module(self.module))
        self.assertEqual(self.page.editor.text, "print(1)\n")
        self.assertEqual(self.page.file_disk_snapshot, self.baseline)
        self.assertTrue(self.page.external_banner.visible)
        self.assertEqual(Box.questions[-1][0], "File Changed on Disk")
        self.assertFalse(self.calls)

    def test_digest_check_not_only_metadata(self):
        different = FileSnapshot(self.baseline.state, "not-the-loaded-digest")
        with patch.object(self.page, "_current_disk_snapshot", return_value=different):
            self.assertFalse(self.page.prepare_script_action())
        self.assertEqual(self.page.file_disk_snapshot, self.baseline)
        self.assertEqual(len(Box.questions), 1)

    def test_explicit_reload_and_launch_new_displayed_text(self):
        self.external_change()
        Box.answer = Box.StandardButton.Yes
        self.assertTrue(self.main._launch_module(self.module))
        self.assertEqual(self.page.editor.text, "print(9)\n")
        self.assertEqual(self.calls[0][3], self.path.read_bytes())
        self.assert_clean_matches_disk()
        self.assertFalse(self.page.external_banner.visible)

    def test_hidden_external_banner_does_not_authorize_run(self):
        self.external_change()
        self.page._keep_editor_version()
        self.assertFalse(self.page.external_banner.visible)
        self.assertFalse(self.main._launch_module(self.module))
        self.assertTrue(Box.questions)

    def test_failed_reload_keeps_existing_buffer(self):
        self.path.write_bytes(b"x\x00y")
        Box.answer = Box.StandardButton.Yes
        self.assertFalse(self.main._launch_module(self.module))
        self.assertEqual(self.page.editor.text, "print(1)\n")
        self.assertEqual(self.page.file_disk_snapshot, self.baseline)
        self.assertFalse(self.calls)

    def test_second_change_after_reload_aborts(self):
        self.external_change()
        Box.answer = Box.StandardButton.Yes
        actual = self.page.load_from_disk
        def reload_then_change():
            ok = actual()
            self.path.write_bytes(b"print(7)\n")
            return ok
        with patch.object(self.page, "load_from_disk", side_effect=reload_then_change):
            self.assertFalse(self.main._launch_module(self.module))
        self.assertEqual(self.page.editor.text, "print(9)\n")
        self.assertTrue(self.page.external_banner.visible)
        self.assertFalse(self.calls)

    def test_new_edit_during_reload_confirmation_is_retained(self):
        self.external_change()
        Box.answer = Box.StandardButton.Yes
        Box.on_question = self.dirty
        self.assertFalse(self.page.prepare_script_action())
        self.assertEqual(self.page.editor.text, "print(2)\n")
        self.assertTrue(self.page.editor.is_modified)
        self.assertFalse(self.calls)

    def test_dirty_save_then_run_with_arguments(self):
        self.dirty()
        self.assertTrue(self.main._launch_module(
            self.module, extra_arguments=("--x", "two words"), profile="Custom",
            working_directory=self.root,
        ))
        mode, path, kw, payload = self.calls[0]
        self.assertEqual((mode,path), ("managed",self.path))
        self.assertEqual(kw, dict(extra_arguments=("--x","two words"),
                                  interpreter_override="python-test",working_directory=self.root,
                                  environment={"PROFILE":"Custom"}))
        self.assertEqual(payload, codecs.BOM_UTF8+b"print(2)\r\n")
        self.assert_clean_matches_disk()

    def test_dirty_external_conflict_cancel(self):
        self.dirty(); self.external_change()
        self.assertFalse(self.main._launch_module(self.module))
        self.assertEqual(self.page.editor.text, "print(2)\n")
        self.assertEqual(self.path.read_bytes(), codecs.BOM_UTF8+b"print(9)\r\n")
        self.assertTrue(self.page.editor.is_modified)
        self.assertFalse(self.calls)

    def test_dirty_external_conflict_overwrite_and_run(self):
        self.dirty(); self.external_change()
        base.Box.choice = "Overwrite"
        self.assertTrue(self.main._launch_module(self.module, terminal=True))
        self.assertEqual(self.calls[0][0],"terminal")
        self.assertEqual(self.calls[0][3], codecs.BOM_UTF8+b"print(2)\r\n")
        self.assert_clean_matches_disk()

    def test_dirty_reload_choice_aborts_original_action(self):
        self.dirty(); self.external_change()
        base.Box.choice = "Reload"
        self.assertFalse(self.main._launch_module(self.module))
        self.assertEqual(self.page.editor.text, "print(9)\n")
        self.assertFalse(self.calls)
        self.assertTrue(self.main._launch_module(self.module))
        self.assert_clean_matches_disk()

    def test_save_copy_aborts_and_never_retargets(self):
        self.dirty(); self.external_change()
        copy = self.root/"copy.py"
        base.Picker.selected = str(copy)
        base.Box.choice = "Save Copy"
        self.assertFalse(self.main._launch_module(self.module))
        self.assertEqual(copy.read_bytes(), codecs.BOM_UTF8+b"print(2)\r\n")
        self.assertEqual(self.module.path, self.path)
        self.assertTrue(self.page.editor.is_modified)
        self.assertFalse(self.calls)

    def test_save_failure_blocks_launch_and_external_editor(self):
        self.dirty()
        with patch.object(self.page, "save_to_disk", return_value=False) as save:
            self.assertFalse(self.main._launch_module(self.module))
            self.assertFalse(self.actions.open_external_editor(self.module))
        self.assertEqual(save.call_count, 2)
        self.assertFalse(self.calls)

    def test_post_save_disk_change_requires_new_resolution(self):
        self.dirty()
        real = self.page.save_to_disk
        def save_then_change():
            ok = real()
            self.path.write_bytes(b"print(6)\n")
            return ok
        with patch.object(self.page, "save_to_disk", side_effect=save_then_change):
            self.assertFalse(self.main._launch_module(self.module))
        self.assertEqual(self.page.editor.text,"print(2)\n")
        self.assertEqual(len(Box.questions),1)
        self.assertFalse(self.calls)

    def test_missing_clean_and_dirty_do_not_implicitly_recreate(self):
        self.path.unlink()
        self.assertFalse(self.main._launch_module(self.module))
        self.dirty()
        with patch.object(self.page,"save_to_disk",side_effect=AssertionError("no implicit recovery")):
            self.assertFalse(self.main._launch_module(self.module))
            self.assertFalse(self.actions.open_external_editor(self.module))
        self.assertFalse(self.path.exists())
        self.assertFalse(self.calls)
        self.assertTrue(self.page.editor.is_modified)

    def test_directory_and_unreadable_block(self):
        self.path.unlink(); self.path.mkdir()
        self.assertFalse(self.main._launch_module(self.module))
        self.assertFalse(self.actions.open_external_editor(self.module))
        self.path.rmdir(); self.path.write_bytes(b"print(1)\n")
        with patch.object(self.page,"_current_disk_snapshot",side_effect=PermissionError("test")):
            self.assertFalse(self.main._launch_module(self.module))
        self.assertFalse(self.calls)

    def test_read_size_and_memory_failure_block_loaded_launch(self):
        self.page.MAX_FILE_BYTES=4
        self.assertFalse(self.main._launch_module(self.module))
        with patch.object(self.page,"_current_disk_snapshot",side_effect=MemoryError):
            self.assertFalse(self.main._launch_module(self.module))
        self.assertFalse(self.calls)

    @unittest.skipUnless(hasattr(os,"symlink") and os.name!="nt","POSIX symlink test")
    def test_replacement_symlink_rejected(self):
        target=self.root/"target.py"
        target.write_bytes(self.path.read_bytes())
        self.path.unlink(); self.path.symlink_to(target)
        self.assertFalse(self.main._launch_module(self.module))
        self.assertEqual(self.page.file_disk_snapshot,self.baseline)
        self.assertFalse(Box.questions)
        self.assertFalse(self.calls)

    def test_recovery_and_no_verified_baseline_block(self):
        self.page._recovery_text="recover this"
        with patch.object(self.page,"save_to_disk",side_effect=AssertionError("no implicit recovery")):
            self.assertFalse(self.main._launch_module(self.module))
            self.assertFalse(self.actions.open_external_editor(self.module))
        self.page._recovery_text=None
        self.page.file_disk_snapshot=None
        self.assertFalse(self.main._launch_module(self.module))
        self.assertFalse(self.actions.open_external_editor(self.module))
        self.assertFalse(self.calls)

    def test_view_only_clean_script_can_run(self):
        self.page.view_only=True
        self.page.editor.read_only=True
        self.assertTrue(self.main._launch_module(self.module))
        self.assert_clean_matches_disk()

    def test_unopened_card_is_not_loaded_or_hashed_or_size_capped(self):
        self.entries.clear()
        self.module.loaded=False
        with self.path.open("wb") as f:
            f.truncate(self.page.MAX_FILE_BYTES+1)
        with patch.object(self.page,"prepare_script_action",side_effect=AssertionError("no editor")):
            self.assertTrue(self.main._launch_module(self.module))
            self.assertTrue(self.actions.open_external_editor(self.module))
        self.assertEqual([x[0] for x in self.calls],["managed","external"])
        self.assertFalse(self.module.loaded)

    def test_unopened_invalid_path_and_dirty_without_page(self):
        self.entries.clear()
        self.module.loaded=False
        self.repo.set_dirty(self.path,True)
        self.assertFalse(self.main._launch_module(self.module))
        self.assertFalse(self.actions.open_external_editor(self.module))
        self.repo.set_dirty(self.path,False)
        self.path.unlink()
        self.assertFalse(self.main._launch_module(self.module))
        self.assertFalse(self.actions.open_external_editor(self.module))
        self.assertFalse(self.calls)

    def test_stale_module_identity(self):
        stale=base.module_for(self.path)
        self.assertFalse(self.main._launch_module(stale))
        self.assertFalse(self.actions.open_external_editor(stale))
        self.assertFalse(self.calls)

    def test_replaced_page_after_preflight_aborts(self):
        def swap():
            self.entries[self.path].editor_page=object()
            return True
        with patch.object(self.page,"prepare_script_action",side_effect=swap):
            self.assertFalse(self.main._launch_module(self.module))
        self.entries[self.path].editor_page=self.page
        with patch.object(self.page,"prepare_saved_script_action",side_effect=swap):
            self.assertFalse(self.actions.open_external_editor(self.module))
        self.assertFalse(self.calls)

    def test_managed_terminal_elevated_routes_same_gate(self):
        self.external_change()
        for options in ({},{"terminal":True},{"terminal":True,"elevated":True}):
            self.assertFalse(self.main._launch_module(self.module,**options))
        self.assertFalse(self.calls)
        Box.answer=Box.StandardButton.Yes
        self.assertTrue(self.main._launch_module(self.module,terminal=True,elevated=True))
        self.assertEqual(self.calls[0][0],"terminal")
        self.assertTrue(self.calls[0][2]["elevated"])

    def test_syntax_check_does_not_spawn_on_conflict(self):
        self.external_change()
        with patch.dict(MAIN_NS, {"SyntaxLintDialog": lambda *a, **kw: self.fail("must not check stale disk")}):
            self.main._syntax_lint_check()
        self.assertTrue(Box.questions)
        self.assertFalse(self.calls)
        self.assertIsNone(self.main._syntax_lint_dialog)

    def test_syntax_check_receives_verified_saved_path_and_settings(self):
        self.dirty()
        launched = []
        class RecordingDialog:
            def __init__(dialog, parent, **kwargs):
                dialog.finished = SimpleNamespace(connect=lambda fn: None)
                dialog.destroyed = SimpleNamespace(connect=lambda fn: None)
                dialog.kwargs = kwargs
                dialog.visible = False
            def show(dialog):
                dialog.visible = True
            def begin(dialog):
                self.assertTrue(dialog.visible)
                launched.append((dialog.kwargs, self.path.read_bytes()))
        with patch.dict(MAIN_NS, {"SyntaxLintDialog": RecordingDialog}):
            self.main._syntax_lint_check()
        self.assertEqual(len(launched), 1)
        kwargs, payload = launched[0]
        args = kwargs["syntax_command"]
        self.assertEqual(args[0], "python-test")
        self.assertEqual(args[-1], str(self.path))
        self.assertIn("compile(s,sys.argv[1],'exec')", args[2])
        self.assertEqual(kwargs["working_directory"], self.root)
        self.assertEqual(kwargs["environment"], {"PROFILE":"Default"})
        self.assertIsNone(kwargs["lint_command"])
        self.assertEqual(payload, codecs.BOM_UTF8+b"print(2)\r\n")

    def test_failed_open_dispatch_does_not_act_on_previous_selection(self):
        called=[]
        self.main.editor_manager=SimpleNamespace(open_module=lambda module:None)
        self.main._dispatch_script_editor_action(self.module,lambda:called.append(1))
        self.assertFalse(called)
        self.main.editor_manager.open_module=lambda module:self.page
        self.main._dispatch_script_editor_action(self.module,lambda:called.append(1))
        self.assertEqual(called,[1])
        self.main._current_module=lambda:None
        self.main._dispatch_script_editor_action(self.module,lambda:called.append(2))
        self.assertEqual(called,[1])

    def test_external_editor_dirty_saved_first(self):
        self.dirty()
        self.assertTrue(self.actions.open_external_editor(self.module))
        self.assertEqual(self.calls[0][0],"external")
        self.assertEqual(self.calls[0][3],codecs.BOM_UTF8+b"print(2)\r\n")
        self.assert_clean_matches_disk()

    def test_external_editor_clean_changed_disk_is_not_forced_to_reload(self):
        self.external_change()
        self.assertTrue(self.actions.open_external_editor(self.module))
        self.assertFalse(Box.questions)
        self.assertEqual(self.page.file_disk_snapshot,self.baseline)
        self.assertEqual(self.page.editor.text,"print(1)\n")
        self.assertEqual(self.calls[0][3],codecs.BOM_UTF8+b"print(9)\r\n")

    def test_external_editor_dirty_conflict_save_copy_aborts(self):
        self.dirty(); self.external_change()
        base.Picker.selected=str(self.root/"copy.py")
        base.Box.choice="Save Copy"
        self.assertFalse(self.actions.open_external_editor(self.module))
        self.assertTrue((self.root/"copy.py").exists())
        self.assertFalse(self.calls)
        self.assertTrue(self.page.editor.is_modified)

    def test_external_editor_dirty_conflict_reload_aborts(self):
        self.dirty(); self.external_change()
        base.Box.choice="Reload"
        self.assertFalse(self.actions.open_external_editor(self.module))
        self.assertFalse(self.calls)
        self.assertEqual(self.page.editor.text,"print(9)\n")


@unittest.skipUnless(importlib.util.find_spec("PyQt6"),"PyQt6 unavailable: native acceptance outstanding")
class NativeQtPreflightTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
        from PyQt6.QtWidgets import QApplication
        cls.app=QApplication.instance() or QApplication([])

    def setUp(self):
        from python_lair2.models.module import Module
        from python_lair2.models.module_repository import ModuleRepository
        from python_lair2.services.config_service import ConfigService
        from python_lair2.widgets.editor_page import EditorPage
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.path=self.root/"sample.py"
        self.path.write_bytes(b"print(1)\n")
        self.repo=ModuleRepository()
        module=self.repo.add(Module(self.path,self.path.name,self.path.stem,"",0,0,0,False))
        self.page=EditorPage(module,self.repo,ConfigService(self.root/"config.json"))
        self.addCleanup(self.page.deleteLater)
        self.assertTrue(self.page.load_from_disk())

    def test_actual_reload_cancel_then_accept(self):
        from PyQt6.QtWidgets import QMessageBox
        self.path.write_bytes(b"print(9)\n")
        with patch.object(QMessageBox,"question",return_value=QMessageBox.StandardButton.No):
            self.assertFalse(self.page.prepare_script_action())
        self.assertEqual(self.page.editor.toPlainText(),"print(1)\n")
        with patch.object(QMessageBox,"question",return_value=QMessageBox.StandardButton.Yes):
            self.assertTrue(self.page.prepare_script_action())
        self.assertEqual(self.page.editor.toPlainText(),"print(9)\n")

    def test_actual_dirty_save_and_snapshot(self):
        from PyQt6.QtGui import QTextCursor
        self.page.editor.moveCursor(QTextCursor.MoveOperation.End)
        self.page.editor.insertPlainText("# edited")
        self.assertTrue(self.page.editor.is_modified)
        self.assertTrue(self.page.prepare_script_action())
        self.assertFalse(self.page.editor.is_modified)
        self.assertEqual(self.path.read_bytes(),b"print(1)\n# edited")


if __name__=="__main__":
    unittest.main(verbosity=2)
