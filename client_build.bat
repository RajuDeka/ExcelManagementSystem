@echo off
setlocal
set "PROJECT_ROOT=%~dp0"
set "PYTHON_EXE=%PROJECT_ROOT%.venv\Scripts\python.exe"

echo.
echo === Excel Management System Desktop Client Build ===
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

"%PYTHON_EXE%" -m PyInstaller --noconfirm --clean --onefile --windowed --name "ExcelManagementClient" --distpath "client_dist" --workpath "client_build" --specpath "client_build" --collect-all bcrypt --collect-all openpyxl --collect-all pandas --collect-all PIL --add-data "%PROJECT_ROOT%styles;styles" --add-data "%PROJECT_ROOT%assets;assets" --exclude-module server "%PROJECT_ROOT%main.py"
if errorlevel 1 (
  echo.
  echo ERROR: PyInstaller could not create the client EXE. Review the messages above.
  pause
  exit /b 1
)

copy /Y "client_config.example.json" "client_dist\client_config.example.json" >nul
echo.
echo Build complete.
echo EXE: client_dist\ExcelManagementClient.exe
echo The build intentionally excludes the server workbook, server_data, backups, and central photos.
echo Next: copy client_config.example.json to client_dist\config.json and set server_url.
echo.
pause
endlocal
