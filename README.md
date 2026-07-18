# Excel Management System

Excel Management System is an offline Windows desktop application for managing `.xlsx` workbooks. Excel is the only business-data store: no database, server, or internet connection is used at runtime.

## Requirements

- Windows 10 or later
- Python 3.13 for source execution and builds
- Dependencies from `requirements.txt`

## Run from source

From the project folder:

```bat
py -3.13 -m pip install -r requirements.txt
py -3.13 main.py
```

On the first launch, the application creates the initial account if `users.json` has no users:

- Username: `admin`
- Password: `Admin@123`

Change this password immediately after signing in.

## Features

- Local bcrypt-protected accounts with Admin, Editor, and Viewer roles
- Open, save, Save As, refresh, and back up `.xlsx` workbooks
- Search every column while typing, with case-insensitive partial matching and row highlighting
- Add, edit, delete, validate, and undo unsaved records
- Export filtered records or all records to `.xlsx`
- Pageable, sortable, resizable table view for large worksheets
- Recent files, remembered last workbook, persistent window state, and light/dark themes
- Offline PyInstaller single-EXE packaging

## Roles

| Role | Allowed operations |
| --- | --- |
| Admin | All workbook operations, password change, and user management |
| Editor | Open, search, export, add, edit, delete, save, and refresh |
| Viewer | Open, search, sort, export, and refresh |

## Keyboard shortcuts

| Shortcut | Action |
| --- | --- |
| `Ctrl+O` | Open workbook |
| `Ctrl+S` | Save workbook |
| `Ctrl+Shift+S` | Save As |
| `Ctrl+F` | Focus search |
| `Ctrl+E` | Export filtered data |
| `Ctrl+Shift+E` | Export all data |
| `Ctrl+N` | Add record |
| `Ctrl+Z` | Undo unsaved record change |
| `Delete` | Delete selected record |
| `F5` | Reload workbook |

## Excel behavior

- Only `.xlsx` workbooks are supported.
- The active worksheet is read into a pandas DataFrame.
- Saving creates a timestamped backup in a `backups` folder beside the target workbook before overwrite.
- Existing worksheet formatting, table definitions, pane settings, widths, and other worksheets are retained where possible.
- CRUD changes remain in memory until **Save** or **Save As** succeeds.
- Export creates a new `.xlsx` file and never overwrites an existing export target.

## Build the EXE

Install the requirements, then run:

```bat
build.bat
```

The output is `dist\ExcelManagementSystem.exe`. Accounts and preferences are stored in `%LOCALAPPDATA%\Excel Management System`, so source and EXE launches use the same login and settings. Existing `users.json` and `config.json` files beside the source or EXE are migrated automatically on the first updated launch.

## Project structure

```text
main.py                  Application entry point
models/                  Domain objects and in-memory workbook state
services/                Authentication, settings, and Excel operations
ui/                      PySide6 windows, dialogs, and table model
utils/                   Shared dialogs and record validation
styles/                  Light and dark Qt stylesheets
tests/                   Automated regression tests
sample.xlsx              Example workbook
```

## Verification

Run the automated test suite with:

```bat
py -3.13 -m unittest discover -s tests -v
```

See `QA_REPORT.md` for the latest QA review and environment-specific verification notes.
