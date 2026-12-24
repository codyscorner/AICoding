@echo off
:: Builds Document Update Placeholder.exe with the shared .venv and deploys to P:\Apps\AICoded
:: Bump VERSION in main.py + CHANGELOG.md before every build.

set DEST=P:\Apps\AICoded\Document Update Placeholder
set PY=P:\AI\VideCoding\.venv\Scripts\python.exe

cd /d "%~dp0"
echo === Document Update Placeholder EXE Builder ===

set ICON=
if exist "app_icon.ico" set ICON=--icon="app_icon.ico" --add-data "app_icon.ico;."

"%PY%" -m PyInstaller --onefile --windowed --name "Document Update Placeholder" %ICON% ^
  --exclude-module torch --exclude-module tensorflow --exclude-module numpy --exclude-module pandas ^
  --exclude-module matplotlib --exclude-module scipy --exclude-module PIL --exclude-module cv2 ^
  --exclude-module pkg_resources --exclude-module setuptools ^
  --distpath "dist" --workpath "build" --specpath "." "main.py"
if errorlevel 1 (
    echo ERROR: Build failed.
    pause
    exit /b 1
)

if not exist "%DEST%" mkdir "%DEST%"
:: Never overwrite silently: keep the old EXE as a timestamped .bak
if exist "%DEST%\Document Update Placeholder.exe" (
    for /f %%t in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd_HHmmss"') do set TS=%%t
    copy /y "%DEST%\Document Update Placeholder.exe" "%DEST%\Document Update Placeholder_%TS%.exe.bak" >nul
)
copy /y "dist\Document Update Placeholder.exe" "%DEST%\Document Update Placeholder.exe"
echo === Done: %DEST%\Document Update Placeholder.exe ===
pause
