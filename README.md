# Excel Management System

Excel Management System is an offline Windows desktop application for managing `.xlsx` workbooks. Excel is the only business-data store: no database or internet connection is used at runtime.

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

For server mode, provision the first administrator locally on the designated server PC before starting the service:

```bat
py -3.13 -m server.setup_admin
```

The command securely prompts for the administrator username and password; no default credentials exist. Local development can provision an explicit local account file with `python -m server.setup_admin --users-path users.json`.

## Features

- Local bcrypt-protected accounts with Admin, Editor, and Viewer roles
- Open, save, Save As, refresh, and back up `.xlsx` workbooks
- Search every column while typing, with case-insensitive partial matching and row highlighting
- Add, edit, delete, validate, and undo unsaved records
- Export filtered records or all records to `.xlsx`
- Pageable, sortable, resizable table view for large worksheets
- Dedicated Person Details window with local, persistent JPG/JPEG/PNG profile photos
- Fixed additional-information fields for Remarks, Feedback, Observations, Previous Awards, Courses, Special Achievements, and General Notes
- Admin-managed custom person fields with typed validation and stable Excel-backed values
- Recent files, remembered last workbook, persistent window state, and a high-contrast dark theme
- A **Columns** control for hiding or restoring table columns locally without changing Excel data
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
- When an older non-empty workbook is opened, any missing fixed additional-information columns are appended without reordering existing columns. Save the workbook to retain this safe upgrade.

## Profile photos

- Photos are copied to `%LOCALAPPDATA%\Excel Management System\data\photos`; Excel stores only a relative `PhotoPath` value.
- The filename uses a unique record identifier, never the person's name. By default the app recognizes `Army Number`, `Army No`, `Service Number`, `Personnel ID`, `Employee ID`, `Record ID`, `Unique ID`, or `ID`.
- A record with a blank or duplicate ID cannot have its photo changed until the ID is corrected. Set `photo_id_column` in `config.json` to use another stable identifier column.
- `max_photo_size_mb` and `max_photo_dimension` in `config.json` control upload size and resize limits. Normal-sized images are copied unchanged.
- Photos are not embedded in Excel. Editors and Admins can upload, change, or remove them from Person Details; Viewers remain read-only.

## Custom person fields

- Administrators use **Manage Fields** to add, rename, reorder, enable/disable, or delete a managed definition.
- Definitions are stored in the workbook's `FieldDefinitions` worksheet. Their `FieldId` is immutable; saved values use a matching `Custom_<FieldId>` Records column, so changing a label or field name does not lose existing values.
- Editors can edit only fields marked **Editors may edit**. Viewers can view values but cannot edit them or field definitions.
- Field names must be safe Excel identifiers. Supported controls are single-line text, multiline text, integer, decimal, date, boolean, and choice list.
- Deleting a field with existing values disables it instead, preserving historical Records data.

## Build the local-development EXE

Install the requirements, then run:

```bat
build.bat
```

The output is `dist\ExcelManagementSystem.exe`. Use [client_build.bat](C:\Users\rajud\Downloads\ExcelManagementSystem\client_build.bat) for distributable LAN client builds.

## LAN client-server mode

The desktop client defaults to LAN server mode. It authenticates against the FastAPI server, keeps its access token only in memory for the active session, and never accesses the authoritative workbook, photos, backups, field definitions, or audit data directly.

On the designated Windows 11 server PC, copy the authoritative workbook to the project folder (or set its location in `server_config.json`), then run:

```bat
py -3.13 -m pip install -r requirements.txt
py -3.13 -m server.main
```

`server_config.json` defaults to `localhost`, which does not accept network connections. To allow the local LAN, set `host` to the server PC's private LAN address or use the documented wildcard binding and configure the Windows Firewall only for the trusted private network. A unique token secret of at least 32 characters is mandatory for LAN bindings.

Only the server process accesses the configured workbook, backups, `FieldDefinitions`, photos, exports, and audit log. It keeps the workbook in memory, serializes writes with a lock, creates a backup, writes a same-volume temporary `.xlsx`, and then atomically replaces the configured workbook where Windows supports it. API users authenticate with existing bcrypt-backed accounts and server-enforced Admin, Editor, and Viewer permissions.

