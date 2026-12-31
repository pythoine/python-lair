# Python Lair 2
# Copyright (C) 2026 Bruno Machado
# SPDX-License-Identifier: GPL-3.0-or-later
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
"""
Python Lair 2
controllers/file_actions.py

Safe filesystem actions for Python modules.

Responsibilities:
- rename scripts while preserving repository and editor state
- remove scripts with confirmation
- toggle executable permissions
- import dropped Python files with overwrite protection
- open scripts in an external editor

This controller contains no dashboard or navigation code. Repository signals
allow those widgets to update only the affected module.
"""

from __future__ import annotations

import shutil
import stat
from pathlib import Path

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtWidgets import QInputDialog, QMessageBox, QWidget

from python_lair2.controllers.editor_manager import EditorManager
from python_lair2.models.module import Module
from python_lair2.models.module_repository import ModuleRepository
from python_lair2.models.module_state_store import ModuleStateStore
from python_lair2.services.filesystem_watcher import FilesystemWatcher
from python_lair2.services.file_io import (
    FileSnapshot,
    FileStateChangedError,
    current_file_state,
    duplicate_regular_file,
    fsync_directory,
    move_regular_file,
    read_regular_file,
    path_lexists,
    rename_path_no_replace,
    toggle_executable_permission,
)
from python_lair2.services.runtime_launcher import RuntimeLauncher


