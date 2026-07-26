# LAN Client-Server Migration Plan

## Scope and constraints

The existing Excel Management System is a Python/PySide6, single-computer desktop application. This plan adds a dedicated person record experience, persistent photos, configurable fields, and offline LAN sharing while retaining `.xlsx` as the authoritative business-data store.

The server will run on one approved Windows 11 PC. Client PCs will communicate only with that server over the local network; no internet or cloud service will be required. Clients must never write the server workbook directly.

This document is a design plan only. It deliberately does not remove or rewrite working features before their replacements are verified.

## Current architecture

```text
main.py
  |- ApplicationDataService       -> local %LOCALAPPDATA% folder
  |- AuthService                  -> local users.json + bcrypt
  |- SettingsService              -> local config.json
  |- LoginWindow                  -> creates Session
  `- MainWindow
       |- WorkbookState           -> in-memory pandas DataFrame, filter/sort/page/undo
       |- ExcelService            -> openpyxl/pandas workbook read/write/export/backup
       |- DataFrameModel          -> visible page in Qt table
       |- RecordDialog            -> generic add/edit form from column headers
       `- UserManagementDialog    -> local account CRUD
```

### Current data flow

1. Each desktop process authenticates against its own local `users.json`.
2. Each desktop process opens an `.xlsx` file directly into an in-memory pandas `DataFrame`.
3. Add, edit, and delete change only that process's `WorkbookState` until Save.
4. Save rewrites the active worksheet through `ExcelService`, with a timestamped backup beside the workbook.
5. Search, sorting, pagination, export, themes, recent files, and window state are desktop-local concerns.

### Current record identifier

There is **no application-enforced, workbook-independent unique record identifier** today.

- `sample.xlsx` has an `Employee ID` column (`EMP-001`, etc.), but it is sample data rather than an enforced application rule.
- The personnel sample uses fields such as `S No` and `Army No`, again without enforcement by the application.
- `WorkbookState` uses the pandas row index to target edits and deletes. This index is only valid inside one loaded DataFrame and can change after reload, sort, deletion, or another client's save.

The server migration must introduce a non-editable `Record ID`/`Person ID` UUID column for every person record. Existing natural identifiers (for example `Army No` or `Employee ID`) remain business fields and may be configured as unique, but are not a safe replacement for a system ID.

## Components that can be reused

| Current file/component | Reuse approach |
| --- | --- |
| `models/user.py` | Reuse `User` and `UserRole`; extend only if server sessions need additional metadata. |
| `models/session.py` | Reuse role predicates; make server-issued session identity authoritative. |
| `models/workbook_state.py` | Reuse local filtering, sorting, pagination, visible-page state, and unsaved-change UX. Replace pandas-index mutation targets with stable record IDs. |
| `services/auth_service.py` | Reuse bcrypt hashing, validation, role safeguards, and JSON format concepts. Move the active user store to the server. |
| `services/excel_service.py` | Reuse `.xlsx` read, grouped-header handling, style-preserving writes, export, backups, and search helper. Wrap it behind a server-only workbook repository. |
| `services/settings_service.py` | Reuse for client-only theme, window state, last server address, and recent server-managed workbooks. |
| `services/application_data_service.py` | Reuse for client-local settings; add a separate server data-root configuration. |
| `ui/dataframe_model.py` | Reuse table rendering, row highlighting, and pagination integration. |
| `ui/main_window.py` | Retain the professional shell, toolbar, search, table, status bar, themes, and keyboard shortcuts; replace direct `ExcelService` calls with a data-provider interface. |
| `ui/login_window.py` | Reuse presentation; authenticate through a server client when LAN mode is enabled. |
| `ui/record_dialog.py` | Reuse only as a fallback generic editor. Evolve field rendering through schema definitions. |
| `ui/user_management_dialog.py` | Reuse UI intent; route actions to server-authorized user administration. |
| `utils/record_validation.py` | Reuse baseline validation; extend with field types, required rules, and server-side uniqueness checks. |
| `utils/dialogs.py`, `styles/` | Reuse unchanged. |
| Existing tests | Preserve and extend. Excel service tests remain server-repository tests after layering. |

## Files that must be modified

