#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless regression checks for 2.1.5; real filesystem, explicit Qt stand-ins."""
from __future__ import annotations

import errno
import os
from pathlib import Path
import shutil
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import document_integrity_check as base
from python_lair2.services import file_io as io

class Signal(base.Signal):
    def __init__(self):
        super().__init__()
        self.slots = []
    def connect(self, slot):
        self.slots.append(slot)
    def emit(self, *args):
        super().emit(*args)
        for slot in tuple(self.slots):
            slot(*args)

class Input:
    name = ""
    accepted = True
    on_get = None
    @classmethod
    def getText(cls, *args, **kwargs):
        if cls.on_get:
            cls.on_get()
        return cls.name, cls.accepted

class Box(base.Box):
    def exec(self):
        if Box.on_exec:
            Box.on_exec()
    def clickedButton(self):
        return next((button for button in self.buttons if button == self.choice), None)
    @staticmethod
    def question(*args):
        if Box.on_exec:
            Box.on_exec()
        return base.Box.StandardButton.Yes if Box.choice == "Yes" else base.Box.StandardButton.No

Box.ButtonRole.RejectRole = 4
Process = SimpleNamespace(ProcessState=SimpleNamespace(NotRunning=0, Starting=1, Running=2))
def extract(relative, name, methods):
    return base.actual_class(relative, name, set(methods.split()))

Repository, REPO_NS = extract("models/module_repository.py", "ModuleRepository",
    "normalize_path add remove replace_all move_path get contains all set_dirty set_running "
    "_copy_metadata batch_update _emit_counts _emit_counts_now dirty running")
StateStore, STATE_NS = extract("models/module_state_store.py", "ModuleStateStore",
    "get move_path _on_module_path_changed _on_module_removed")
Page, PAGE_NS = extract("widgets/editor_page.py", "EditorPage",
    "_decode_source _looks_binary_text _detect_newline_style load_from_disk "
    "_default_created_file_mode _current_disk_snapshot _external_change_action "
    "_editor_payload _save_copy _write_payload save_to_disk can_close "
    "adopt_owned_file_snapshot _on_module_path_changed")
Controller, CTX = extract("controllers/file_actions.py", "FileActionsController",
    "rename_module remove_module toggle_executable move_module rename_folder remove_folder "
    "_validated_folder _folder_has_running_modules _modules_in_folder _module_is_running "
    "_editor_page _regular_state _folder_identity _operation_source _rebase_page "
    "_migrate_module _confirm_disposal _normalise_script_name _request_rescan "
    "_relative_folder _display_name _warn _error")
Manager, MANAGER_NS = extract("controllers/editor_manager.py", "EditorManager",
    "rename_folder_pages remove_folder_pages close_folder_page")
Watcher, _ = extract("services/filesystem_watcher.py", "FilesystemWatcher",
    "request_rescan _apply_snapshot")
ProcManager, PROC_NS = extract("services/process_manager.py", "ProcessManager",
    "_on_finished _is_current_process _read_output")
CTX.update({name: getattr(io, name) for name in (
    "current_file_state", "FileStateChangedError", "read_regular_file", "path_lexists",
    "rename_path_no_replace", "fsync_directory", "move_regular_file", "toggle_executable_permission")})
CTX.update(QInputDialog=Input, QMessageBox=Box, QProcess=Process, shutil=shutil, stat=__import__("stat"))

