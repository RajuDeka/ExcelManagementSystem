# Windows 11 LAN Server Installation

This guide is for the one Windows 11 PC that owns the authoritative Excel workbook. The server works entirely on the local network after installation; it does not need internet access while running.

## 1. Build or obtain the server package

On a build PC with Python 3.13 and the project dependencies installed, double-click `server_build.bat`. It creates:

```text
server_dist\ExcelManagementServer.exe
server_dist\ExcelManagementServerSetup.exe
server_dist\server_config.example.json
server_dist\server_start.bat
```

The server EXE deliberately uses a console. Keep the console visible while troubleshooting; press `Ctrl+C` for an orderly shutdown. `server_start.bat` starts the EXE when it exists, or runs `python -m server.main` from the project virtual environment during development.

## 2. Prepare the server folder and data

Create a restricted folder such as `C:\ExcelManagementServer` on the designated server PC. Copy the server executable, administrator setup executable, `server_start.bat`, and configuration example from `server_dist` into it, then create this layout:

```text
C:\ExcelManagementServer\
  ExcelManagementServer.exe
  ExcelManagementServerSetup.exe
  server_start.bat
  server_config.json
  data\
    authoritative.xlsx
  server_data\                 created automatically on first start
    users.json
    data\photos\
    audit\events.jsonl
    exports\
    logs\server.jsonl
```

Copy the authoritative workbook into `data\authoritative.xlsx`. Only the server account and designated backup administrators should have NTFS modify permission to this folder. Client PCs must not receive a Windows share permission to the workbook or `server_data` folder.

Copy `server_config.example.json` to `server_config.json` and set a long random `token_secret`. Keep the relative `workbook` and `data_root` values unless your controlled layout differs. Do not place passwords in this file.

## 3. Give the server PC a stable LAN address

Use one of these approaches:

- Preferred: create a DHCP reservation on the router or DHCP server using the Windows PC network adapter's MAC address. This keeps central network administration in control.
- Alternative: configure a static private IPv4 address, subnet mask, gateway, and DNS values supplied by the network administrator.

Do not use a public address. The server config does not hard-code an IP: `host: "0.0.0.0"` listens on the PC's active interfaces, while the Windows Firewall rule below limits exposure to Private/LAN networks. If policy requires binding only one interface, replace `0.0.0.0` with the assigned private IPv4 address.

## 4. Configure Windows Firewall

Run PowerShell **as Administrator** on the server PC and replace `8765` only if you changed the server port:

```powershell
New-NetFirewallRule -DisplayName "Excel Management System LAN Server" -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8765 -Profile Private
```

Verify the rule:

```powershell
Get-NetFirewallRule -DisplayName "Excel Management System LAN Server" | Get-NetFirewallPortFilter
```

Do not create a Public-profile rule. If the network is currently marked Public, ask the network administrator to classify the trusted LAN as Private instead of widening the firewall rule.

## 5. Provision the first administrator

Before the first server startup, run this command in the deployment/project folder. It prompts locally for a new administrator username and password; no default account is supplied by the software:

```powershell
.\ExcelManagementServerSetup.exe
```

For source development, use `py -3.13 -m server.setup_admin` instead. Keep the created `server_data\users.json` server-only.

## 6. Start and health-check the server

Double-click `server_start.bat` in the deployment folder, or run `ExcelManagementServer.exe` directly. The server refuses to start without an explicitly provisioned administrator account.

On the server PC, verify:

```powershell
Invoke-RestMethod http://localhost:8765/health
```

From a client PC, replace `SERVER_NAME_OR_PRIVATE_IP` and verify:

```powershell
Invoke-RestMethod http://SERVER_NAME_OR_PRIVATE_IP:8765/health
```

Expected response contains `status` set to `ok` and a numeric `data_version`. A timeout indicates a stopped server, wrong address/port, or firewall/network issue.

## 7. Configure each client PC

In each client application's local `config.json`, configure the same stable DNS name or private LAN IP and port:

```json
{
  "data_mode": "server",
  "server_url": "http://SERVER_NAME_OR_PRIVATE_IP:8765",
  "server_timeout_seconds": 4,
  "server_retries": 1,
  "server_poll_interval_seconds": 5
}
```

Do not use a mapped drive or shared workbook path. Each client logs in to the API and downloads photos through authenticated endpoints.

## 8. Backups and restore

Before every committed workbook overwrite, the server makes a timestamped `.xlsx` backup in a `backups` folder beside `authoritative.xlsx`. Server data also contains the user account file, centrally stored photos, audit log, and generated exports.

To restore:

1. Stop the server with `Ctrl+C` or end the scheduled task.
2. Copy the current `authoritative.xlsx` and `server_data` to a safe incident folder.
3. Copy the chosen backup workbook over `data\authoritative.xlsx`.
4. Restore the matching `server_data\data\photos` folder if the backup period includes photo changes; PhotoPath values in Excel refer to those centrally stored files.
5. Start the server and run the health check.

Test this process periodically on a copy. Do not restore a workbook while the server is running.

## 9. Logs and audit records

- Structured server log: `server_data\logs\server.jsonl`
- Audit trail: `server_data\audit\events.jsonl` (automatically rotates to timestamped `events_*.jsonl` files at 5 MB)
- Photos: `server_data\data\photos`
- Exports: `server_data\exports`

The JSON-lines files can be opened with a text editor or processed by offline administrative tools. Audit entries include business changes only: timestamps, user and client-computer identity where supplied, action, affected ID, field changes, safe old/new values, and result. They never include plaintext passwords, bearer tokens, or image contents. Administrators can also filter and export the read-only central history from the desktop client's **Audit History** toolbar action. Protect these files as confidential personnel data.

## 10. Automatic start with Task Scheduler

1. Open **Task Scheduler** → **Create Task**.
2. On **General**, select a dedicated server account, choose **Run whether user is logged on or not**, and select **Run with highest privileges** only if local policy requires it.
3. On **Triggers**, add **At startup** and optionally delay 30 seconds for network availability.
4. On **Actions**, choose **Start a program**:
   - Program/script: `C:\ExcelManagementServer\ExcelManagementServer.exe`
   - Start in: `C:\ExcelManagementServer`
5. On **Conditions**, clear “Start the task only if the computer is on AC power” when appropriate for the hardware.
6. On **Settings**, enable “Restart the task if it fails” with a sensible delay.
7. Run the task once manually, then use the localhost health check and inspect `server.jsonl`.

For routine troubleshooting, stop the task and run `server_start.bat` in a visible console instead.
