@echo off
setlocal
set "PROJECT_ROOT=%~dp0"
set "PYTHON_EXE=%PROJECT_ROOT%.venv\Scripts\python.exe"

echo.
echo === Excel Management System LAN Server Build ===
echo.

if not exist "%PYTHON_EXE%" (
  echo ERROR: Project virtual environment was not found.
  echo Create it with Python 3.13, then install dependencies:
  echo   py -3.13 -m venv .venv
  echo   .venv\Scripts\python.exe -m pip install -r requirements.txt
  pause
  exit /b 1
)

"%PYTHON_EXE%" -c "import sys; sys.exit(0 if sys.version_info[:2] == (3, 13) else 1)"
if errorlevel 1 (
  echo ERROR: This project requires Python 3.13 in .venv.
  pause
  exit /b 1
)

"%PYTHON_EXE%" -m PyInstaller --noconfirm --clean --onefile --console --name "ExcelManagementServer" --distpath "server_dist" --workpath "server_build" --specpath "server_build" --collect-all bcrypt --collect-all openpyxl --collect-all pandas --collect-all PIL --collect-all fastapi --collect-all starlette --collect-all uvicorn --collect-all multipart --collect-submodules server server\main.py
if errorlevel 1 (
  echo.
  echo ERROR: PyInstaller could not create the server EXE. Review the messages above.
  pause
  exit /b 1
)

"%PYTHON_EXE%" -m PyInstaller --noconfirm --clean --onefile --console --name "ExcelManagementServerSetup" --distpath "server_dist" --workpath "server_setup_build" --specpath "server_setup_build" --collect-all bcrypt --collect-submodules server server\setup_admin.py
if errorlevel 1 (
  echo.
  echo ERROR: PyInstaller could not create the administrator setup EXE. Review the messages above.
  pause
  exit /b 1
)

copy /Y "server_config.example.json" "server_dist\server_config.example.json" >nul
copy /Y "server_start.bat" "server_dist\server_start.bat" >nul
echo.
echo Build complete.
echo EXE: server_dist\ExcelManagementServer.exe
echo First-account setup: server_dist\ExcelManagementServerSetup.exe
echo Next: copy server_config.example.json to server_dist\server_config.json and edit it.
echo.
pause
endlocal
