@echo off
setlocal
set "PROJECT_ROOT=%~dp0"
set "DEPLOYED_EXE=%PROJECT_ROOT%ExcelManagementServer.exe"
set "BUILT_EXE=%PROJECT_ROOT%server_dist\ExcelManagementServer.exe"
set "PYTHON_EXE=%PROJECT_ROOT%.venv\Scripts\python.exe"

echo.
echo === Excel Management System LAN Server ===
echo.
echo This console remains open so server errors and shutdown messages are visible.
echo Press Ctrl+C to stop the server.
echo.

if exist "%DEPLOYED_EXE%" (
  "%DEPLOYED_EXE%"
  goto :finish
)

if exist "%BUILT_EXE%" (
  "%BUILT_EXE%"
  goto :finish
)

if exist "%PYTHON_EXE%" (
  "%PYTHON_EXE%" -m server.main
  goto :finish
)

echo ERROR: Server EXE and project virtual environment were not found.
echo Build the server with server_build.bat, or create .venv and install requirements.txt.

:finish
echo.
pause
endlocal
