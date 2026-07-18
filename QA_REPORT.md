# QA Review Report — Excel Management System

## Result

Status: passed with one environment limitation noted below.

The project was reviewed across models, services, UI, utilities, tests, configuration, and packaging. The final automated suite contains 25 passing tests.

## Verified areas

| Area | Coverage | Result |
| --- | --- | --- |
| Opening Excel | Valid `.xlsx`, invalid extension, formatted-empty sheet, formatting retention | Passed |
| Searching | All-column, case-insensitive partial match, 10,000-row timing | Passed |
| Editing / CRUD | Validation, duplicate prevention, undoable state, duplicate-header safety gate | Passed |
| Saving | Backup creation, Save As style retention, other-sheet retention | Passed |
| Exporting | Headers/order, progress callback, cancellation cleanup | Passed |
| Login / users | Bootstrap, authentication, password change, roles, malformed/duplicate user data | Passed |
| Permissions | Admin protection, editor/viewer constraints in UI flow | Service tests passed; UI wiring reviewed |
| Themes / preferences | Default settings and persisted preference fields | Settings tests passed; Qt rendering not run locally |
| Packaging | `build.bat` static review | Passed; runtime build unavailable locally |

## Fixes applied

1. **Protected startup when bcrypt is unavailable.** `BcryptPasswordHasher` now raises a user-facing `AuthError`; `main.py` displays a friendly startup dialog instead of crashing.
2. **Rejected duplicate usernames in `users.json`.** Case-insensitive duplicate account names now cause a recovery-friendly `UserStoreError` rather than ambiguous authentication.
3. **Fixed error-message masking.** `UserStoreError` inherits `ValueError`; the JSON read handler was wrapping it in a generic error. Exception ordering now preserves the actionable original message.
4. **Fixed styled-empty workbook loading.** Excel files with formatting but no header values no longer create a phantom blank DataFrame column.
5. **Added duplicate-header CRUD safety.** Workbooks with duplicate column names can still be opened, searched, and exported, but add/edit/delete is blocked with a clear message because form field keys would be ambiguous.
6. **Extracted `WorkbookState`.** Filtering, sorting, pagination, dirty state, and undo history now live in a UI-independent model, reducing main-window coupling and making those behaviors testable.
7. **Removed dead code.** Removed unused inline editing and table sort paths from `DataFrameModel`, the obsolete selected-column filter service, unused Qt imports, and a startup fallback that accessed private login fields.
8. **Strengthened packaging configuration.** `build.bat` explicitly uses Python 3.13 and collects pandas/openpyxl resources for PyInstaller.
9. **Verified dependency direction.** A static import graph check found no circular imports across 24 Python modules.

## Test execution

```text
python -m unittest discover -s tests -v
25 tests passed
```

## Environment limitation

This QA workspace does not have the Windows `py` launcher, Python 3.13, or PySide6 installed. Therefore, the final PyInstaller EXE build and interactive Qt smoke testing could not be executed here. The build script and UI wiring were statically reviewed; run `build.bat` and exercise the UI on a Windows machine with Python 3.13 and project dependencies installed.
