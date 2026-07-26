# Final QA and Security Review

Date: 2026-07-26  
Scope: migrated PySide6 LAN client, FastAPI server, Excel storage, photos, custom fields, audit history, and Windows packaging.

## Result

**Release candidate passed.** All critical and high-severity findings identified during this review were fixed.

## Verification performed

- Full automated regression suite: **62 passed**.
- Server/API and RemoteRepository integration suite after the stable-ID migration: **12 passed**.
- Syntax compilation passed for `main.py`, `models`, `services`, `repositories`, `server`, `ui`, and `utils`.
- Client package produced: `client_dist\ExcelManagementClient.exe`.
- Server package produced: `server_dist\ExcelManagementServer.exe`.
- Administrator provisioning package produced: `server_dist\ExcelManagementServerSetup.exe`.

The test coverage verifies:

- Server construction, health endpoint, login, logout/token revocation, and server restart behavior.
- Admin, Editor, and Viewer server-side permissions.
- All-column partial/case-insensitive search, including the 10,000-row performance case.
- Person Details controls, read-only Viewer behavior, fixed long-text fields, and dynamic typed custom fields.
- Add/edit/delete, export, Excel schema upgrades, formatting preservation, backups, atomic writes, and corrupted/locked-workbook errors.
- Valid, invalid, oversized, replacement, removal, and restart-persistent profile photos.
- Two-client optimistic-concurrency conflicts and HTTP 409 reload data.
- Global version polling behavior, cross-client photo refresh/cache invalidation, and server-unavailable handling.
- Audit access controls, filtering, and field/photo/custom-definition audit records.

## Issues fixed in this review

1. Removed the known default administrator account path. Account setup is now explicit and interactive through `server.setup_admin` / `ExcelManagementServerSetup.exe`; credentials are never embedded in production code or documentation.
2. LAN-bound server configurations now require a unique token secret of at least 32 characters and reject the shipped placeholder.
3. Added logout. The client clears its in-memory token and the server keeps a one-way, in-memory revocation entry so a logged-out bearer token is rejected.
4. Replaced unstable pandas-row API identifiers with persisted `InternalRecordId` UUIDs. The server migrates existing workbooks safely and uses these IDs for CRUD, photos, concurrency, and audit events across restart/delete/save cycles.
5. Fixed `client_build.bat`: PyInstaller now receives project-root theme and asset paths instead of resolving them relative to the build-spec directory.
6. Added explicit corrupted/locked Excel and invalid/oversized server photo upload tests.
7. Added audit read/write failure visibility and configuration/application-data fallback logging; recoverable failures are no longer silently hidden.

## Static review

- No production Python `TODO`, `FIXME`, bare `pass`, or debug `print` statements found.
- No GUI module accesses pandas, openpyxl, ExcelService, or PhotoService directly.
- Client server mode does not open, save, or access the central Excel workbook/photos filesystem.
- Passwords are bcrypt hashes only. Audit entries exclude passwords, tokens, and image bytes.
- Desktop audit UI is read-only; server permits audit history only to Admin users.

## Remaining limitations

- The default LAN transport is HTTP, as specified for a trusted offline LAN. Use only a private, controlled network. If policy requires protection against LAN packet capture, terminate HTTPS/TLS at a local reverse proxy or extend the deployment with an internal certificate.
- Logout revocations are intentionally in-memory; a server restart invalidates sessions when an ephemeral secret is used, but configured-secret tokens may be valid again until their normal expiry. Restarting the server after a security incident remains the recommended immediate containment action.
- The generated EXEs are not code-signed. Sign them with the organization’s Windows code-signing certificate before broad client deployment to reduce SmartScreen warnings.
- Excel remains a file-based store. The server serializes writes and creates backups, but restore drills and server-folder NTFS access controls remain operational responsibilities.

## Exact deployment steps

1. On a build PC, run `client_build.bat` and `server_build.bat`.
2. On the server PC, create a restricted folder and copy `ExcelManagementServer.exe`, `ExcelManagementServerSetup.exe`, `server_start.bat`, and `server_config.example.json` into it.
3. Copy the authoritative workbook to the configured `data\authoritative.xlsx` location.
4. Copy `server_config.example.json` to `server_config.json`. Set the server private-LAN bind address or wildcard binding, chosen port, workbook path, data root, and a unique token secret of at least 32 characters.
5. Run `ExcelManagementServerSetup.exe` locally on the server PC and create the first Admin account. Keep `server_data\users.json` restricted to server administrators.
6. Add a Windows Firewall inbound TCP rule only for the Private profile and the selected port. Follow `SERVER_SETUP.md` for DHCP reservation/static-address and Task Scheduler guidance.
7. Start `ExcelManagementServer.exe` or `server_start.bat`; check `/health` locally and from one authorised client.
8. On every client PC, copy `ExcelManagementClient.exe` and `client_config.example.json`, rename the configuration to `config.json`, and set `data_mode` to `server` plus the server URL.
9. Confirm login, search, Person Details/photo display, permitted edit, audit history as Admin, and offline error behavior before go-live.
10. Back up the workbook, `server_data`, photos, and audit files on a controlled schedule; test restore before production use.

## Final repository-wide verification (2026-07-26)

Commands run from the project root:

```powershell
$env:QT_QPA_PLATFORM='offscreen'; & "$PWD\.venv\Scripts\python.exe" -m unittest discover -s tests -v
& "$PWD\.venv\Scripts\python.exe" -m compileall -q main.py models services repositories server ui utils
& "$PWD\.venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --onefile --windowed --name "ExcelManagementClient" --distpath "client_dist" --workpath "client_build" --specpath "client_build" --collect-all bcrypt --collect-all openpyxl --collect-all pandas --collect-all PIL --add-data "$PWD\styles;styles" --add-data "$PWD\assets;assets" --exclude-module server "$PWD\main.py"
& "$PWD\.venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --onefile --console --name "ExcelManagementServer" --distpath "server_dist" --workpath "server_build" --specpath "server_build" --collect-all bcrypt --collect-all openpyxl --collect-all pandas --collect-all PIL --collect-all fastapi --collect-all starlette --collect-all uvicorn --collect-all multipart --collect-submodules server "$PWD\server\main.py"
```

Results:

- Unit/integration/UI suite: **62 tests passed**.
- Python compilation: **passed**.
- Fresh client PyInstaller build: **passed**; `client_dist\ExcelManagementClient.exe` produced.
- Fresh server PyInstaller build: **passed**; `server_dist\ExcelManagementServer.exe` produced.
- A separate fresh provisioning build also passed; `server_dist\ExcelManagementServerSetup.exe` was produced.

The multi-client/LAN behaviors were tested through isolated FastAPI and Uvicorn integration tests, including two authenticated remote repositories, server restart, polling data-version detection, photo retrieval after restart, and HTTP 409 conflict handling. Physical deployment across separate Windows PCs and a real firewall/router were not performed in this workspace; use the deployment checklist above for that operational verification.