| File | Required change |
| --- | --- |
| `main.py` | Add explicit startup mode/configuration: client mode by default; server executable/service as a separate entry point. Build dependency injection around a local or remote data provider during transition. |
| `models/session.py` | Carry a server session token/expiry or a session handle, without storing passwords. |
| `models/workbook_state.py` | Store/operate on stable `Record ID` values; add server revision tracking and conflict state rather than treating row indexes as identities. |
| `services/auth_service.py` | Run only on the server in LAN mode; add caller authorization boundaries and no client-side user-file writes. |
| `services/excel_service.py` | Remain workbook-format implementation, but be called only by a server-side repository. Add explicit schema/metadata sheet support and safe column creation. |
| `services/settings_service.py` | Add client settings for server URL, TLS/certificate choice if later needed, connection timeout, and last selected server workbook. |
| `services/application_data_service.py` | Separate client application data from server data root; do not migrate central `users.json` to every client. |
| `ui/login_window.py` | Add server address/status and offline connection error handling; never cache password. |
| `ui/main_window.py` | Use an abstract record service/API client for open, refresh, CRUD, schema, export, and change notifications. Add a Person Details launch action. |
| `ui/record_dialog.py` | Render fields from schema metadata, including system fields, required/custom fields, validation types, and read-only `Record ID`. |
| `ui/user_management_dialog.py` | Use API calls and show server-side validation results. Restore the missing `show_error` import before any later refactor; its current no-selection error path raises `NameError`. |
| `utils/record_validation.py` | Add type-aware validation (text, date, number, boolean, choice), field-level required status, and stable-ID duplicate checks. |
| `requirements.txt` | Add the selected offline-packaged HTTP server/client libraries only when the server phase begins. |
| `build.bat` | Build client EXE; add a separate server build or service installer script. Include required runtime assets. |
| `README.md`, `QA_REPORT.md` | Document server installation, firewall scope, client setup, backup/recovery, and multi-user limitations. |
| `tests/*` | Add unit, integration, concurrent-write, authorization, migration, photo, custom-field, and LAN reconnection coverage. |

## New files and folders

### Source folders

```text
server/
  __init__.py
  main.py                    # Server process entry point
  api.py                     # Local-LAN HTTP routes
  workbook_repository.py     # Exclusive Excel read/write boundary
  auth_repository.py         # Central users.json access
  photo_store.py             # Server-side photo validation/storage
  schema_repository.py       # Workbook metadata/custom-field definitions
  concurrency.py             # In-process lock, revisions, write queue
  change_feed.py             # Revision polling/change notification support
  configuration.py           # Server port, data root, allowed LAN binding

models/
  person_record.py           # Stable Person/Record ID and normalized record payload
  field_definition.py        # Field name, type, required, default, visibility, uniqueness
  record_change.py           # Revision, actor, timestamp, conflict metadata
  server_configuration.py    # Client/server connection configuration model

services/
  record_service.py          # UI-facing record provider protocol/facade
  lan_api_client.py          # Offline LAN HTTP client implementation
  schema_service.py          # Field-definition validation and mutations
  photo_service.py           # Client photo upload/download/cache facade
  connection_service.py      # Connection health and reconnect state
  local_cache_service.py     # Read-only cache for temporary server disconnection

ui/
  person_details_window.py   # Dedicated person profile view/edit window
  custom_field_dialog.py     # Admin-only custom field creation and management
  server_connection_dialog.py# Configure/test LAN server address
  photo_widget.py            # Photo preview, select, replace, remove controls

tests/
  test_workbook_repository.py
  test_schema_repository.py
  test_photo_store.py
  test_lan_api.py
  test_concurrent_updates.py
  test_client_server_migration.py

scripts/
  run_server.bat
  build_server.bat
  build_client.bat
```

### Server runtime data folders (not committed to Git)

```text
<server-data-root>/
  workbook/
    personnel.xlsx           # Authoritative Excel workbook
  photos/
    <record-id>.jpg          # One validated image per record, or original extension with metadata
  backups/
    ...                      # Timestamped workbook backups
  users.json                 # Central bcrypt account store
  server-config.json         # Port/data-root settings; no passwords
  logs/
    server.log
```

Photos must be stored as server-side files, not DataFrame values and not remote client file paths. The Excel row stores only the stable `Record ID`; photo lookup is by that ID. A future metadata sheet may optionally record photo filename, content type, checksum, and update timestamp.

## Proposed persisted workbook conventions

The visible worksheet remains the main business-data table. The server adds and maintains:

