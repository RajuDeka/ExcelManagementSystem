# Excel Management System — Deployment and User Run Book

This package is for an offline Windows 11 local-area-network installation. One PC is the **Server PC** and holds the central Excel workbook. All other PCs are **Client PCs**. The client PCs do not need Python, internet access, a shared drive, or direct access to the Excel file.

## Package layout

```text
ExcelManagementSystem_Deployment\
  RUNBOOK.md
  SERVER_PC\
    ExcelManagementServer.exe
    ExcelManagementServerSetup.exe
    server_start.bat
    server_config.example.json
  CLIENT_PC\
    ExcelManagementClient.exe
    client_config.example.json
```

Do not copy `server_data`, the central workbook, backups, photos, user accounts, or audit logs to a Client PC.

## Part 1 — Server PC installation

Perform these steps once on the designated Windows 11 Server PC.

1. Copy the entire `SERVER_PC` folder to a protected local folder, for example:

   ```text
   C:\ExcelManagementServer
   ```

2. Inside that folder, create a `data` folder and copy the central workbook into it with this exact name:

   ```text
   C:\ExcelManagementServer\data\authoritative.xlsx
   ```

   The current workbook can be renamed to `authoritative.xlsx` when copying it. Do not leave Excel open on this file while the server is running.

3. Copy `server_config.example.json` and rename the copy to `server_config.json`.

4. Open `server_config.json` in Notepad. Keep the `workbook` and `data_root` values as they are. Replace `REPLACE_WITH_A_LONG_RANDOM_SECRET` with a unique secret of at least 32 characters. Do not use a password or publish this secret.

   To generate a safe secret in PowerShell, run:

   ```powershell
   $bytes = New-Object byte[] 48
   [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
   [Convert]::ToBase64String($bytes)
   ```

   Copy the output into the JSON value, preserving the quotation marks around it.

5. Create the first administrator account. Open PowerShell in `C:\ExcelManagementServer` and run:

   ```powershell
   .\ExcelManagementServerSetup.exe
   ```

   Enter the administrator username and password when prompted. There is no default username or password.

6. Allow trusted LAN traffic through Windows Firewall. Open PowerShell **as Administrator** and run:

   ```powershell
   New-NetFirewallRule -DisplayName "Excel Management System LAN Server" -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8765 -Profile Private
   ```

   Do not create a Public-network rule.

7. Start the server by double-clicking `server_start.bat`. Leave its console window open while testing. The server is running when the console reports that it is listening.

8. On the Server PC, verify it with:

   ```powershell
   Invoke-RestMethod http://localhost:8765/health
   ```

   Expected result: `status` is `ok`.

9. Find the server PC's private LAN address by running:

   ```powershell
   ipconfig
   ```

   Use the IPv4 address of the active LAN/Wi-Fi adapter. Prefer a DHCP reservation or a static private address so client configuration does not change.

### Server data created automatically

After the first successful start, the server creates `server_data`. Keep this folder private and back it up along with `data\authoritative.xlsx`.

- `server_data\users.json` — encrypted password hashes and roles
- `server_data\data\photos` — centrally stored profile photos
- `server_data\audit\events.jsonl` — audit history
- `server_data\logs\server.jsonl` — server logs
- `server_data\exports` — server-generated exports

The server creates Excel backups before committed workbook writes. Do not manually edit the central workbook while the server is running.

## Part 2 — Client PC installation

Perform these steps on every Windows 11 Client PC.

1. Copy the `CLIENT_PC` folder to a local folder, for example:

   ```text
   C:\ExcelManagementClient
   ```

2. Copy `client_config.example.json` and rename the copy to `config.json`.

3. Open `config.json` in Notepad and replace the example server address with the Server PC's private LAN address:

   ```json
   {
     "data_mode": "server",
     "server_url": "http://192.168.1.10:8765",
     "server_timeout_seconds": 4,
     "server_retries": 1,
     "server_poll_interval_seconds": 5
   }
   ```

   Replace `192.168.1.10` with the actual Server PC address. Do not add a workbook path or a shared-drive path.

4. Double-click `ExcelManagementClient.exe` and sign in using an account created on the Server PC.

5. Confirm the bottom-right status says `Server: connected`.

### Important configuration note

On first start, the client copies its configuration to:

```text
%LOCALAPPDATA%\Excel Management System\config.json
```

If the server address is changed later, edit that local file or delete it while the client is closed, then start the client again so it copies the new folder-level `config.json`.

## Part 3 — How to use the application

### Roles

| Role | Permissions |
| --- | --- |
| Admin | All record functions, account management, custom fields, audit history |
| Editor | Search, view, add, edit, delete, export, photo changes where permitted |
| Viewer | Search, view, export only |

### Everyday actions

- **SEARCH**: Type part of a value to search all fields. Matching rows are highlighted.
- **VIEW DETAILS**: Select a row first, then click `VIEW DETAILS` or double-click the row.
- **EDIT**: Select a row first, then click `EDIT`. In LAN mode this opens the editable Person Details window.
- **ADD**: Opens a compact, scrollable form for a new record. Save sends the new record to the server immediately.
- **DELETE**: Select a row, click `DELETE`, then confirm. The server applies permissions and version checks.
- **REFRESH**: Reloads the current data from the server.
- **COLUMNS**: Hide or restore columns only on the current client PC. It never deletes Excel data. Select `SHOW ALL` to restore every column.
- **EXPORT FILTERED / EXPORT ALL**: Creates an Excel copy on the current client PC.

### Person Details and photos

Select a row and open `VIEW DETAILS` or `EDIT`.

- The profile photo is stored centrally on the Server PC, not inside Excel.
- Admins and Editors can upload, change, or remove supported JPG, JPEG, and PNG photos.
- Click `SAVE` in Person Details to save edited text fields. Server changes are committed immediately and do not require a workbook Save button.
- Viewers can inspect details but cannot edit or change photos.

### Admin features

- **MANAGE USERS**: Create accounts, change roles, and remove users.
- **MANAGE FIELDS**: Create and manage custom record fields. Existing workbook columns are not deleted here.
- **AUDIT HISTORY**: View, filter, and export server audit events. Failed operations can also appear in the audit history.

### Concurrent edits

The server detects changes made by another client. If a person was changed after you opened it, the client shows a conflict message instead of silently overwriting the other user's update. Reload the latest record, review it, and make the change again if needed.

## Part 4 — Troubleshooting

### Client says “Server unavailable”

1. Confirm `server_start.bat` is still running on the Server PC.
2. On the Server PC, run the localhost health check from Part 1.
3. Check the Client PC `config.json` server address and port.
4. Confirm both PCs are on the same trusted LAN and the Windows Firewall rule exists on the Server PC.

### The server does not start

1. Check that `data\authoritative.xlsx` exists.
2. Check that `server_config.json` exists and its secret is at least 32 characters.
3. Run `ExcelManagementServerSetup.exe` again if no administrator has been created.
4. Read `server_data\logs\server.jsonl` and the visible `server_start.bat` console output.

### A client still uses an old server address

Close the client and edit or delete:

```text
%LOCALAPPDATA%\Excel Management System\config.json
```

Then start the client again.

### Backup and restore

1. Stop the server with `Ctrl+C` in its console.
2. Copy the current `data\authoritative.xlsx` and complete `server_data` folder to a safe location.
3. Replace `data\authoritative.xlsx` with the selected backup workbook.
4. Restore matching photos from `server_data\data\photos` when restoring an older workbook.
5. Start the server and run the health check.

Never replace the central workbook while the server is running.
