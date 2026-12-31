#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless 2.1.4 regression checks of actual methods and real file I/O.

The small stand-ins model dialog choices and Qt signals; no native Qt interaction
is claimed. Run from any directory with python -B.
"""
from __future__ import annotations

import ast
import codecs
from contextlib import contextmanager
import hashlib
import io
import locale
import os
from pathlib import Path
import sys
import tempfile
import tokenize
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from python_lair2.models.module import Module
from python_lair2.utf16_positions import Utf16Offsets, utf16_length
from python_lair2.services.file_io import (
    FileSnapshot, FileStateChangedError, FileTooLargeError, UnsupportedFileError,
    absolute_user_path, current_file_state, fsync_directory,
    install_new_file_from_temp, path_lexists, read_regular_file, validated_symlink_target,
)


class Signal:
    def __init__(self, *args):
        self.calls = []
    def emit(self, *args):
        self.calls.append(args)


class Box:
    Icon = SimpleNamespace(Warning=1)
    ButtonRole = SimpleNamespace(AcceptRole=1, ActionRole=2, DestructiveRole=3)
    StandardButton = SimpleNamespace(Cancel=1, Yes=2, No=4)
    choice = "Cancel"
    on_exec = None
    messages = []
    def __init__(self, *args):
        self.buttons = []
    def setIcon(self, *args): pass
    def setWindowTitle(self, *args): pass
    def setText(self, *args): pass
    def setInformativeText(self, *args): pass
    def setDefaultButton(self, *args): pass
    def addButton(self, label, *args):
        self.buttons.append(label)
        return label
    def exec(self):
        if Box.on_exec:
            Box.on_exec()
    def clickedButton(self):
        return next((button for button in self.buttons if button == Box.choice or (button == Box.StandardButton.Cancel and Box.choice == "Cancel")), None)
    @staticmethod
    def question(*args): return {"Yes": Box.StandardButton.Yes, "No": Box.StandardButton.No}.get(Box.choice, Box.StandardButton.Cancel)
    @staticmethod
    def warning(*args): Box.messages.append(args[1:])
    critical = warning
    information = warning


class Picker:
    Option = SimpleNamespace(DontConfirmOverwrite=1)
    selected = ""
    @staticmethod
    def getSaveFileName(*args, **kwargs):
        return Picker.selected, ""


class Label:
    def __init__(self): self.text = ""; self.visible = False
    def setText(self, text): self.text = text
    def show(self): self.visible = True
    def hide(self): self.visible = False


class Document:
    def __init__(self, editor): self.editor = editor
    def clearUndoRedoStacks(self): pass
    def setModified(self, modified): self.editor.is_modified = modified


class Editor:
    MAX_DOCUMENT_CHARACTERS = 25_000_000
    def __init__(self, text=""):
        self.text = text
        self.is_modified = False
        self.failures = 0
        self.read_only = False
    def toPlainText(self): return self.text
    def document(self): return Document(self)
    def load_text(self, text):
        self.text = text
        if self.failures:
            self.failures -= 1
            raise MemoryError("injected")
        self.is_modified = False
    def mark_clean(self): self.is_modified = False
    def setReadOnly(self, value): self.read_only = value
    set_view_only = setReadOnly


def actual_class(relative, name, methods=None):
    """Execute original class/method AST with only Qt boundary stand-ins."""
    path = ROOT / "python_lair2" / relative
    tree = ast.parse(path.read_bytes(), filename=str(path))
    node = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == name)
    if methods is not None:
        node.bases = []
        node.body = [n for n in node.body if isinstance(n, ast.FunctionDef) and n.name in methods]
    ns = dict(globals(), QObject=object, pyqtSignal=Signal, QMessageBox=Box, QFileDialog=Picker)
    # Future annotations prevent evaluating Qt-only type hints.
    module = ast.Module(body=[ast.ImportFrom(module="__future__", names=[ast.alias(name="annotations")], level=0), node], type_ignores=[])
    exec(compile(ast.fix_missing_locations(module), str(path), "exec"), ns)
    return ns[name], ns


Repository, _ = actual_class("models/module_repository.py", "ModuleRepository", {
    "normalize_path", "add", "remove", "replace_all", "get", "set_dirty",
    "_copy_metadata", "batch_update", "_emit_counts", "_emit_counts_now", "dirty", "running",
})
Page, PAGE_NS = actual_class("widgets/editor_page.py", "EditorPage", {
    "_decode_source", "_looks_binary_text", "_detect_newline_style", "load_from_disk",
    "_default_created_file_mode", "_current_disk_snapshot", "_external_change_action",
    "_editor_payload", "_save_copy", "_write_payload", "save_to_disk",
    "confirm_reload", "_keep_editor_version",
})
Manager, _ = actual_class("controllers/editor_manager.py", "EditorManager", {"open_module", "_resolve_module"})


def module_for(path):
    return Module(path, path.name, path.stem, "", 0, 0, 0, False)


class IntegrityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root / "sample.py"
        self.path.write_bytes(codecs.BOM_UTF8 + b"print(1)\r\n")
        self.module = module_for(self.path)
        repo = self.repo = Repository()
        repo._modules = {}
        repo._batch_depth = 0
        repo._counts_pending = False
        for attr in ("module_added", "module_changed", "module_removed", "dirty_count_changed", "running_count_changed"):
            setattr(repo, attr, Signal())
        repo.add(self.module)
        self.page = Page()
        p = self.page
        p.module = self.module
        p.repository = repo
        p.editor = Editor("print(1)\n")
        p.file_encoding = "utf-8"
        p.file_bom = codecs.BOM_UTF8
        p.file_newline = "\r\n"
        p.MAX_FILE_BYTES = 25 * 1024 * 1024
        p.file_disk_snapshot = read_regular_file(self.path, p.MAX_FILE_BYTES)[1]
        p._loaded_mtime_ns = p.file_disk_snapshot.state.mtime_ns
        p._recovery_text = None
        p._ignore_document_signal = False
        p._external_change_pending = False
        p.external_banner = Label()
        p.external_label = Label()
        p.encoding_status_label = Label()
        p.status_message = Signal()
        p.saved = Signal()
        p.discard_unavailable_requested = Signal()
        p._refresh_header = lambda: None
        p._update_cursor_position = lambda: None
        p._sync_mutation_actions = lambda: None  # Qt action boundary; tested in final_parity_check.py
        p._refresh_search_highlights = lambda: None
        p.view_only = False
        self.module.loaded = True
        Box.choice = "Cancel"
        Box.on_exec = None
        Box.messages.clear()
        Picker.selected = ""
        self.addCleanup(lambda: setattr(Box, "on_exec", None))
    def dirty(self):
        self.page.editor.text = "print(2)\n"
        self.page.editor.is_modified = True
        self.repo.set_dirty(self.path, True)
    def test_scan_retains_dirty_and_loaded_pages(self):
        unused = module_for(self.root / "unused.py")
        self.repo.add(unused)
        self.dirty()
        self.repo.replace_all([])
        self.assertIs(self.repo.get(self.path), self.module)
        self.assertTrue(self.module.scan_missing)
        self.assertTrue(self.module.dirty)
        self.assertIsNone(self.repo.get(unused.path))
        self.repo.replace_all([module_for(self.path)])
        self.assertFalse(self.module.scan_missing)
        self.assertTrue(self.module.dirty)
        self.assertIs(self.repo.get(self.path), self.module)
    def test_scan_retains_clean_loaded_page(self):
        self.repo.replace_all([])
        self.assertTrue(self.module.scan_missing)
        self.assertFalse(self.module.dirty)
    def test_normal_save_preserves_bom_newline_and_mode(self):
        os.chmod(self.path, 0o700)
        self.page.file_disk_snapshot = self.page._current_disk_snapshot(self.path)
        self.dirty()
        self.assertTrue(self.page.save_to_disk())
        self.assertEqual(self.path.read_bytes(), codecs.BOM_UTF8 + b"print(2)\r\n")
        if os.name != "nt":
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o700)
        self.assertFalse(self.module.dirty)
    def test_conflict_same_size_restored_mtime_cancel(self):
        self.dirty()
        st = self.path.stat()
        self.path.write_bytes(codecs.BOM_UTF8 + b"print(9)\r\n")
        os.utime(self.path, ns=(st.st_atime_ns, st.st_mtime_ns))
        self.assertFalse(self.page._external_change_pending)
        self.assertFalse(self.page.save_to_disk())
        self.assertEqual(self.path.read_bytes(), codecs.BOM_UTF8+b"print(9)\r\n")
        self.assertTrue(self.module.dirty)
    def test_overwrite_conflict(self):
        self.dirty()
        self.path.write_bytes(b"disk change")
        Box.choice = "Overwrite"
        self.assertTrue(self.page.save_to_disk())
        self.assertEqual(self.path.read_bytes(), codecs.BOM_UTF8+b"print(2)\r\n")
    def test_second_change_invalidates_overwrite_decision(self):
        self.dirty()
        self.path.write_bytes(b"disk change")
        Box.choice = "Overwrite"
        Box.on_exec = lambda: self.path.write_bytes(b"second change")
        self.assertFalse(self.page.save_to_disk())
        self.assertEqual(self.path.read_bytes(), b"second change")
        self.assertTrue(self.module.dirty)
        self.assertFalse(list(self.root.glob(".*.tmp")))
    def test_late_digest_mismatch(self):
        self.dirty()
        expected = self.page.file_disk_snapshot
        # A mocked identity-only match plus different digest proves the last
        # comparison is against FileSnapshot, not just FileState.
        with patch.object(self.page, "_current_disk_snapshot", return_value=FileSnapshot(expected.state, "different")):
            self.assertFalse(self.page._write_payload(self.path, b"new", expected))
        self.assertEqual(self.path.read_bytes(), codecs.BOM_UTF8+b"print(1)\r\n")
        self.assertFalse(list(self.root.glob(".*.tmp")))
    def test_deleted_file_cancel_and_recreate(self):
        self.dirty()
        self.path.unlink()
        self.repo.replace_all([])
        self.assertFalse(self.page.save_to_disk())
        self.assertFalse(self.path.exists())
        Box.choice = "Recreate"
        orig = os.umask(0o077)
        try:
            self.assertTrue(self.page.save_to_disk())
        finally:
            os.umask(orig)
        self.assertEqual(self.path.read_bytes(), codecs.BOM_UTF8+b"print(2)\r\n")
        if os.name != "nt":
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertFalse(self.module.scan_missing)
    def test_recreate_collision_no_clobber(self):
        self.dirty()
        self.path.unlink()
        Box.choice = "Recreate"
        Box.on_exec = lambda: self.path.write_bytes(b"appeared")
        self.assertFalse(self.page.save_to_disk())
        self.assertEqual(self.path.read_bytes(), b"appeared")
        self.assertTrue(self.module.dirty)
    def test_copy_never_retargets_or_marks_clean(self):
        self.dirty()
        self.path.write_bytes(b"disk change")
        copy = self.root / "copy.py"
        Picker.selected = str(copy)
        Box.choice = "Save Copy"
        self.assertFalse(self.page.save_to_disk())  # original save did not happen
        self.assertEqual(copy.read_bytes(), codecs.BOM_UTF8+b"print(2)\r\n")
        self.assertEqual(self.path.read_bytes(), b"disk change")
        self.assertTrue(self.module.dirty)
    def test_copy_collision_refused(self):
        self.dirty()
        copy = self.root / "copy.py"
        copy.write_bytes(b"existing")
        Picker.selected = str(copy)
        self.assertFalse(self.page._save_copy())
        self.assertEqual(copy.read_bytes(), b"existing")
    def test_reload_failure_retains_original_buffer(self):
        self.dirty()
        original = self.page.file_disk_snapshot
        self.path.write_bytes(b"x\x00y")
        self.assertFalse(self.page.load_from_disk())
        self.assertEqual(self.page.editor.text, "print(2)\n")
        self.assertEqual(self.page.file_disk_snapshot, original)
        self.assertTrue(self.module.dirty)
    def test_reload_allocation_failure_rolls_back(self):
        self.dirty()
        self.path.write_bytes(b"print(8)\n")
        self.page.editor.failures = 1
        original = self.page.file_disk_snapshot
        self.assertFalse(self.page.load_from_disk())
        self.assertEqual(self.page.editor.text, "print(2)\n")
        self.assertEqual(self.page.file_disk_snapshot, original)
        self.assertTrue(self.page.editor.is_modified)
    def test_failed_rollback_keeps_recoverable_python_buffer(self):
        self.dirty()
        self.path.write_bytes(b"print(8)\n")
        self.page.editor.failures = 2
        self.assertFalse(self.page.load_from_disk())
        self.assertEqual(self.page._recovery_text, "print(2)\n")
        self.assertTrue(self.page.editor.read_only)
        Picker.selected = str(self.root / "recovered.py")
        self.assertFalse(self.page.save_to_disk())
        self.assertEqual((self.root / "recovered.py").read_bytes(), codecs.BOM_UTF8+b"print(2)\r\n")
        self.assertTrue(self.module.dirty)
    def test_post_write_verification_failure_leaves_dirty(self):
        self.dirty()
        original = self.page._current_disk_snapshot
        reads = 0
        def changed_after_write(path):
            nonlocal reads
            reads += 1
            if reads == 3:
                path.write_bytes(b"external change")
            return original(path)
        with patch.object(self.page, "_current_disk_snapshot", side_effect=changed_after_write):
            self.assertFalse(self.page.save_to_disk())
        self.assertTrue(self.module.dirty)
        self.assertEqual(self.path.read_bytes(), b"external change")
    def test_reload_choice_aborts_original_save(self):
        self.dirty()
        self.path.write_bytes(b"print(9)\n")
        Box.choice = "Reload"
        self.assertFalse(self.page.save_to_disk())
        self.assertFalse(self.module.dirty)
        self.assertEqual(self.page.editor.text, "print(9)\n")
    def test_missing_unknown_snapshot_requires_recreate_confirmation(self):
        self.dirty()
        self.path.unlink()
        self.page.file_disk_snapshot = None
        self.assertFalse(self.page.save_to_disk())
        self.assertFalse(self.path.exists())
    def test_keep_editor_does_not_adopt_new_digest(self):
        self.dirty()
        original = self.page.file_disk_snapshot
        self.path.write_bytes(b"disk change")
        self.page._keep_editor_version()
        self.assertEqual(self.page.file_disk_snapshot, original)
        self.assertFalse(self.page.save_to_disk())
        self.assertEqual(self.path.read_bytes(), b"disk change")
    def test_missing_close_requires_explicit_discard(self):
        self.dirty()
        self.repo.replace_all([])
        self.page.confirm_reload()
        self.assertEqual(self.page.discard_unavailable_requested.calls, [])
        Box.choice = "Yes"
        self.page.confirm_reload()
        self.assertEqual(self.page.discard_unavailable_requested.calls, [(self.module,)])
    @unittest.skipUnless(hasattr(os, "symlink"), "symlink unsupported")
    def test_replacement_link_no_overwrite_and_canonical_key(self):
        self.dirty()
        other = self.root / "other.py"
        other.write_bytes(b"other")
        self.repo.add(module_for(other))
        self.path.unlink()
        try:
            self.path.symlink_to(other)
        except OSError as error:
            self.skipTest(str(error))
        self.repo.replace_all([module_for(other)])
        self.assertIs(self.repo.get(self.path), self.module)
        Box.choice = "Overwrite"
        self.assertFalse(self.page.save_to_disk())
        self.assertEqual(other.read_bytes(), b"other")
    def test_failed_open_does_not_cache_or_switch(self):
        manager = Manager()
        manager.repository = self.repo
        manager.current_module = module_for(self.root / "previous.py")
        manager.current_folder = None
        manager.status_message = Signal()
        manager.current_module_changed = Signal()
        manager.current_folder_changed = Signal()
        manager.dashboard_shown = Signal()
        state = SimpleNamespace(editor_page=None, editor=None, page_created=False)
        manager.states = SimpleNamespace(ensure=lambda path: state)
        manager._create_editor_page = lambda module: None
        Manager.open_module.__globals__["EditorPage"] = Page
        self.assertIsNone(manager.open_module(self.module))
        self.assertIsNone(state.editor_page)
        self.assertFalse(state.page_created)
        self.assertEqual(manager.current_module.path.name, "previous.py")


if __name__ == "__main__":
    unittest.main(verbosity=2)