class Lifecycle(unittest.TestCase):
    def setUp(self):
        self.env = base.IntegrityTests()
        self.env.setUp()
        self.addCleanup(self.env.doCleanups)
        self.root, self.path, self.module = self.env.root, self.env.path, self.env.module
        repo = self.repo = Repository()
        repo._modules = {}
        repo._batch_depth = 0
        repo._counts_pending = False
        for n in ("module_added", "module_removed", "module_changed", "module_path_changed",
                  "dirty_count_changed", "running_count_changed"):
            setattr(repo, n, Signal())
        repo.add(self.module)
        self.page = Page()
        self.page.__dict__.update(self.env.page.__dict__, repository=repo)
        self.page._refresh_header = lambda: None
        self.state = SimpleNamespace(editor_page=self.page, process=None)
        states = self.states = StateStore()
        states.repository = repo
        states._states = {self.path:self.state}
        states.state_removed = Signal()
        repo.module_path_changed.connect(states._on_module_path_changed)
        repo.module_path_changed.connect(self.page._on_module_path_changed)
        repo.module_removed.connect(states._on_module_removed)
        action = self.actions = Controller()
        action.library_root = self.root
        action.repository = repo
        action.states = states
        action.parent_widget = None
        action.editor_manager = SimpleNamespace(
            rename_folder_pages=lambda *args: None, remove_folder_pages=lambda *args: None)
        action.watcher = SimpleNamespace(request_rescan= lambda **kw: self.rescans.append(kw))
        action._move_in_progress = False
        self.rescans = []
        for n in ("status_message", "module_renamed", "module_removed", "executable_changed",
                  "folder_renamed", "folder_removed"):
            setattr(action,n,Signal())
        self.folder = self.root / "folder"
        self.folder.mkdir()
        Input.name = ""
        Input.accepted = True
        Input.on_get = None
        Box.choice = "Cancel"
        Box.on_exec = None
        self.addCleanup(lambda: setattr(Box, 'on_exec', None))
        self.addCleanup(lambda: setattr(Input, 'on_get', None))
    def dirty(self):
        self.page.editor.text = "print(2)\n"
        self.page.editor.is_modified = True
        self.repo.set_dirty(self.module.path, True)
    def assert_rebased(self, target, dirty):
        self.assertIs(self.repo.get(target), self.module)
        self.assertIs(self.states.get(target, exact=True), self.state)
        self.assertIs(self.states.get(target, exact=True).editor_page,self.page)
        self.assertEqual(self.module.path, target)
        self.assertEqual(self.page.file_disk_snapshot, io.read_regular_file(target, self.page.MAX_FILE_BYTES)[1])
        self.assertEqual(self.page.editor.is_modified, dirty)
        self.assertEqual(self.module.dirty, dirty)
        self.assertFalse(self.page._external_change_pending)
    def add_target(self, name="sample.py"):
        path = self.folder / name
        path.write_bytes(b"target")
        module = base.module_for(path)
        self.repo.add(module)
        return path, module
    def test_clean_rename(self):
        Input.name = "new.py"
        self.assertTrue(self.actions.rename_module(self.module))
        self.assert_rebased(self.root / "new.py", False)
        self.assertFalse(self.path.exists())
        self.assertIsNone(self.states.get(self.path, exact=True))
    def test_dirty_rename_then_save_preserves_bom_ending(self):
        self.dirty()
        Input.name = "new.py"
        self.assertTrue(self.actions.rename_module(self.module))
        target = self.root / "new.py"
        self.assert_rebased(target, True)
        self.assertEqual(target.read_bytes(), b"\xef\xbb\xbfprint(1)\r\n")
        self.assertTrue(self.page.save_to_disk())
        self.assertEqual(target.read_bytes(), b"\xef\xbb\xbfprint(2)\r\n")
    def test_rename_cancel_preserves_dirty(self):
        self.dirty()
        Input.accepted = False
        self.assertFalse(self.actions.rename_module(self.module))
        self.assert_rebased(self.path, True)
    def test_rename_external_conflict_refused(self):
        self.dirty()
        self.path.write_bytes(b"external")
        Input.name = "new.py"
        self.assertFalse(self.actions.rename_module(self.module))
        self.assertEqual(self.page.editor.text, "print(2)\n")
        self.assertEqual(self.path.read_bytes(), b"external")
    def test_same_folder_no_op(self):
        self.dirty()
        self.assertTrue(self.actions.move_module(self.path,self.root))
        self.assert_rebased(self.path,True)
        self.assertEqual(self.repo.module_path_changed.calls,[])
    def test_clean_move(self):
        self.assertTrue(self.actions.move_module(self.path,self.folder))
        self.assert_rebased(self.folder / self.path.name,False)
    def test_dirty_move_then_save(self):
        self.dirty()
        self.assertTrue(self.actions.move_module(self.path,self.folder))
        target = self.folder / self.path.name
        self.assert_rebased(target,True)
        self.assertTrue(self.page.save_to_disk())
    def test_move_keep_both(self):
        target, target_module = self.add_target()
        self.dirty()
        Box.choice = "Keep Both"
        self.assertTrue(self.actions.move_module(self.path,self.folder))
        self.assert_rebased(self.folder / "sample (2).py",True)
        self.assertEqual(target.read_bytes(), b"target")
        self.assertIs(self.repo.get(target),target_module)
    def test_move_cancel_keeps_both(self):
        target, _ = self.add_target()
        self.dirty()
        self.assertFalse(self.actions.move_module(self.path,self.folder))
        self.assert_rebased(self.path,True)
        self.assertEqual(target.read_bytes(),b"target")
    def test_move_replace_atomically(self):
        target, target_module = self.add_target()
        Box.choice = "Replace"
        self.dirty()
        self.assertTrue(self.actions.move_module(self.path,self.folder))
        self.assert_rebased(target,True)
        self.assertEqual(self.repo.module_removed.calls,[(target_module,)])
    def test_failed_replace_retains_destination_and_page(self):
        target, target_module = self.add_target()
        destination_page = SimpleNamespace(can_close=lambda:True,file_disk_snapshot=None)
        state = SimpleNamespace(editor_page=destination_page, process=None)
        self.states._states[target] = state
        self.dirty()
        Box.choice = "Replace"
        with patch.object(io.os, "replace", side_effect=OSError(errno.EACCES,"injected failure")):
            self.assertFalse(self.actions.move_module(self.path,self.folder))
        self.assert_rebased(self.path,True)
        self.assertIs(self.states.get(target,exact=True).editor_page,destination_page)
        self.assertEqual(target.read_bytes(),b"target")
        self.assertFalse(self.repo.module_removed.calls)
    def test_destination_cancel_retains_both_editors(self):
        target, _ = self.add_target()
        p = SimpleNamespace(can_close=lambda:False,file_disk_snapshot=None)
        self.states._states[target] = SimpleNamespace(editor_page=p, process=None)
        self.dirty()
        Box.choice = "Replace"
        self.assertFalse(self.actions.move_module(self.path,self.folder))
        self.assert_rebased(self.path,True)
        self.assertIs(self.states.get(target,exact=True).editor_page,p)
    def test_target_changed_during_confirmation(self):
        target, _ = self.add_target()
        Box.choice = "Replace"
        Box.on_exec = lambda:target.write_bytes(b"changed")
        self.assertFalse(self.actions.move_module(self.path,self.folder))
        self.assertEqual(target.read_bytes(),b"changed")
        self.assert_rebased(self.path,False)
    def test_missing_destination_editor_protected(self):
        target, module = self.add_target()
        target.unlink()
        module.loaded = module.dirty = module.scan_missing = True
        self.assertFalse(self.actions.move_module(self.path,self.folder))
        self.assert_rebased(self.path,False)
        self.assertIs(self.repo.get(target),module)
    def test_post_rename_unverified_baseline_retained(self):
        self.dirty()
        prior = self.page.file_disk_snapshot
        Input.name = "new.py"
        original = io.rename_path_no_replace
        def changed(source,destination):
            original(source,destination)
            destination.write_bytes(b"external")
        with patch.dict(CTX,rename_path_no_replace=changed):
            self.assertTrue(self.actions.rename_module(self.module))
        self.assertEqual(self.page.file_disk_snapshot,prior)
        self.assertTrue(self.page._external_change_pending)
        self.assertTrue(self.page.editor.is_modified)
        self.assertFalse(self.page.save_to_disk())
        self.assertEqual((self.root/"new.py").read_bytes(),b"external")
    @unittest.skipUnless(hasattr(os,"fchmod"),"POSIX executable bits only")
    def test_chmod_clean_dirty_rebase_then_save(self):
        self.assertTrue(self.actions.toggle_executable(self.module))
        self.assert_rebased(self.path,False)
        self.dirty()
        self.assertTrue(self.actions.toggle_executable(self.module))
        self.assert_rebased(self.path,True)
        self.assertTrue(self.page.save_to_disk())
    @unittest.skipUnless(hasattr(os,"fchmod"),"POSIX executable bits only")
    def test_chmod_external_conflict_denied(self):
        self.dirty()
        self.path.write_bytes(b"external")
        mode=self.path.stat().st_mode
        self.assertFalse(self.actions.toggle_executable(self.module))
        self.assertEqual(self.path.stat().st_mode,mode)
        self.assertTrue(self.page.editor.is_modified)
    def test_running_and_starting_moves_blocked(self):
        self.module.running=True
        Input.name="rename.py"
        self.assertFalse(self.actions.rename_module(self.module))
        self.assertFalse(self.actions.move_module(self.path,self.folder))
        self.assertFalse(self.actions.remove_module(self.module))
        self.module.running=False
        self.state.process=SimpleNamespace(state=lambda:Process.ProcessState.Starting)
        self.assertFalse(self.actions.move_module(self.path,self.folder))
        self.state.process=SimpleNamespace(state=lambda:Process.ProcessState.NotRunning)
        self.assertFalse(self.actions.move_module(self.path,self.folder))
        self.assert_rebased(self.path,False)
    def test_remove_cancel_before_discard(self):
        self.dirty()
        self.page.can_close=lambda: self.fail("must not prompt before confirming deletion")
        self.assertFalse(self.actions.remove_module(self.module))
        self.assert_rebased(self.path,True)
    def test_remove_failed_unlink_preserves_buffer(self):
        self.dirty()
        Box.choice="Yes"
        self.page.can_close=lambda:True
        with patch.object(Path,"unlink",side_effect=OSError("injected")):
            self.assertFalse(self.actions.remove_module(self.module))
        self.assert_rebased(self.path,True)
    def test_remove_discard_success(self):
        self.dirty()
        Box.choice="Yes"
        self.page.can_close=lambda:True
        self.assertTrue(self.actions.remove_module(self.module))
        self.assertFalse(self.path.exists())
        self.assertIsNone(self.repo.get(self.path))
        self.assertIsNone(self.states.get(self.path,exact=True))
    def test_remove_save_consent_accepts_own_atomic_write(self):
        self.dirty()
        Box.choice="Yes"
        self.page.can_close=self.page.save_to_disk
        self.assertTrue(self.actions.remove_module(self.module))
        self.assertFalse(self.path.exists())
    def test_remove_external_replacement_denied(self):
        self.dirty()
        Box.choice="Yes"
        Box.on_exec=lambda: self.path.write_bytes(b"external")
        self.assertFalse(self.actions.remove_module(self.module))
        self.assertEqual(self.path.read_bytes(),b"external")
        self.assertTrue(self.page.editor.is_modified)
    def test_folder_rename_preserves_descendant_editor(self):
        self.dirty()
        self.assertTrue(self.actions.move_module(self.path,self.folder))
        Input.name="renamed"
        self.assertTrue(self.actions.rename_folder(self.folder))
        self.assert_rebased(self.root/"renamed"/self.path.name,True)
        self.assertFalse(self.folder.exists())
    def test_folder_remove_cancel_and_partial_failure_keep_page(self):
        self.dirty()
        self.assertTrue(self.actions.move_module(self.path,self.folder))
        target=self.folder/self.path.name
        Input.name="incorrect"
        self.page.can_close=lambda:self.fail("must not prompt without typed confirmation")
        self.assertFalse(self.actions.remove_folder(self.folder))
        self.assert_rebased(target,True)
        Input.name=self.folder.name
        self.page.can_close=lambda:True
        with patch.object(shutil,"rmtree",side_effect=OSError("injected")):
            self.assertFalse(self.actions.remove_folder(self.folder))
        self.assert_rebased(target,True)
    def test_folder_partial_disk_deletion_retains_unsaved_buffer_on_scan(self):
        self.dirty()
        self.assertTrue(self.actions.move_module(self.path,self.folder))
        target=self.folder/self.path.name
        Input.name=self.folder.name
        self.page.can_close=lambda:True
        def partial_remove(folder):
            target.unlink()
            raise OSError("injected partial deletion")
        with patch.object(shutil,"rmtree",side_effect=partial_remove):
            self.assertFalse(self.actions.remove_folder(self.folder))
        self.repo.replace_all([])
        self.assertIs(self.repo.get(target),self.module)
        self.assertIs(self.states.get(target,exact=True).editor_page,self.page)
        self.assertTrue(self.module.scan_missing)
        self.assertTrue(self.page.editor.is_modified)

    def test_folder_remove_confirmed(self):
        self.dirty()
        self.assertTrue(self.actions.move_module(self.path,self.folder))
        target=self.folder/self.path.name
        Input.name=self.folder.name
        self.page.can_close=lambda:True
        self.assertTrue(self.actions.remove_folder(self.folder))
        self.assertFalse(self.folder.exists())
        self.assertIsNone(self.repo.get(target))
    def test_cross_device_copy_then_rebase(self):
        # Force EXDEV on the ordinary rename; exercise real staged I/O.
        self.dirty()
        with patch.object(io,"rename_path_no_replace",side_effect=OSError(errno.EXDEV,"cross-device")):
            self.assertTrue(self.actions.move_module(self.path,self.folder))
        self.assert_rebased(self.folder/self.path.name,True)
        self.assertFalse(self.path.exists())
    def test_cross_device_replace_declined_without_loss(self):
        target,_=self.add_target()
        Box.choice="Replace"
        with patch.object(io.os,"replace",side_effect=OSError(errno.EXDEV,"cross-device")):
            self.assertFalse(self.actions.move_module(self.path,self.folder))
        self.assertEqual(target.read_bytes(),b"target")
        self.assert_rebased(self.path,False)
    def test_cross_device_copy_collision_retains_source(self):
        dest=self.folder/self.path.name
        existing=io.install_new_file_from_temp
        def collided(temp,target):
            target.write_bytes(b"raced destination")
            existing(temp,target)
        with patch.object(io,"rename_path_no_replace",side_effect=OSError(errno.EXDEV,"cross-device")), patch.object(io,"install_new_file_from_temp",side_effect=collided):
            self.assertFalse(self.actions.move_module(self.path,self.folder))
        self.assertEqual(dest.read_bytes(),b"raced destination")
        self.assert_rebased(self.path,False)
    def test_cross_device_source_unlink_failure_retains_complete_files(self):
        dest=self.folder/self.path.name
        original_unlink=Path.unlink
        def fail_source(path,*args,**kwargs):
            if path==self.path:
                raise OSError("injected source unlink failure")
            return original_unlink(path,*args,**kwargs)
        with patch.object(io,"rename_path_no_replace",side_effect=OSError(errno.EXDEV,"cross-device")), patch.object(Path,"unlink",new=fail_source):
            self.assertFalse(self.actions.move_module(self.path,self.folder))
        self.assertEqual(dest.read_bytes(),self.path.read_bytes())
        self.assert_rebased(self.path,False)
    def test_rename_old_key_does_not_resolve_new_symlink(self):
        # Observe a raced replacement of the old path after a successful rename.
        other=self.root/"other.py"
        other.write_bytes(b"other")
        other_module=base.module_for(other)
        self.repo.add(other_module)
        other_state=SimpleNamespace(editor_page=None,process=None)
        self.states._states[other]=other_state
        destination=self.root/"new.py"
        io.rename_path_no_replace(self.path,destination)
        try:
            self.path.symlink_to(other)
        except OSError:
            self.skipTest("Symlinks unavailable")
        before=self.page.file_disk_snapshot
        self.actions._migrate_module(self.module,self.path,destination,before)
        self.assert_rebased(destination,False)
        self.assertIs(self.states.get(other,exact=True),other_state)
        self.assertIs(self.repo.get(other),other_module)

    def test_raced_symlink_source_not_followed(self):
        other=self.root/"other.py"
        other.write_bytes(b"other")
        self.path.unlink()
        try:
            self.path.symlink_to(other)
        except OSError:
            self.skipTest("Symlinks unavailable")
        Input.name="new.py"
        self.assertFalse(self.actions.rename_module(self.module))
        self.assertFalse(self.actions.toggle_executable(self.module))
        self.assertEqual(other.read_bytes(),b"other")
        self.assertIs(self.repo.get(self.path),self.module)
    def test_watcher_discards_pre_operation_result(self):
        watcher=Watcher()
        watcher._scan_thread=object()
        watcher._invalidate_snapshot=False
        watcher._rescan_pending=False
        watcher._stopping=False
        watcher._schedule_scan=lambda:None
        watcher.request_rescan(invalidate_running=True)
        self.assertTrue(watcher._rescan_pending)
        self.assertTrue(watcher._invalidate_snapshot)
        watcher._apply_snapshot(object()) # must not publish stale snapshot
    def test_folder_cache_retarget_does_not_switch_editor(self):
        manager=Manager()
        old=self.folder
        new=self.root/"new"
        class Page:
            def update_folder_path(self,path): self.path=path
        page=Page()
        manager._folder_pages={old/"child":page}
        manager.current_folder=None
        manager.current_module=self.module
        manager.rename_folder_pages(old,new)
        self.assertIs(manager.current_module,self.module)
        self.assertIs(manager._folder_pages[new/"child"],page)
        self.assertEqual(page.path,new/"child")
    def test_stale_process_finish_does_not_touch_reused_path(self):
        process=SimpleNamespace(deleteLater=lambda:None)
        manager=ProcManager()
        manager.states=self.states
        manager.repository=self.repo
        self.module.running=True
        manager._on_finished(self.path,process,0,None)
        self.assertTrue(self.module.running)

if __name__ == "__main__":
    unittest.main(verbosity=2)
