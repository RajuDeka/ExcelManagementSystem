@echo off
setlocal
set "PROJECT_ROOT=%~dp0"
set "PYTHON_EXE=%PROJECT_ROOT%.venv\Scripts\python.exe"

echo.
echo === Excel Management System Build ===
echo.

if not exist "%PYTHON_EXE%" (
  echo ERROR: Project virtual environment was not found.
  echo Create it with Python 3.13, then install dependencies:
  echo   py -3.13 -m venv .venv
  echo   .venv\Scripts\python.exe -m pip install -r requirements.txt
  echo.
  pause
  exit /b 1
)

"%PYTHON_EXE%" -c "import sys; sys.exit(0 if sys.version_info[:2] == (3, 13) else 1)"
if errorlevel 1 (
  echo ERROR: This project requires a working Python 3.13 virtual environment.
  echo Your current .venv is invalid or uses a different Python version.
  echo Recreate it with:
  echo   rmdir /s /q .venv
  echo   py -3.13 -m venv .venv
  echo   .venv\Scripts\python.exe -m pip install -r requirements.txt
  echo.
  pause
  exit /b 1
)

"%PYTHON_EXE%" -m PyInstaller --noconfirm --clean --onefile --windowed --name "ExcelManagementSystem" --collect-all bcrypt --collect-all openpyxl --collect-all pandas --collect-all PIL --add-data "styles;styles" --add-data "sample.xlsx;." main.py
if errorlevel 1 (
  echo.
  echo ERROR: PyInstaller could not create the EXE. Review the messages above.
  echo.
  pause
  exit /b 1
)

echo.
echo Build complete.
echo EXE: dist\ExcelManagementSystem.exe
echo.
pause
endlocal
