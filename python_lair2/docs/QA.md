# Python Lair QA Guide

## Bug report essentials

Include:

- Python Lair version
- source/portable or AppImage
- distribution and version
- desktop environment
- X11 or Wayland
- exact reproduction steps
- expected and actual behavior
- terminal output or traceback

## High-value regression sequences

### Large full-document Paste

1. Open a script with 600 or more lines.
2. Select All and Copy.
3. Open another script.
4. Select All and Paste.
5. Wait, edit again, and switch pages.

The application must remain stable.

### Direct subfolder import

1. Drop an external `.py` file onto a nested sidebar folder.
2. Repeat with a naming conflict and choose Keep Both.
3. Confirm both files exist in that same nested folder.

### Repeated internal moves

Move one script repeatedly between several folders, including a same-folder
drop. No duplicates, stale tree items, disappearance, or crash should occur.

### Terminal lifecycle

Test a long-running TUI script:

- Terminal opens and running state appears.
- Stop ends the script and closes the terminal.
- Force Stop ends a hung script and closes the dedicated terminal.

### Large-workspace layout

- Switch List/Grid repeatedly.
- Scroll to the final Grid row; no List-sized blank region should remain.
- Resize the sidebar with hundreds or thousands of cards.
- Launch a script in Grid View; scroll position must not jump.

### Clean shutdown

Close during initial scan, after scan, with an editor open, and with a running
script. Unsaved prompts must preserve data when cancelled or closed via X.

## Suite Pythoine identity/provenance gate

| ID | Area | Procedure | Expected result |
|---|---|---|---|
| SUP-01 | Source | Inspect `python_lair2/python-lair.json`. | Name `Python Lair`, ID `python-lair`, version `2.2.1`, publisher `brunonlinespace`, desktop ID `io.github.brunonlinespace.python_lair`. |
| SUP-02 | Source | Inspect extracted root. | Root contains locked `README.md`, `main.py`, `suite-pythoine-component.json`, and `python_lair2/`. |
| SUP-03 | QA | Run `python3 python_lair2/tools/release_check.py`. | Identity and `SOURCE_MANIFEST.sha256` validation pass. |
| SUP-04 | Build | Start Fedora AppImage build. | Builder rejects missing/mismatched identity/source manifests before venv/build work. |
| SUP-05 | Provenance | Inspect `.build-info.txt`. | Main/source/project manifest, requirements, builder and output SHA-256 values are present. |

## Experimental r1.5.6 — Suite identity verification

| ID | Area | Procedure | Expected result |
|---|---|---|---|
| ID-01 | Portable | Run `python3 main.py --version` without importing PyQt6. | Exit 0; exact stdout is `Python Lair 2.2.1`. |
| ID-02 | Package | Inspect `python_lair2/__init__.py`. | APP_NAME=`Python Lair`, APP_ID=`python-lair`, APP_VERSION=`2.2.1`, publisher/desktop IDs match the JSON manifest. |
| ID-03 | Branding | Launch normally and open About. | Visible product branding remains `Python Lair 2`; no Suite identity wording leaks into the GUI. |
| ID-04 | Release gate | Run `python3 python_lair2/tools/release_check.py`. | Package identity, JSON identity, exact portable probe and source manifest all pass. |


## 2.1.4 document integrity

Run `python -B python_lair2/tools/document_integrity_check.py` for headless method-level checks. On native Qt, open and edit a script, externally rename/delete it, and refresh; confirm the unavailable editor survives, Save Copy is no-clobber and leaves the original buffer untouched, Recreate requires a decision, and Cancel Changes explicitly closes only the buffer. Test clean/dirty external rewrites, failed load, and the second external rewrite during confirmation. Native GUI validation remains required.

## 2.1.5 file lifecycle integrity

Run `python -B python_lair2/tools/file_lifecycle_check.py`. Verify clean and dirty script rename/move, same-folder no-op, Keep Both/Replace/Cancel, destination changes during confirmation, failed replacement, Make/Remove Exec, nested folder rename without editor loss, and typed folder deletion with dirty cancellation. Check that a pending scan cannot recreate an old key. Test actual Qt drag-and-drop, selections, cached folder pages, managed/terminal running guards, native Linux/Windows filesystem behaviour and compiled binaries before advancing.

## 2.1.6 Unicode and editor correctness

Run `python -B python_lair2/tools/editor_unicode_check.py`. Test supplementary characters before highlighted tokens and triple-quoted strings, indentation after a colon, logical columns, paste/duplicate/replace size boundaries, Replace All preflight and Delete Line (Ctrl+Shift+K) with reversed and block-boundary selections, undo, empty document and View Only. Verify actual Qt cursor/layout/undo and native keyboard routing on Linux and Windows.

## 2.1.7 Find and Replace convergence

Run `python -B python_lair2/qa/editor_search_check.py`. Verify live search after typing, undo, redo, paste and reload; Unicode spans, literal metacharacters, case changes, current match/count, 10,000+ cap, wrap and immediate navigation before debounce expires. Verify Edit menu actions and F3/Shift+F3/Esc activate only the selected page. Replace without an existing match selection in one action, and verify Replace All beyond the cap, one-step undo and unchanged recovery/View Only protections. Native Qt tests run when PyQt6 is installed.

## 2.1.8 Execution and external editor preflight

Run `python -B python_lair2/tools/script_preflight_check.py`. Verify ordinary, terminal, elevated and argument launches plus syntax/lint on clean, dirty, externally changed, missing, unreadable and recovery-buffer scripts. Cancel/Reload/Save Copy in a dirty save conflict must abort the initiating action; Overwrite must save verified bytes first. A clean changed snapshot requires reload or cancel, with a final verification. Test same-size/restored-mtime external modifications, failed reload, further disk changes, stale page routing and direct unopened dashboard launches. Confirm external editor saves dirty text but does not forcibly reload a clean stale editor. Native tests run when Qt is available.

## 2.1.9 Asynchronous syntax / lint checker

Run `python -B python_lair2/qa/syntax_lint_check.py` and repeat script preflight regression checks. Verify modeless editing, a single dialog per window, independent Run/Stop/Force Stop, syntax-only success without Ruff, syntax failure without lint, Ruff success/issues/start failure, cancellation and timeout in both phases, output truncation and UTF-8 diagnostics, and dialog Close/Escape/application close during each phase. Cancel application close at the unsaved prompt without stopping the checker. Verify closed dialogs can be reopened, and no child checker survives an accepted shutdown. Test on native Fedora and Windows; headless stand-ins do not certify the native QProcess lifecycle.

## 2.2.0 Final Python editing convergence

Run `python -B python_lair2/qa/final_parity_check.py` and the accumulated document, lifecycle, Unicode, search, preflight and syntax/lint checks. Duplicate clean/dirty editor buffers and saved disk bytes without retargeting, including BOM/encoding/line-ending preservation, source changes, collisions and raced destinations. Verify source remains unchanged, no temp files remain and a failed operation does not imply success. Test total UTF-16 character count at different caret positions, BOM label, View Only navigation and mutations, recovery protection, active vs cached editor history, and one shortcut registration. Repeat on native Fedora and Windows plus Universal factory outputs.

## 2.2.1 Universal factory dependency discovery

Run AppImage Factory 10X-05 inspect and plan and EXE Factory 8X-02 inspect. Both must derive only QtCore, QtGui and QtWidgets as the required Qt modules (not QtTest); no additional dynamic imports. The three QtTest-based regression checks now live under python_lair2/qa/ and retain their existing test helpers. Run them as documented above, with PyQt6 installed for native coverage. Native binary builds remain required.