When first started against an older workbook, the server safely appends internal `RecordVersion`, `LastModifiedAt`, and `LastModifiedBy` columns without reordering existing fields. Clients must send the `record_version` returned when loading a record for every update, deletion, or photo change. A stale write returns HTTP `409` with a clear conflict message and `latest_record`, allowing the client to reload rather than silently overwriting another user's changes. The server also exposes a global `data_version` that changes after each committed workbook write.

Configure the desktop client in `config.json`:

```json
{
  "data_mode": "server",
  "server_url": "http://SERVER_NAME_OR_PRIVATE_ADDRESS:PORT",
  "server_timeout_seconds": 4,
  "server_retries": 1,
  "server_poll_interval_seconds": 5
}
```

The status bar shows **Server: connected** or **Server: unavailable**. Login, initial refresh, live search, main record create/update/delete calls, and the configurable five-second global-version poll run on Qt background threads so LAN latency does not freeze the window. A changed version triggers one controlled refresh of the current search results and custom-field definitions. Open details with no edits refresh automatically; edited details explicitly offer **Reload** or **Keep Editing**. Set `data_mode` to `local` only for explicit offline development or recovery; this is the only mode that permits direct local workbook access.

Profile photos are uploaded as authenticated multipart requests and stored only in the server's `data/photos` directory. Clients receive authenticated image bytes; they never need a Windows shared folder. Each client keeps an in-memory cache keyed by record ID and server record version, which is invalidated automatically when a photo or its metadata changes. Person Details shows a loading or unavailable placeholder when needed.

The server also maintains a central, append-only audit trail. It records successful and failed business mutations with UTC timestamp, username, supplied client computer name, action, record/field-definition ID, changed fields, and safe old/new values. It never records plaintext passwords, session tokens, or image contents. Only Administrators can open **Audit History** in the client toolbar, filter it, or export the visible history to an Excel file.

## Server PC setup

Install the FastAPI server only on the designated Windows 11 server PC. Build it with `server_build.bat`, then copy the resulting EXE and configuration into a restricted deployment folder. Run `server_start.bat` for a visible troubleshooting console.

Use `SERVER_SETUP.md` for the complete server-PC procedure: data-folder permissions, private-LAN firewall rule, DHCP reservation/static IP guidance, backups/restoration, logs, health checks, and Task Scheduler startup. Copy `server_config.example.json` to `server_config.json`, set a long random token secret, and do not hard-code a client address in the server package.

## Client PC setup

On the build PC, double-click `client_build.bat`. It creates `client_dist\ExcelManagementClient.exe` and `client_config.example.json`. The client EXE contains Python and all required runtime packages, themes, and bundled assets; target Windows 11 client PCs do **not** need Python or internet access.

For each Windows 11 client PC:

1. Copy `ExcelManagementClient.exe` and `client_config.example.json` to a local folder such as `C:\Program Files\Excel Management Client` (or another folder the user can run from).
2. Copy `client_config.example.json` to `config.json` in that same folder.
3. Edit `config.json` in a text editor. Set `data_mode` to `server` and set `server_url` to the server PC's stable private DNS name or DHCP-reserved/static private address and port.
4. Double-click `ExcelManagementClient.exe` and sign in with a server account.

Example client configuration:

```json
{
  "data_mode": "server",
  "server_url": "http://SERVER_NAME_OR_PRIVATE_IP:8765"
}
```

On first run, the client copies its configuration into `%LOCALAPPDATA%\Excel Management System\config.json`, where local UI preferences are kept. The access token stays in memory only for that active session; passwords are never saved. Do not copy the authoritative workbook, photos folder, backups, or `server_data` to a client PC. A client needs only its desktop application, its local configuration, and LAN access to the server URL.

Client verification after installation:

1. Sign in successfully.
2. Confirm the status bar reports **Server: connected**.
3. Search for a known record, open **View Details**, and confirm an existing profile photo displays.
4. As an Editor or Admin, edit an allowed field and confirm the server-save message appears; check the same update from another client after refresh.
5. Stop the server temporarily and confirm the client shows **Server unavailable** rather than crashing.

## Project structure

```text
main.py                  Application entry point
models/                  Domain objects and in-memory workbook state
services/                Authentication, settings, and Excel operations
repositories/            UI-facing data-access contract and local Excel adapter
server/                  Optional LAN FastAPI server, atomic workbook store, and API security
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