1. A required hidden/protected `Record ID` column with UUID values.
2. A hidden `__EMS_Metadata` worksheet containing workbook schema version, field definitions, revision, and migration history.
3. A hidden `__EMS_Audit` worksheet containing append-only change summaries where feasible: record ID, operation, actor, timestamp, expected revision, resulting revision. This is not a replacement for a database; it is an Excel-backed audit log.
4. Server-owned revision metadata. Every write checks the revision the client loaded. A stale client receives a conflict response instead of silently overwriting another user's changes.

Default additional person fields should be introduced as normal schema fields, for example `Remarks`, `Feedback`, `Photo Updated At`, and `Last Updated By`. Their exact required status and visibility must be confirmed with users before implementation.

## Multi-user design problems in the current application

1. **Direct workbook writes create lost updates.** Each process loads a full DataFrame and later rewrites the worksheet. Two users saving independently can overwrite each other's edits.
2. **No durable record identity exists.** Pandas indexes are process-local and unsuitable for client-server CRUD, photo mapping, audit entries, or conflict detection.
3. **No concurrency lock or revision check exists.** Workbook backups protect recovery but do not coordinate users or prevent stale saves.
4. **Authentication is per computer.** `users.json` is stored in each application's local application-data folder, so users, passwords, and roles diverge across PCs.
5. **Authorization is primarily UI-side.** A malicious or incompatible client could bypass toolbar restrictions. The server must enforce all role checks.
6. **No change propagation exists.** Refresh reads the local path only; clients cannot learn that another user changed data.
7. **Recent-file and auto-open behavior assumes local paths.** These paths will not be reliable client-to-client and must be replaced with server workbook identifiers.
8. **Custom fields lack schema metadata.** Adding an Excel column is possible but currently has no typed definition, permission model, default value, or consistent group-header placement.
9. **Photos have no lifecycle.** There is no record-to-photo mapping, file validation, thumbnail/cache strategy, deletion policy, or server-side authorization.
10. **Current UI has a known local error path.** `ui/user_management_dialog.py` calls `show_error` in no-selection branches but does not import it. Fix this in the first stabilization phase.
11. **Excel is not a multi-writer data engine.** The Excel file must be opened and written exclusively by the server process. No client, Excel desktop instance, sync product, or network share should write it while the server is active.

## Target LAN architecture

```text
Windows 11 Server PC
  EMS Server process (one writer, LAN-only listener)
    |- central users.json / bcrypt authentication
    |- authorization and session validation
    |- Excel workbook repository (exclusive read/write queue)
    |- photos directory
    |- schema and audit metadata sheets
    `- REST-style JSON API + revision change feed
             ^
             | local LAN only (private firewall rule, no internet)
             v
Windows 11 Client PCs
  EMS Client EXE (PySide6)
    |- login and API client
    |- local UI preferences/cache only
    |- Person Details window
    `- no direct workbook/users.json write access
```

Use a small, packaged Python HTTP API server and standard HTTP(S) client calls. Bind to the approved LAN adapter only, use a configurable port, and restrict Windows Firewall to the Private profile/LAN subnet. Initial deployment can use HTTP on a trusted isolated LAN; a later hardening phase can add local certificate/TLS support without requiring internet.

The server keeps the workbook closed except during controlled repository operations. Each mutation is serialized by one server-side write lock, saved atomically through a temporary file/replace strategy where compatible with formatting retention, then backed up. Clients poll a lightweight revision endpoint initially; push notification can be added later only if justified.

## Incremental migration plan

Every phase leaves a runnable application. Existing local-only workflows remain available until the client has been validated against the server.

### Phase 0 - Stabilize and inventory (no feature removal)

- Fix the missing `show_error` import in `ui/user_management_dialog.py`.
- Add baseline tests for current login, save, grouped-header import, and user-management failure paths.
- Define a supported workbook template and recovery procedure.
- Document the server PC, data-root location, Windows account permissions, backup destination, and prohibited direct access to the central workbook.

**Runnable result:** current single-computer application, with its current Excel workflow unchanged.

### Phase 1 - Stable person identity and schema foundation

- Add a schema migration service that inserts a UUID `Record ID` column only when absent.
- Preserve existing business columns and grouped headers; never repurpose `S No`, `Army No`, or `Employee ID` silently.
- Add hidden metadata worksheet/versioning and a safe rollback backup before migration.
- Define `FieldDefinition` and field types; represent initial `Remarks` and `Feedback` as standard configurable fields.
- Refactor record validation and `WorkbookState` to target `Record ID` rather than row index.

**Runnable result:** local application still opens and saves Excel, now with stable person IDs and schema-aware fields.

### Phase 2 - Dedicated Person Details and photos in local mode

