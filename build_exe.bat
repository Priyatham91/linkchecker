@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"

echo.
echo ================================================
echo   WebSlinger - Help Center Link Checker - Build Script
echo ================================================
echo.

:: Check Python
where python >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python not found in PATH.
    echo         Please install Python 3.11+ and try again.
    echo         Download: https://www.python.org/downloads/
    pause & exit /b 1
)

for /f "tokens=2" %%v in ('python --version 2^>^&1') do set PYVER=%%v
echo [OK] Python %PYVER% found.
echo.

:: Install / upgrade PyInstaller
echo [1/3] Installing PyInstaller...
pip install pyinstaller --quiet --upgrade
if errorlevel 1 ( echo [ERROR] pip install failed. & pause & exit /b 1 )
echo [OK] PyInstaller ready.
echo.

:: Install Flask if not already present (needed at build time for import tracing)
pip install flask --quiet
echo [OK] Flask ready.
echo.

:: Install markdown (renders README.md as the in-app user guide)
pip install markdown --quiet
echo [OK] Markdown ready.
echo.

:: Clean previous build
if exist build rmdir /s /q build
if exist dist  rmdir /s /q dist

:: Build
echo [2/3] Building executable (this takes 1-2 minutes)...
echo.

pyinstaller ^
  --onefile ^
  --name "WebSlinger" ^
  --icon "icon.ico" ^
  --add-data "templates;templates" ^
  --add-data "config.yaml;." ^
  --add-data "README.md;." ^
  --add-data "docs\screenshots;docs\screenshots" ^
  --hidden-import=bs4 ^
  --hidden-import=lxml ^
  --hidden-import=lxml.etree ^
  --hidden-import=lxml._elementpath ^
  --hidden-import=flask ^
  --hidden-import=werkzeug ^
  --hidden-import=jinja2 ^
  --hidden-import=openpyxl ^
  --hidden-import=pandas ^
  --hidden-import=yaml ^
  --hidden-import=tqdm ^
  --hidden-import=requests ^
  --hidden-import=urllib3 ^
  --hidden-import=markdown ^
  --collect-data=openpyxl ^
  --clean ^
  --noconfirm ^
  app.py

if errorlevel 1 (
    echo.
    echo [ERROR] Build FAILED. See output above for details.
    pause & exit /b 1
)

echo.
echo [3/3] Verifying output...
if not exist "dist\WebSlinger.exe" (
    echo [ERROR] Expected dist\WebSlinger.exe not found.
    pause & exit /b 1
)

:: Get file size
for %%f in ("dist\WebSlinger.exe") do set SIZE=%%~zf
set /a SIZEMB=!SIZE! / 1048576

echo.
echo ================================================
echo   BUILD SUCCESSFUL!
echo ================================================
echo.
echo   Output : dist\WebSlinger.exe  (~%SIZEMB% MB)
echo.
echo   To distribute:
echo     1. Copy  dist\WebSlinger.exe  to any Windows machine.
echo     2. Double-click it.
echo     3. A browser tab opens at http://127.0.0.1:5000
echo     4. Upload the article spreadsheet and download the report.
echo.
echo   Note: On first launch, config.yaml is created next to the
echo   exe so teams can customise domains and settings.
echo.
pause
