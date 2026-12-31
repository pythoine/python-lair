# Changelog

## [2.2.1] — 2026-12-30

- Correct Universal factory dependency discovery by relocating three development-only QtTest regression scripts into the existing recognized QA exclusion category. Preserve test coverage and runtime behavior.
- No production QtTest dependency, factory changes or application functionality changes.

## [2.2.0] — 2026-12-30

- Duplicate Current Script from the active editor buffer, including unsaved changes, without saving or retargeting it. Explicitly confirm external source changes and verify the source again before installation. Saved-file duplication remains a separate disk-byte operation. Both stage, verify and install a new destination without clobbering existing paths.
- Show the total Qt document character count and the detected BOM in the existing editor status bar.
- Match Sheepy’s Go to Line handling in View Only; guard direct Cut/Undo/Redo, synchronize active and protected editor action states, and recheck undo/redo history when leaving View Only.
- Complete the source-level Python editing convergence review; native Linux and Windows acceptance remains outstanding.

## [2.1.9] — 2026-12-30

- Port Sheepy Pad’s modeless, independent QProcess checker lifecycle for compile-only Python syntax validation and optional Ruff linting.
- Preserve the verified script preflight, interpreter, environment, working directory, Python compile command, Ruff --no-cache and the existing 15/30-second deadlines.
- Drain merged diagnostic output incrementally, cap retained display text at 20,000 characters, and cancel or time out without blocking normal editing.
- Use one checker dialog, guard deferred deletion, restore Close after cancellation, and stop the checker before application shutdown.

## [2.1.8] — 2026-12-29

- Verify open script snapshots before launch, terminal, administrator and syntax/lint actions. Save modified buffers through the existing verified save path; explicitly reload a changed clean disk version or cancel.
- Reject unavailable or recovery-buffer scripts and abort the original action on cancelled or failed saves, Save Copy or Reload during a dirty save conflict.
- Save modified buffers before opening a host editor without forcing reload of a clean embedded editor.
- Preserve direct unopened-script launches and prevent failed page opening from dispatching an action to a previous selection.

## [2.1.7] — 2026-12-28

- Adopt Sheepy Pad's per-editor 120 ms search debounce, UTF-16 match index, nearest-position refresh and wrap-around navigation.
- Use one escaped literal regex comparison for search and replacement, including Unicode case-insensitive matching. Replace finds and replaces in one operation.
- Expose Find Next, Find Previous, Clear Search, Replace and Replace All in the visible Edit menu; retain existing shortcuts and search-row geometry.
- Match navigation uses the first 10,000 indexed matches; Replace All still operates on the whole document with size preflight and one-block undo.

## [2.1.6] — 2026-12-28

- Adopt Sheepy Pad UTF-16 position helpers for Python highlighting, indentation, logical cursor columns and document edit limits.
- Preflight replacement sizes, including Replace All, before allocating expanded text. Existing search semantics are unchanged.
- Add Delete Line (Ctrl+Shift+K), preserving selection semantics, undo grouping and View Only protection.
- Preserve syntax rules, layouts, drag-and-drop, file lifecycle and packaging logic.

## [2.1.5] — 2026-12-28

- Retain editor objects, dirty text and verified snapshots across script and folder renames, script moves and executable permission changes.
- Do not adopt external changes as an application-owned operation. Resolve existing conflicts before moving or changing permissions.
- Replace a destination atomically without pre-deleting it; verified staged cross-filesystem moves are supported for unused destinations. Cross-filesystem replacement is declined.
- Confirm destructive operations before collecting unsaved-document decisions; close only after successful disk removal/replacement.
- Re-key lifecycle-dependent state and invalidate pre-operation scan results. No drag/drop route, layout or appearance changes.

## [2.1.4] — 2026-12-27

- Retain open editor buffers when a workspace scan omits a script; explicit unavailable-editor discard never deletes a disk file.
- Require full disk snapshot verification before saving, with Reload, Save Copy, Overwrite/Recreate and Cancel decisions.
- Preserve existing document on failed load; do not cache failed initial loads.
- Use umask-aware file recreation and no-clobber recovery copies.
- Correct public README repository/Issues/Suite/Publisher links and default workspace name.

## [2.1.3] — 2026-12-27

- Default source workspace renamed to `my nest`; existing configured locations are not migrated.
- About author attribution and publisher hyperlink combined; redundant publisher URL line removed.
- Incorporated supplied internal README update.

## [2.1.2] — 2026-12-27