class FileActionsController(QObject):
    """Coordinates safe file operations for repository modules."""

    status_message = pyqtSignal(str)
    module_renamed = pyqtSignal(object, object)
    module_removed = pyqtSignal(object)
    module_imported = pyqtSignal(object)
    executable_changed = pyqtSignal(object)
    folder_renamed = pyqtSignal(object, object)
    folder_removed = pyqtSignal(object)

    def __init__(
        self,
        library_root: str | Path,
        repository: ModuleRepository,
        states: ModuleStateStore,
        editor_manager: EditorManager,
        runtime_launcher: RuntimeLauncher,
        watcher: FilesystemWatcher | None = None,
        parent_widget: QWidget | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.library_root = Path(library_root).expanduser().resolve(strict=False)
        self.repository = repository
        self.states = states
        self.editor_manager = editor_manager
        self.runtime_launcher = runtime_launcher
        self.watcher = watcher
        self.parent_widget = parent_widget
        self._move_in_progress = False


    def rename_module(self, module: Module) -> bool:
        """Rename a script without closing or discarding its editor."""
        stored = self.repository.get(module.path)
        if stored is not module:
            self._warn("Rename Failed", "The selected script no longer exists.")
            return False
        old_path = stored.path
        new_name, accepted = QInputDialog.getText(
            self.parent_widget, "Rename Script", "Enter the new filename:",
            text=stored.filename,
        )
        if not accepted:
            return False
        new_name = self._normalise_script_name(new_name)
        if new_name is None:
            return False
        if new_name == stored.filename:
            return True
        new_path = old_path.with_name(new_name)
        if path_lexists(new_path) or self.repository.contains(new_path):
            self._warn("Rename Failed", f"A file named '{new_name}' already exists in this folder.")
            return False
        if self._module_is_running(stored):
            self._warn("Script Is Running", "Stop the script before renaming it.")
            return False
        try:
            expected, before = self._operation_source(stored, old_path)
            if self._regular_state(old_path) != expected:
                raise FileStateChangedError("The script changed before renaming.")
            rename_path_no_replace(old_path, new_path)
            fsync_directory(new_path.parent)
        except OSError as error:
            self._warn("Rename Failed", str(error))
            return False
        self._migrate_module(stored, old_path, new_path, before)
        self._request_rescan(invalidate_running=True)
        self.module_renamed.emit(stored, old_path)
        self.status_message.emit(f"Renamed {old_path.name} to {new_name}")
        return True


    def remove_module(self, module: Module) -> bool:
        """Confirm deletion before asking about unsaved text; dispose only on success."""
        stored = self.repository.get(module.path)
        if stored is not module:
            return False
        path = stored.path
        if self._module_is_running(stored):
            self._warn("Script Is Running", "Stop the script before removing it.")
            return False
        try:
            expected = self._regular_state(path)
        except OSError as error:
            self._warn("Remove Cancelled", str(error))
            return False
        response = QMessageBox.question(
            self.parent_widget, "Remove Script",
            f"Permanently remove '{stored.filename}' from the workspace?\n\n"
            "This deletes the file from disk and cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if response != QMessageBox.StandardButton.Yes:
            return False
        try:
            expected = self._confirm_disposal(stored, path, expected)
            if expected is None:
                return False
            if self._module_is_running(stored) or self._regular_state(path) != expected:
                raise FileStateChangedError("The script changed or started running. Nothing was deleted.")
            path.unlink()
            fsync_directory(path.parent)
        except OSError as error:
            self._warn("Remove Cancelled", str(error))
            return False
        self.repository.remove(path)
        self._request_rescan(invalidate_running=True)
        self.module_removed.emit(stored)
        self.status_message.emit(f"Removed {stored.filename}")
        return True


    def toggle_executable(self, module: Module) -> bool:
        """Toggle permission bits and adopt only a verified new state."""
        stored = self.repository.get(module.path)
        if stored is not module:
            self._warn("Permission Change Failed", "The script no longer exists.")
            return False
        try:
            expected, before = self._operation_source(stored, stored.path)
            updated_state = toggle_executable_permission(stored.path, expected)
        except OSError as error:
            self._warn("Permission Change Cancelled", str(error))
            return False
        self._rebase_page(stored, stored.path, before, expected_after=updated_state)
        executable = bool(updated_state.target_mode & 0o111)
        stored.executable = executable
        self.repository.module_changed.emit(stored)
        self.executable_changed.emit(stored)
        self._request_rescan(invalidate_running=True)
        action = "Made executable" if executable else "Removed executable permission from"
        self.status_message.emit(f"{action} {stored.filename}")
        return True

    def import_files(
        self,
        paths: list[str | Path],
        destination_folder: str | Path | None = None,
    ) -> int:
        """
        Copy external Python files directly into one workspace folder.

        The whole batch triggers one asynchronous rescan. Existing internal
        move operations remain separate and continue using move_module().
        """
        folder = self._validated_folder(
            destination_folder or self.library_root,
            allow_root=True,
        )
        if folder is None:
            return 0

        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            self._error(
                "Import Failed",
                f"Could not prepare the destination folder:\n\n{error}",
            )
            return 0

        imported = 0
        skipped = 0

        for supplied in paths:
            source = Path(supplied).expanduser().resolve(strict=False)
            if not source.is_file() or source.suffix.casefold() != ".py":
                skipped += 1
                continue

            destination = (folder / source.name).resolve(strict=False)
            try:
                destination.relative_to(self.library_root)
            except ValueError:
                skipped += 1
                continue

            # Dropping a workspace file back onto its current folder is a
            # harmless no-op, not a conflict.
            try:
                same_file = source == destination or (
                    source.exists()
                    and destination.exists()
                    and source.samefile(destination)
                )
            except OSError:
                same_file = source == destination
            if same_file:
                skipped += 1
                continue

            if destination.exists():
                decision = self._resolve_import_conflict(source, destination)
                if decision is None:
                    skipped += 1
                    continue
                destination = decision

            temporary = destination.with_name(
                f".{destination.name}.importing"
            )
            try:
                shutil.copy2(source, temporary)
                temporary.replace(destination)
            except OSError as error:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass
                self._error(
                    "Import Failed",
                    f"Could not import {source.name}:\n\n{error}",
                )
                skipped += 1
                continue

            imported += 1
            self.module_imported.emit(destination)

        if imported:
            self._request_rescan()
            relative = (
                "."
                if folder == self.library_root
                else folder.relative_to(self.library_root).as_posix()
            )
            message = (
                f"Imported {imported} script"
                f"{'s' if imported != 1 else ''} into {relative}"
            )
            if skipped:
                message += f" · {skipped} skipped"
            self.status_message.emit(message)
        elif skipped:
            self.status_message.emit(
                f"No scripts imported · {skipped} item"
                f"{'s' if skipped != 1 else ''} skipped"
            )
        return imported

    def open_external_editor(self, module: Module) -> bool:
        """Open a script in a host graphical editor or desktop default."""
        stored = self.repository.get(module.path)
        if stored is not module:
            self._warn("Open Failed", "The selected script no longer exists.")
            return False
        path = stored.path
        page = self._editor_page(stored)
        # Sheepy's external-editor method saves modified text first. Unlike
        # execution, a clean embedded editor does not require a forced reload.
        if page is not None:
            if page.module is not stored or not page.prepare_saved_script_action():
                return False
            if (stored.path != path or self.repository.get(path) is not stored
                    or self._editor_page(stored) is not page):
                self._warn("Open Failed", "The selected script changed during preparation.")
                return False
        elif stored.dirty:
            self._warn("Open Failed", "The script has unsaved changes but no available editor.")
            return False
        try:
            current_file_state(path)
        except (OSError, MemoryError) as error:
            self._warn("Open Failed", f"The script could not be opened: {error}")
            return False

        if self.runtime_launcher.open_in_external_editor(path):
            self.status_message.emit(
                f"Opened {stored.filename} in an external editor."
            )
            return True

        self._error(
            "External Editor Failed",
            "No suitable host editor or desktop file opener could be started.",
        )
        return False



    def open_module_folder(self, module: Module) -> bool:
        """Open the selected script's containing folder in the host file manager."""
        stored = self.repository.get(module.path)
        if stored is None or not stored.path.exists():
            self._warn("Open Folder Failed", "The script no longer exists.")
            return False

        folder = stored.path.parent
        try:
            folder.relative_to(self.library_root)
        except ValueError:
            self._warn(
                "Open Folder Failed",
                "The script is outside the active workspace.",
            )
            return False

        if self.runtime_launcher.open_path(folder):
            self.status_message.emit(
                f"Opened the folder containing {stored.filename}."
            )
            return True

        self._error(
            "Open Folder Failed",
            "The host system file manager could not be started.",
        )
        return False


    def _normalise_script_name(self, value: str) -> str | None:
        """Validate and normalize a user-entered Python filename."""
        filename = value.strip()
        if not filename:
            return None

        if not filename.casefold().endswith(".py"):
            filename += ".py"

        if (
            Path(filename).name != filename
            or "/" in filename
            or "\\" in filename
            or "\x00" in filename
        ):
            self._warn(
                "Invalid Filename",
                "Enter a filename only, without folder separators.",
            )
            return None

        if filename.casefold() in {".py", "..py"}:
            self._warn(
                "Invalid Filename",
                "Enter a valid script filename.",
            )
            return None

        return filename

    def duplicate_module(self, module: Module) -> Path | None:
        """Duplicate saved disk bytes, never implicitly use a cached editor."""
        return self._duplicate_script(module, from_editor=False)

    def duplicate_editor_module(self, module: Module) -> Path | None:
        """Duplicate the current editor contents without saving or retargeting."""
        return self._duplicate_script(module, from_editor=True)

    def _duplicate_script(self, module: Module, *, from_editor: bool) -> Path | None:
        stored = self.repository.get(module.path)
        if stored is not module:
            self._warn("Duplicate Failed", "The selected script no longer exists.")
            return None
        source = stored.path
        page = self._editor_page(stored) if from_editor else None
        if from_editor and (page is None or page._recovery_text is not None
                            or stored.scan_missing or page.file_disk_snapshot is None):
            self._warn("Duplicate Cancelled", "The original editor is unavailable. Save a recovery copy first if needed.")
            return None
        try:
            expected = self._regular_state(source)
            disk_snapshot = None
            baseline = page.file_disk_snapshot if page is not None else None
            if page is not None:
                _data, disk_snapshot = read_regular_file(source, page.MAX_FILE_BYTES, follow_symlinks=False)
                if disk_snapshot.state != expected:
                    raise FileStateChangedError("The source changed before duplication.")
                if disk_snapshot != baseline:
                    answer = QMessageBox.question(
                        self.parent_widget, "File Changed on Disk",
                        "The source file changed on disk after Python Lair opened or saved it.\n\n"
                        "Duplicate the current editor contents anyway?",
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                        QMessageBox.StandardButton.No,
                    )
                    if answer != QMessageBox.StandardButton.Yes:
                        return None
        except (OSError, MemoryError, RuntimeError) as error:
            self._warn("Duplicate Cancelled", str(error))
            return None

        default_name = f"{source.stem}-copy.py"
        name, accepted = QInputDialog.getText(
            self.parent_widget, "Duplicate Script", "New script filename:", text=default_name,
        )
        if not accepted:
            return None
        filename = self._normalise_script_name(name)
        if filename is None:
            return None
        # Do not resolve the final component: an existing symlink, even a
        # dangling one, is a collision and must not be followed.
        destination = source.with_name(filename)
        try:
            destination.relative_to(self.library_root)
            if destination.parent.resolve(strict=False) != destination.parent:
                raise FileStateChangedError("The destination folder was redirected.")
            if path_lexists(destination) or self.repository.contains(destination):
                raise FileStateChangedError(f"'{destination.name}' already exists or is registered.")
            if (self.repository.get(source) is not stored or stored.path != source
                    or self._regular_state(source) != expected):
                raise FileStateChangedError("The source changed during duplication.")
            payload = None
            if page is not None:
                if (self._editor_page(stored) is not page or page._recovery_text is not None
                        or stored.scan_missing or page.file_disk_snapshot != baseline):
                    raise FileStateChangedError("The original editor changed during duplication.")
                payload = page._editor_payload()
                if payload is None:
                    return None
            duplicate_regular_file(
                source, destination, expected,
                editor_payload=payload,
                source_digest=disk_snapshot.digest if disk_snapshot is not None else None,
            )
        except (OSError, ValueError, MemoryError, RuntimeError) as error:
            self._warn("Duplicate Cancelled", str(error))
            return None

        self.status_message.emit(f"Created {destination.name}.")
        self._request_rescan()
        return destination


    def create_script(self, folder_path: str | Path) -> Path | None:
        """Create a new Python script inside a workspace folder."""
        folder = self._validated_folder(folder_path, allow_root=True)
        if folder is None:
            return None

        name, accepted = QInputDialog.getText(
            self.parent_widget,
            "New Script",
            f"Script filename in {folder.name or 'workspace'}:",
            text="new_script.py",
        )
        if not accepted or not name.strip():
            return None

        normalized_name = self._normalise_script_name(name)
        if normalized_name is None:
            return None
        name = normalized_name

        destination = (folder / name).resolve(strict=False)
        if destination.exists():
            self._warn(
                "Script Exists",
                f"A file named '{name}' already exists in this folder.",
            )
            return None

        try:
            destination.write_text(
                "#!/usr/bin/env python3\n\n",
                encoding="utf-8",
            )
        except OSError as error:
            self._error(
                "Create Script Failed",
                f"Could not create the script:\n\n{error}",
            )
            return None

        self._request_rescan()
        self.status_message.emit(f"Created {destination.name} in {folder.name}")
        return destination

    def create_folder(self, parent_path: str | Path) -> Path | None:
        """Create a new subfolder inside a workspace folder."""
        parent = self._validated_folder(parent_path, allow_root=True)
        if parent is None:
            return None

        name, accepted = QInputDialog.getText(
            self.parent_widget,
            "New Folder",
            f"Folder name inside {parent.name or 'workspace'}:",
            text="New Folder",
        )
        if not accepted or not name.strip():
            return None

        name = name.strip()
        if Path(name).name != name or name in {".", ".."}:
            self._warn(
                "Invalid Folder Name",
                "Enter one folder name without path separators.",
            )
            return None

        destination = (parent / name).resolve(strict=False)
        if destination.exists():
            self._warn(
                "Folder Exists",
                f"A file or folder named '{name}' already exists here.",
            )
            return None

        try:
            destination.mkdir()
        except OSError as error:
            self._error(
                "Create Folder Failed",
                f"Could not create the folder:\n\n{error}",
            )
            return None

        self._request_rescan()
        self.status_message.emit(f"Created folder {destination.name}")
        return destination



    def move_module(self, source_path: str | Path, destination_folder: str | Path) -> bool:
        """Move a script, retaining its canonical module and editor on success."""
        if self._move_in_progress:
            self.status_message.emit("A script move is already in progress.")
            return False
        self._move_in_progress = True
        try:
            module = self.repository.get(source_path)
            if module is None:
                self._warn("Move Failed", "The dragged script is no longer in the workspace.")
                return False
            folder = self._validated_folder(destination_folder, allow_root=True)
            if folder is None:
                return False
            old_path = module.path
            destination = folder / module.filename
            if old_path.parent == folder:
                self.status_message.emit(f"{module.filename} is already in {folder.name or 'the workspace root'}.")
                return True
            if self._module_is_running(module):
                self._warn("Script Is Running", "Stop the script before moving it to another folder.")
                return False
            expected, before = self._operation_source(module, old_path)
            existing = None
            replace_expected = None
            if path_lexists(destination):
                candidate_state = self._regular_state(destination)
                if (candidate_state.path_device, candidate_state.path_inode) == (
                    expected.path_device, expected.path_inode
                ):
                    self.status_message.emit(f"{module.filename} already identifies the destination file.")
                    return True
                box = QMessageBox(self.parent_widget)
                box.setIcon(QMessageBox.Icon.Warning)
                box.setWindowTitle("Script Already Exists")
                box.setText(f"'{module.filename}' already exists in '{folder.name}'.")
                keep_both = box.addButton("Keep Both", QMessageBox.ButtonRole.AcceptRole)
                replace = box.addButton("Replace", QMessageBox.ButtonRole.DestructiveRole)
                cancel = box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
                box.exec()
                clicked = box.clickedButton()
                if clicked not in (keep_both, replace):
                    return False
                if clicked is keep_both:
                    counter = 2
                    while path_lexists(destination) or self.repository.contains(destination):
                        destination = folder / f"{old_path.stem} ({counter}){old_path.suffix}"
                        counter += 1
                else:
                    existing = self.repository.get(destination)
                    if existing is not None:
                        if self._module_is_running(existing):
                            self._warn("Destination Is Running", "Stop the destination script before replacing it.")
                            return False
                        replace_expected = self._confirm_disposal(existing, destination, candidate_state)
                        if replace_expected is None:
                            return False
                    else:
                        replace_expected = candidate_state
            if replace_expected is None and self.repository.contains(destination):
                raise FileStateChangedError("An unavailable editor already uses the destination path. Resolve it first.")
            if (self.repository.get(old_path) is not module or module.path != old_path
                    or self._module_is_running(module)
                    or (existing is not None and self._module_is_running(existing))
                    or self._regular_state(old_path) != expected
                    or folder.resolve(strict=False) != folder):
                raise FileStateChangedError("A script changed or started running before the move.")
            copied_state = move_regular_file(old_path, destination, expected,
                                             replace_expected=replace_expected)
            # The target page remains alive until disk replacement succeeds.
            if existing is not None:
                self.repository.remove(existing.path)
            self._migrate_module(module, old_path, destination, before, copied_state=copied_state)
            self._request_rescan(invalidate_running=True)
            self.status_message.emit(f"Moved {old_path.name} to {folder.name}")
            return True
        except OSError as error:
            self._error("Move Failed", str(error))
            self._request_rescan(invalidate_running=True)
            return False
        finally:
            self._move_in_progress = False

    def open_folder_external(self, folder_path: str | Path) -> bool:
        """Open a workspace folder in the host system file manager."""
        folder = self._validated_folder(folder_path, allow_root=True)
        if folder is None:
            return False

        if self.runtime_launcher.open_path(folder):
            self.status_message.emit(f"Opened {folder.name} externally.")
            return True

        self._error(
            "Open Folder Failed",
            "The host system file manager could not be started.",
        )
        return False

    def open_folder_terminal(self, folder_path: str | Path) -> bool:
        """Open a host terminal with the folder as its working directory."""
        folder = self._validated_folder(folder_path, allow_root=True)
        if folder is None:
            return False

        if self.runtime_launcher.open_folder_in_terminal(folder):
            self.status_message.emit(f"Opened a terminal in {folder.name}.")
            return True

        self._error(
            "Terminal Not Found",
            "No supported host terminal emulator could be started.",
        )
        return False


    def rename_folder(self, folder_path: str | Path) -> bool:
        """Rename a workspace folder and re-key all known descendant modules."""
        folder = self._validated_folder(folder_path, allow_root=False)
        if folder is None:
            return False
        try:
            folder_identity = self._folder_identity(folder)
        except OSError as error:
            self._warn("Rename Failed", str(error))
            return False
        new_name, accepted = QInputDialog.getText(
            self.parent_widget, "Rename Folder", "New folder name:", text=folder.name
        )
        if not accepted or not new_name.strip():
            return False
        new_name = new_name.strip()
        if Path(new_name).name != new_name or new_name in {".", ".."} or "/" in new_name or "\\" in new_name:
            self._warn("Invalid Folder Name", "Enter a folder name without path separators.")
            return False
        destination = folder.with_name(new_name)
        if destination == folder:
            return True
        try:
            if path_lexists(destination):
                raise FileStateChangedError(f"'{new_name}' already exists in this location.")
            if self._folder_has_running_modules(folder):
                raise FileStateChangedError("Stop every script in this folder before renaming it.")
            planned = []
            for module in self._modules_in_folder(folder):
                old_path = module.path
                new_path = destination / old_path.relative_to(folder)
                if self.repository.contains(new_path):
                    raise FileStateChangedError("A retained editor already uses a destination path.")
                # Unavailable loaded pages must be explicitly recovered or closed.
                expected, before = self._operation_source(module, old_path)
                planned.append((module, old_path, new_path, expected, before))
            if self._folder_identity(folder) != folder_identity or path_lexists(destination):
                raise FileStateChangedError("The folder changed before renaming.")
            for _module, old_path, _new_path, expected, _before in planned:
                if self._regular_state(old_path) != expected:
                    raise FileStateChangedError("A script changed before the folder could be renamed.")
            folder.rename(destination)
            fsync_directory(destination.parent)
        except OSError as error:
            self._warn("Rename Failed", str(error))
            return False
        with self.repository.batch_update():
            for module, old_path, new_path, _expected, before in planned:
                self._migrate_module(module, old_path, new_path, before)
        self.editor_manager.rename_folder_pages(folder, destination)
        self._request_rescan(invalidate_running=True)
        self.folder_renamed.emit(folder, destination)
        self.status_message.emit(f"Renamed {folder.name} to {new_name}")
        return True


    def remove_folder(self, folder_path: str | Path) -> bool:
        """Delete only after typed confirmation and all editor decisions."""
        folder = self._validated_folder(folder_path, allow_root=False)
        if folder is None:
            return False
        try:
            folder_identity = self._folder_identity(folder)
        except OSError as error:
            self._warn("Remove Folder Failed", str(error))
            return False
        if self._folder_has_running_modules(folder):
            self._warn("Folder Contains Running Scripts", "Stop every script in this folder before removing it.")
            return False
        try:
            modules = self._modules_in_folder(folder)
            open_states = {module.path: self._regular_state(module.path)
                           for module in modules if self._editor_page(module) is not None}
        except OSError as error:
            self._warn("Remove Folder Failed", str(error))
            return False
        files = sum(1 for path in folder.rglob("*") if path.is_file())
        directories = sum(1 for path in folder.rglob("*") if path.is_dir())
        typed, accepted = QInputDialog.getText(
            self.parent_widget, "Remove Folder Permanently",
            f"This will permanently delete '{folder.name}', including {files} file(s) "
            f"and {directories} subfolder(s).\n\nType the folder name to confirm:",
        )
        if not accepted or typed.strip() != folder.name:
            return False
        try:
            if self._folder_identity(folder) != folder_identity:
                raise FileStateChangedError("The folder was replaced after confirmation.")
            # Do not close or reload any editor while collecting decisions.
            if self._modules_in_folder(folder) != modules:
                raise FileStateChangedError("The workspace changed during folder confirmation.")
            verified = []
            for module in modules:
                path = module.path
                page = self._editor_page(module)
                if page is None:
                    continue
                if not path_lexists(path):
                    raise FileStateChangedError("Recover or close unavailable editors before removing this folder.")
                if path not in open_states:
                    raise FileStateChangedError("An editor opened during confirmation. Try again.")
                expected = self._confirm_disposal(module, path, open_states[path])
                if expected is None:
                    return False
                verified.append((path, expected))
            if (self._folder_identity(folder) != folder_identity
                    or self._folder_has_running_modules(folder)
                    or self._modules_in_folder(folder) != modules):
                raise FileStateChangedError("The folder changed while confirming removal.")
            for path, expected in verified:
                if self._regular_state(path) != expected:
                    raise FileStateChangedError("A script changed while confirming removal.")
            shutil.rmtree(folder)
        except OSError as error:
            self._error("Remove Folder Failed", str(error))
            self._request_rescan(invalidate_running=True)
            return False
        with self.repository.batch_update():
            for module in modules:
                self.repository.remove(module.path)
        self.editor_manager.remove_folder_pages(folder)
        self._request_rescan(invalidate_running=True)
        self.folder_removed.emit(folder)
        self.status_message.emit(f"Removed folder {folder.name}")
        return True

    def _validated_folder(self, folder_path: str | Path, *, allow_root: bool) -> Path | None:
        folder = Path(folder_path).expanduser().resolve(strict=False)
        try:
            folder.relative_to(self.library_root)
        except ValueError:
            self._error("Unsafe Folder Operation", "The selected folder is outside the workspace.")
            return None
        if folder == self.library_root and not allow_root:
            self._warn("Workspace Protected", "The workspace root cannot be renamed or removed here.")
            return None
        if not folder.is_dir():
            self._warn("Folder Not Found", "The selected folder no longer exists.")
            return None
        return folder


    def _folder_has_running_modules(self, folder: Path) -> bool:
        return any(self._module_is_running(module) for module in self._modules_in_folder(folder))


    def _modules_in_folder(self, folder):
        return tuple(module for module in self.repository.all() if module.path.is_relative_to(folder))

    def _module_is_running(self, module):
        state = self.states.get(module.path, exact=True)
        process = state.process if state is not None else None
        # Terminal sessions set module.running. A managed QProcess belongs to
        # this key until its completion callback clears the state, even during
        # the brief interval between NotRunning and callback delivery.
        return module.running or process is not None

    def _editor_page(self, module):
        state = self.states.get(module.path, exact=True)
        return state.editor_page if state is not None else None

    @staticmethod
    def _regular_state(path):
        state = current_file_state(path)
        if state.is_symlink or path.resolve(strict=False) != path:
            raise FileStateChangedError("The script path was redirected. Refresh or recover the editor first.")
        return state

    @staticmethod
    def _folder_identity(path):
        details = path.lstat()
        if not stat.S_ISDIR(details.st_mode) or path.resolve(strict=False) != path:
            raise FileStateChangedError("The folder path was redirected.")
        return details.st_dev, details.st_ino

    def _operation_source(self, module, path):
        if self.repository.get(path) is not module or module.path != path:
            raise FileStateChangedError("The selected script changed.")
        state = self._regular_state(path)
        page = self._editor_page(module)
        if page is None:
            return state, None
        try:
            _payload, before = read_regular_file(path, page.MAX_FILE_BYTES, follow_symlinks=False)
        except MemoryError as error:
            raise FileStateChangedError("The script could not be verified in memory.") from error
        if before.state != state or before != page.file_disk_snapshot:
            raise FileStateChangedError("The file changed on disk. Resolve the editor's disk conflict first.")
        return state, before

    def _rebase_page(self, module, path, before, *, copied_state=None, expected_after=None):
        page = self._editor_page(module)
        if page is None or before is None:
            return
        after = None
        try:
            _payload, candidate = read_regular_file(path, page.MAX_FILE_BYTES, follow_symlinks=False)
            state = candidate.state
            original = before.state
            identity_ok = (state == copied_state if copied_state is not None else
                (state.path_device, state.path_inode, state.target_device, state.target_inode)
                == (original.path_device, original.path_inode, original.target_device, original.target_inode)
            )
            metadata_ok = (expected_after == state if expected_after is not None else
                           copied_state is not None or (state.target_mode == original.target_mode
                                      and state.mtime_ns == original.mtime_ns))
            if (identity_ok and metadata_ok and candidate.digest == before.digest
                    and path.resolve(strict=False) == path):
                after = candidate
        except (OSError, MemoryError):
            pass
        page.adopt_owned_file_snapshot(before, after)

    def _migrate_module(self, module, old_path, destination, before, *, copied_state=None):
        # The previous key is still live at this point. Rebase before emitting
        # path-changed signals so every subscriber sees coherent editor state.
        self._rebase_page(module, destination, before, copied_state=copied_state)
        metadata = dict(filename=destination.name, display_name=self._display_name(destination),
                        folder=self._relative_folder(destination))
        try:
            state = self._regular_state(destination)
            metadata.update(modified=state.mtime_ns / 1_000_000_000,
                            size=state.size, executable=bool(state.target_mode & 0o111),
                            scan_missing=False)
        except OSError:
            metadata["scan_missing"] = True
        self.repository.move_path(old_path, destination, **metadata)

    def _confirm_disposal(self, module, path, expected):
        """Get consent without destroying text; only an app-owned save may rebase."""
        if self.repository.get(path) is not module or module.path != path or self._regular_state(path) != expected:
            raise FileStateChangedError("The file changed after confirmation.")
        page = self._editor_page(module)
        if page is None:
            return expected
        prior = page.file_disk_snapshot
        if not page.can_close():
            return None
        if self.repository.get(path) is not module or module.path != path or self._editor_page(module) is not page:
            raise FileStateChangedError("The editor changed during confirmation.")
        now = self._regular_state(path)
        if now != expected:
            # Save may intentionally replace the inode. Verify the exact new
            # snapshot, never accept a different disk version just by its path.
            saved = page.file_disk_snapshot
            try:
                matches_save = (saved is not None and saved is not prior
                                and saved.state == now and page._current_disk_snapshot(path) == saved)
            except MemoryError as error:
                raise FileStateChangedError("The saved file could not be verified.") from error
            if not matches_save:
                raise FileStateChangedError("The file changed during confirmation.")
        return now

    def _resolve_import_conflict(
        self,
        source: Path,
        destination: Path,
    ) -> Path | None:
        box = QMessageBox(self.parent_widget)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Script Already Exists")
        box.setText(
            f"'{destination.name}' already exists in "
            f"'{destination.parent.name or 'the workspace root'}'."
        )
        replace = box.addButton("Replace", QMessageBox.ButtonRole.DestructiveRole)
        rename = box.addButton("Keep Both", QMessageBox.ButtonRole.AcceptRole)
        cancel = box.addButton("Skip", QMessageBox.ButtonRole.RejectRole)
        box.exec()

        clicked = box.clickedButton()
        if clicked is replace:
            return destination
        if clicked is rename:
            return self._unique_destination(
                destination.parent,
                source.stem,
                source.suffix,
            )
        if clicked is cancel:
            return None
        return None

    @staticmethod
    def _unique_destination(folder: Path, stem: str, suffix: str) -> Path:
        """Return an unused sibling path in the requested destination folder."""
        counter = 2
        candidate = folder / f"{stem} ({counter}){suffix}"
        while candidate.exists():
            counter += 1
            candidate = folder / f"{stem} ({counter}){suffix}"
        return candidate.resolve(strict=False)

    def _request_rescan(self, *, invalidate_running=False) -> None:
        if self.watcher is not None:
            if invalidate_running:
                self.watcher.request_rescan(invalidate_running=True)
            else:
                self.watcher.request_rescan()

    def _relative_folder(self, path: Path) -> str:
        try:
            parent = path.parent.relative_to(self.library_root)
        except ValueError:
            return str(path.parent)
        return "" if str(parent) == "." else str(parent)

    @staticmethod
    def _display_name(path: Path) -> str:
        return path.stem.replace("-", " ").replace("_", " ").title()

    def _warn(self, title: str, message: str) -> None:
        QMessageBox.warning(self.parent_widget, title, message)

    def _error(self, title: str, message: str) -> None:
        QMessageBox.critical(self.parent_widget, title, message)


# Backwards-compatible name for any earlier imports.
FileActions = FileActionsController
