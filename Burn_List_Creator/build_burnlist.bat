@echo off
:: build_burnlist.bat - builds BurnListCreator.exe with the shared .venv and deploys it.
:: Bump VERSION in main.py + README + CHANGELOG BEFORE running this.

set DEST=P:\Apps\AICoded\Burn List Creator
set PY=%~dp0..\.venv\Scripts\python.exe

cd /d "%~dp0"
echo === Burn List Creator EXE Builder ===

"%PY%" -m pytest -q
if errorlevel 1 ( echo Tests failed - not building. & pause & exit /b 1 )

echo Building EXE...
"%PY%" -m PyInstaller --noconfirm --onefile --windowed --name BurnListCreator ^
  --icon "app_icon.ico" --add-data "app_icon.ico;." ^
  --exclude-module torch --exclude-module torchvision --exclude-module torchaudio ^
  --exclude-module tensorflow --exclude-module keras --exclude-module numpy ^
  --exclude-module pandas --exclude-module scipy --exclude-module matplotlib ^
  --exclude-module PIL --exclude-module cv2 --exclude-module sklearn ^
  --exclude-module pkg_resources --exclude-module setuptools ^
  --distpath dist --workpath build --specpath . main.py
if errorlevel 1 ( echo ERROR: build failed. & pause & exit /b 1 )

echo Deploying to "%DEST%"...
if not exist "%DEST%" mkdir "%DEST%"
:: keep the replaced EXE as a timestamped .bak (never overwrite a .bak)
if exist "%DEST%\BurnListCreator.exe" (
  for /f %%t in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd_HHmmss"') do set STAMP=%%t
  copy /y "%DEST%\BurnListCreator.exe" "%DEST%\BurnListCreator_%STAMP%.exe.bak" >nul
)
copy /y "dist\BurnListCreator.exe" "%DEST%\BurnListCreator.exe"
echo === Done: %DEST%\BurnListCreator.exe ===
pause