- Aligned the complete source-checksum format, canonical launcher and application-owned distribution metadata with Universal AppImage Factory 10X-05 and Universal EXE Factory 8X-02.
- Retained Suite Pythoine Extension identity, source layout, legacy Fedora packaging and native appearance.
- Matched the Suite 1.4.0 catalogue repository URL in application-owned metadata and links; retained locked README links.
- Explicitly select binary mode when reading raw bytes through Windows file descriptors.
- Kept the public README locked apart from its version.

## [2.1.1] — 2026-11-03

### Publication and packaging

- Added the approved public-facing `README.md` at source root for the GitHub front page.
- Locked root README content in release QA so only release-version references may change unless an explicit content revision is approved.
- Updated the Fedora AppImage builder only as required to recognize, validate, package, and record provenance for the new root README.
- No application UI, runtime, workspace, editor, process-management, dependency, or feature behavior changed.

## [2.1.0] — 2026-09-24

### Packaging and presentation

- Promoted the substantial post-2.0.0 work already present in the development baseline to public version 2.1.0.
- Aligned the portable/AppImage structure with the current Suite Pythoine component contract.
- Hardened the Fedora AppImage builder without changing Python Lair-specific runtime behavior or dependencies.
- Brought About into current Plus-family presentation and changed the slogan to **Friendly. Fast. Focused.**

All notable public changes to Python Lair are documented here.

## [2.0.0] — 2026-08-03

First public stable release.

### Added

- Responsive background discovery of large Python-script workspaces
- Main Dashboard with persistent List and Grid presentations
- Search and sorting by title, creation time, and modification time
- Recursive sidebar navigation and folder mini-dashboards
- Direct external `.py` drops into the workspace root and target subfolders
- Internal drag-and-drop movement between workspace folders
- New Script, New Folder, Duplicate, Rename, Remove, and executable controls
- Embedded Python editor with line numbers and syntax highlighting
- Undo, Redo, Find, Replace, Replace All, Go to Line, Copy, Paste, and Select All
- Launch, Run in Terminal, Stop, and Force Stop
- External editor, file manager, terminal, browser, and project-link integration
- First-run workspace assistant
- Portable source layout and Fedora-oriented AppImage build pipeline
- Bundled application, folder, script, and Dashboard assets
- GPL-3.0-or-later licensing

### Performance

- One asynchronous traversal supplies scripts, folders, and watcher paths
- Persistent Dashboard cards avoid rebuilding on view changes
- Runtime-only state changes no longer reorder the entire Dashboard
- Rubber-band sidebar resizing avoids repeated large-grid relayouts
- Grid scroll extent follows the active page instead of the taller List View
- Demonstrated with a workspace containing approximately 2,640 scripts

### Reliability

- Atomic repository path changes prevent duplicate sidebar entries after rename
- Repeated drag-and-drop movement preserves live Qt items and module state
- Same-folder drops are harmless no-ops
- Workspace Refresh rebuilds stale navigation state
- AppImage-safe host Python and desktop-application launching
- Tracked external-terminal sessions with Stop and Force Stop support
- Safe Select All and large full-document Paste handling
- Clamped, exception-safe bracket highlighting
- Replace All uses the same hardened full-document replacement path
- Atomic UTF-8 saves preserve executable permissions
- Cooperative workspace-scan cancellation during shutdown
- Visible responsive closing feedback
- Unsaved-change dialogs default safely to preserving editor contents
- Rich-text editor headers escape filenames and paths safely
- Dashboard rich-text labels escape filesystem-derived names safely
- Closing a move-conflict dialog never replaces a file implicitly
- Workspace and configuration write probes use unique temporary files

### Packaging

- Runtime-resolved bundled assets
- AppImage desktop entry and AppStream metadata
- SHA-256 generation in the Fedora build script
- Complete static release validation and GitHub contribution templates

### Development history

Pre-release development used several internal version labels. None were
published. Their completed work was consolidated into this first public 2.0.0
release.

### Packaging correction before publication

- Generalized the AppImage helpers for Fedora 43 and Fedora 44.
- Run source validation before creating the build virtual environment.
- Exclude generated build environments and ordinary ignored Python caches from
  working-tree failures while still rejecting cache files tracked by Git.
- Prevent accidental root-owned AppImage builds by rejecting `sudo` execution
  unless a controlled CI/container explicitly sets `ALLOW_ROOT_BUILD=1`.
- Record the Python, PyQt6/Qt, PyInstaller, and build-host versions next to the
  generated AppImage.
