# Existing Application Safety Baseline

## Scope

This report covers the existing local Excel Management System before the planned person-details, photo, custom-field, or LAN/server work begins. No LAN/client-server components were introduced.

## Initial automated test result

Command run:

```text
python -m unittest discover -s tests -v
```

Result before baseline additions: **27 passed, 0 failed**.

The existing tests covered authentication service rules, local settings, Excel open/save/backup/export/grouped headers/search, record validation, and in-memory workbook state.

## Final baseline verification

| Verification | Result |
| --- | --- |
| Full automated suite in the bundled non-GUI verification runtime | **28 passed, 2 skipped, 0 failed** (30 tests total). The skipped tests require PySide6. |
| Headless GUI smoke tests using the installed Python 3.13 + PySide6 environment | **2 passed, 0 failed**. This exercised the `main.main()` startup composition and successful `LoginWindow` authentication path. |
| Python syntax compilation | Passed for `main.py`, the user-management dialog, and the new smoke tests. |

## Baseline additions

| Area | Added coverage |
| --- | --- |
| Application startup | Optional headless PySide6 smoke test: constructs `main.main()` and verifies a cancelled login exits cleanly. |
| Login authentication | Optional headless PySide6 smoke test: valid local credentials emit an authenticated session. |
| Excel loading | Real `sample.xlsx` is copied into a temporary directory and loaded through `ExcelService`. |
| Search | Searches all columns using a real sample workbook. |
| Add / edit / delete | Adds, edits, and deletes a record through `WorkbookState` and `RecordValidator`, saving and reloading after each mutation. |
| Save / backup | Covered by the real-workbook lifecycle and existing Excel service tests. |
| Export | Exports filtered records to a fresh `.xlsx` and reloads it for verification. |

## Baseline fix (separate from new feature work)

`ui/user_management_dialog.py` called `show_error(...)` when no user row was selected for role update or deletion, but the symbol was not imported. This raised `NameError` instead of showing a friendly message. The baseline restores the missing import. No feature behavior was removed or redesigned.

## Environment note

The bundled verification runtime used for this baseline does not include PySide6. GUI smoke tests are included and automatically run when PySide6 is installed (as it is in the production application environment); they are skipped, rather than treated as failures, in non-GUI verification environments.

## Required follow-up verification on the Windows application machine

```text
python main.py
python -m unittest discover -s tests -v
```

Confirm that the login window opens, a valid local user can authenticate, `sample.xlsx` loads, and the existing user-management dialog shows a friendly message when no row is selected.

## Baseline-only file list

These files belong to the safety baseline and are separate from the future feature migration work:

- `ui/user_management_dialog.py` - critical missing-import fix.
- `tests/test_baseline_workflow.py` - real workbook lifecycle smoke coverage.
- `tests/test_gui_smoke.py` - headless startup and login smoke coverage.
- `BASELINE_TEST_REPORT.md` - this report.
