# Python Lair 2.2.1 — Universal Factory Packaging Correction

The 2.2.0 AppImage failed final bundle validation because three development-only regression scripts in tools/ imported QtTest, causing the factory to require a binding the application does not use. Move those scripts into qa/, which both Universal factories exclude from runtime dependency discovery. Preserve their test logic and existing helpers. No runtime functionality or factory changes; root README version only. Native binary acceptance remains pending.

# Python Lair 2.2.0 — Final Python Editing Convergence

The remaining approved Python editing corrections complete the 2.1.4–2.1.9 source convergence series. Duplicate Current Script now duplicates the current editor buffer with encoding, BOM and line endings, retaining dirty state and the original editor. Saved-file duplication remains a separate streaming disk-byte operation. Both paths stage, verify and install without clobbering a destination; no new command or workspace policy is introduced. The editor status displays total Qt character units and BOM when present. Go to Line works in View Only; Cut/Undo/Redo are guarded and mutation actions follow the active editor and actual history. No other runtime behavior, layout, or factory logic changed. Root README changes only in version number. Native acceptance is pending.

# Python Lair 2.1.9 — Asynchronous Syntax Checking and Linting

The existing Syntax / Lint Check command now opens one modeless, cancellable dialog using an independent QProcess, derived from Sheepy Pad 0.5.4. Compile-only Python syntax validation retains tokenize.open and compile without executing the script or writing bytecode. Optional Ruff follows syntax success using --no-cache. Each phase retains its existing 15/30-second timeout; diagnostics are drained incrementally with a 20,000-character output cap. Existing 2.1.8 preflight, interpreter, working directory, environment, managed/terminal/elevated launch and Stop/Force Stop remain intact. Closing stops the checker with a bounded wait; if still active, closing is deferred safely. Root README changes only in version number.

# Python Lair 2.1.8 — Execution and External Editor Preflight Integrity

Launch, In Terminal, As Admin, Run with Arguments and Syntax / Lint Check now require a verified loaded script or an available unopened file. Modified documents use the existing verified save path. A changed clean disk snapshot requires explicit reload or cancellation, including changes with unchanged size and mtime. A second change after reload aborts. Recovery, unavailable scripts, cancelled saves and Save Copy cannot proceed with the original action. External editing saves modified documents first, retaining the clean-document host-editor behaviour. Unopened dashboard scripts are not loaded or hashed. Process control, interpreter/environment/working-directory selection, checker execution, UI, drag/drop and factory logic are unchanged. Root README changes only in version number.

# Python Lair 2.1.7 — Find and Replace Convergence

Search is now refreshed after editing, undo and redo using Sheepy Pad's 120 ms debounce and UTF-16 match index. Next/Previous wrap within the first 10,000 indexed matches, and the counter marks truncation with +. Replace finds and replaces in a single operation using the same literal matching rule as Find and Replace All. Replace All processes the whole document with the existing size preflight, allocation-failure handling and hardened undoable document replacement. Existing search commands are exposed through Edit, with documented F3/Shift+F3/Esc shortcuts routed to the active page. Existing search row, native palette, layouts, drag/drop, file lifecycle and packaging logic are retained. Root README changes only in version number.

# Python Lair 2.1.6 — Unicode and Editor Correctness

Correct Python-to-Qt UTF-16 offsets when highlighting, indenting and displaying cursor columns. Enforce document edit limits consistently for supplementary characters and preflight Replace All output size without changing its matching semantics. Add Sheepy Pad-compatible Delete Line (Ctrl+Shift+K), with selection-aware deletion, undo grouping and View Only protection. No changes to layouts, drag/drop, file lifecycle, search navigation or factory logic. The public README changes only in version number.

# Python Lair 2.1.5 — File Lifecycle Integrity

Rename, move and Make/Remove Exec preserve the open editor and rebase its disk snapshot only after verification. Internal folder rename re-keys descendant modules and cached folder pages. Replacement uses atomic replace instead of deleting the destination first. Cross-filesystem moves to unused destinations stage and verify a copy; replacing across filesystems is declined. Destructive actions collect confirmation without discarding live buffers prematurely. Running scripts must be stopped before rename, move or removal. Pre-operation background scan results are discarded. Root README changed only in version number. No changes to layout, card styles, drag/drop routing or factory logic.

# Python Lair 2.1.4 — Document Integrity

Open editors are retained when a scan omits a script. Save Changes compares the complete disk snapshot, offers explicit conflict decisions and rechecks before/after atomic writing. Save Copy creates a separate Python file without overwriting or retargeting the editor. Failed initial loads are not cached; missing originals can be explicitly recreated with umask-aware permissions. The public README links use the supplied Pythoine repository and Suite URLs. No changes to editor geometry, search, syntax highlighting, drag-and-drop routing or build logic.

# Python Lair 2.1.3 — Targeted corrections

Default source workspace: `my nest`. Existing configured locations remain unchanged. About attribution contains a clickable publisher name. The internal README incorporates the supplied link updates. No other application functionality was modified.

# Python Lair 2.1.2 — Universal X-series source compatibility