- Add `PersonDetailsWindow` opened by double-click or a toolbar action.
- Display profile information, remarks/feedback, all schema-defined fields, audit summary, and a photo placeholder.
- Add server-compatible photo abstraction, but initially store photos in a local application/workbook-adjacent `photos/` folder keyed by `Record ID`.
- Validate photos (allowlisted formats, size/dimensions, safe generated filenames), generate thumbnails, and never store client absolute paths in Excel.
- Keep `RecordDialog` as a generic fallback during rollout.

**Runnable result:** local Excel application with person profiles, persistent local photos, and custom default fields.

### Phase 3 - Admin custom fields in local mode

- Add Admin-only custom-field dialog.
- Allow approved field types: text, multiline text, date, number, yes/no, and controlled choice list.
- Save definitions to `__EMS_Metadata`; append normal fields to the Excel data schema and seed defaults for existing rows.
- Protect system fields (`Record ID`, audit/revision fields) from deletion/rename. Provide deactivation rather than destructive removal for used custom fields.
- Test add/edit/export/search against custom fields and grouped-header workbooks.

**Runnable result:** local application supports user-created columns without breaking ordinary Excel operations.

### Phase 4 - Server repository and central authentication

- Build the server process and move the authoritative workbook, `users.json`, photos, backups, and metadata to the server data root.
- Move `AuthService` execution to the server. Clients submit credentials only over the LAN API; passwords remain bcrypt hashes on the server.
- Implement a workbook repository with exclusive write lock, backup-before-write, revision counter, structured errors, and audit entries.
- Add API endpoints for health, login/logout, current user, list/search records, record details, schema, and authorized CRUD.
- Keep a local-provider adapter so automated tests and emergency local operation can continue during integration.

**Runnable result:** server can safely manage Excel centrally; existing desktop remains runnable in local mode.

### Phase 5 - LAN client mode and synchronized updates

- Add a server-connection dialog and persistent client-only server address settings.
- Replace direct workbook operations in `MainWindow` with the provider/API facade in client mode.
- Implement revision polling after mutations and at a modest configurable interval; show connection state and manual Refresh.
- Send expected revision on each edit/delete. On conflict, show a comparison/refresh prompt; never overwrite automatically.
- Server enforces Admin/Editor/Viewer permissions for every API request.
- Disable direct Open/Save/Save As paths in client mode except explicit controlled import/export workflows.

**Runnable result:** multiple Windows 11 clients can work through one LAN server and see updates after revision polling/refresh without corrupting the workbook.

### Phase 6 - Deployment, recovery, and hardening

- Package separate client and server EXEs or server run script.
- Add a server setup guide: fixed/reserved LAN address, private-firewall rule, shared data root permissions, backup schedule, and restore drill.
- Add server health/status screen, controlled shutdown, structured logs, data-integrity checks, and audit review.
- Test two-client simultaneous edits, server restart during write, client network loss/reconnect, workbook lock by Excel, photo replacement/delete, custom-field migration, and backup restore.
- Optionally add LAN TLS with a locally deployed certificate after baseline HTTP deployment is stable.

**Runnable result:** deployable offline LAN system with documented operational procedures.

## Acceptance criteria before enabling LAN mode for users

- One and only one server process has write access to the authoritative workbook.
- All existing records have valid non-empty unique `Record ID` values.
- Server-side authorization rejects prohibited actions even if a client UI is modified.
- Two concurrent edits to the same record result in an explicit conflict, never silent data loss.
- A client can see another client's completed update after the supported refresh/poll interval.
- Photos remain available after client restart and are inaccessible to unauthorized roles.
- Custom fields appear consistently in list, detail, edit, search, save, and export paths.
- A backup/restore drill proves that the Excel workbook, photos, users, and metadata recover together.
- The server and clients work with no internet connection.

## Decisions required before implementation

1. Which existing column, if any, should be configured as a business-unique value (`Army No`, `Employee ID`, or another field)?
2. Who may view, upload, replace, or remove profile photos: Admin only, Admin/Editor, or all authenticated users?
3. Which roles may create, deactivate, or alter custom fields? Recommended: Admin only.
4. What is the expected client count and maximum record/photo volume?
5. Should `Remarks` and `Feedback` be separate fields with author/timestamp history, or simple editable text fields?
6. Should the server operate as a visible desktop utility, a Windows scheduled task, or a Windows service?
7. What is the approved server PC/data-drive backup policy and who may access that folder?