The same canonical source can be inspected by Universal AppImage Factory 10X-05 and Universal EXE Factory 8X-02 without application-specific profiles. Suite Pythoine retains the existing Extension identity and no generic document routing. The checksum manifest uses complete source-root-relative paths. The Suite 1.4.0 catalogue requires https://github.com/pythoine/python-lair, so application-owned metadata and links use that URL; the locked public README retains its old links. The legacy Fedora builder remains available and the public README changes only in version references. Windows raw-byte file reads explicitly request binary mode where available to preserve source CRLF and byte fidelity. Native Windows build and functional qualification remain separate; Linux-specific terminal, administrator and executable-permission workflows are not Windows-certified.

# Python Lair 2.1.1 — locked GitHub README publication update

Python Lair 2.1.1 is a publication/source-packaging release only. Application behavior is unchanged from 2.1.0.

- adds the approved public-facing `README.md` at source root for the GitHub repository front page;
- treats that root README as locked content: future releases may update version-number references only unless a content change is explicitly approved;
- updates source-release QA to require the four-item root and enforce the README content lock;
- updates the Fedora AppImage builder only as necessary to require the root README, install it as packaged documentation, and record its SHA-256 provenance;
- advances package, Suite, desktop, AppStream, build, QA, and release identity to `2.1.1`;
- makes no application UI, editor, workspace, runtime, process, dependency, or feature changes.

# Python Lair 2.1.0 — Plus-family/About and AppImage packaging alignment

Python Lair 2.1.0 promotes the substantial post-2.0.0 application work accumulated in the development line. This release pass does not redesign Python Lair behavior; it aligns packaging with the current Pythoine family contract and brings About back into the current Plus-family presentation.

- synchronizes public/package/build identity to `2.1.0`;
- adds the root Suite Pythoine component manifest while preserving Python Lair as an Extension with no document routing;
- moves pinned PyInstaller requirements to `packaging/pyinstaller/build-requirements.txt`;
- upgrades the Fedora AppImage builder to the hardened non-privileged Fedora 43/44, native x86_64/aarch64 contract;
- adds safe build-root cleanup, pip validation/lock, metadata validation, controlled appimagetool acquisition, checksums and build provenance, and finished-AppImage version testing;
- keeps Python Lair-specific Qt/runtime behavior and existing PyInstaller dependency choices unchanged;
- aligns About to the Plus-family 700×470 presentation, Configuration label and `Friendly. Fast. Focused.` slogan.

# Python Lair 2 experimental r1.5.6 — Suite identity probe fix

This packaging/identity hotfix retains all r1.5.5 application behavior and visible
Python Lair 2 branding.

- canonical package identity is now exported dependency-free from
  `python_lair2/__init__.py` as `Python Lair` / `python-lair` / `2.0.0`;
- publisher and desktop IDs are exported beside that identity;
- visible GUI branding remains `Python Lair 2`;
- root `main.py --version` is handled before importing PyQt6 and returns exactly
  `Python Lair 2.0.0`;
- frozen/AppImage `--version` returns the same exact identity;
- release QA now checks package ↔ JSON-manifest agreement and executes the
  dependency-free portable identity probe.

# Python Lair 2.0.0 experimental r1.5.5 — Suite Pythoine identity alignment

This experimental packaging refresh does not change Python Lair editor, runtime,
workspace, drag-and-drop, or process behavior.

- adds `python_lair2/python-lair.json` using the Pad-family/Suite identity schema;
- adds `python_lair2/SOURCE_MANIFEST.sha256` covering the complete portable source;
- release QA verifies manifest identity, file inventory and SHA-256 checksums;
- the Fedora AppImage builder requires both manifests before build work begins;
- AppImage build-info records `main.py`, source-manifest, project-manifest,
  requirements, builder and output SHA-256 provenance;
- the portable outer root remains exactly `main.py` + `python_lair2/`.

# Python Lair 2.0.0

Python Lair 2.0.0 is the first public stable release of the lightweight Linux
IDE and launcher for large personal Python-script libraries.

## Highlights

- Browse, search, sort, edit, and launch thousands of Python scripts
- Directly drop external `.py` files into the desired sidebar folder or folder
  mini-dashboard
- Move scripts internally through drag and drop
- Use persistent List and Grid Dashboard views
- Edit safely with hardened Select All, Paste, Replace All, Undo, and Redo
- Run scripts normally or in an external terminal
- Stop or Force Stop managed script sessions
- Use host editors, file managers, terminals, and browsers from the AppImage
- Choose a writable workspace through the first-run assistant
- Close cleanly while a large workspace scan is active

## Validated environments

Build helpers are provided for Fedora 43 and Fedora 44. Development and
acceptance testing included XFCE and KDE Plasma. AppImage behavior
must still be validated on each intended release target because the build
environment can affect bundled dependencies.

## Known characteristics

- Closing a workspace containing thousands of cards and tree items can take a
  short time. Python Lair displays closing feedback while it completes safe
  scanner and process cleanup.
- The official AppImage is currently x86_64.
- AppImage mode requires a host Python interpreter to run user scripts.

See `CHANGELOG.md` for the complete feature and reliability list.

## Packaging note

The source archive includes shared Fedora 43/44 AppImage build helpers. Static
source validation runs before the build environment is generated. Ordinary
local Python caches do not block a build; cache files are rejected only when
Git reports that they are tracked. Build the AppImage as the normal user rather
than through `sudo`.
