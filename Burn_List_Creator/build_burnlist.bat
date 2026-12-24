@echo off
:: build_burnlist.bat [nopause] - tests, builds the one-folder BurnListCreator app with the shared .venv, deploys it.
:: Bump VERSION in main.py + README + CHANGELOG BEFORE running this.
:: "nopause" = don't wait for a key at the end (for scripted runs).

set DEST=P:\Apps\AICoded\Burn List Creator
set PY=%~dp0..\.venv\Scripts\python.exe
:: a git worktree has no .venv next to it - fall back to the main checkout's
if not exist "%PY%" set PY=P:\AI\VideCoding\.venv\Scripts\python.exe
set RC=0

cd /d "%~dp0"
echo === Burn List Creator EXE Builder ===

"%PY%" -m pytest -q
if errorlevel 1 (
  echo Tests failed - not building.
  set RC=1
  goto :end
)

echo Building one-folder app...
"%PY%" -m PyInstaller --noconfirm --onedir --windowed --name BurnListCreator ^
  --icon "app_icon.ico" --add-data "app_icon.ico;." ^
  --exclude-module torch --exclude-module torchvision --exclude-module torchaudio ^
  --exclude-module tensorflow --exclude-module keras --exclude-module numpy ^
  --exclude-module pandas --exclude-module scipy --exclude-module matplotlib ^
  --exclude-module PIL --exclude-module cv2 --exclude-module sklearn ^
  --exclude-module pkg_resources --exclude-module setuptools ^
  --distpath dist --workpath build --specpath . main.py
if errorlevel 1 (
  echo ERROR: build failed.
  set RC=1
  goto :end
)

echo Deploying to "%DEST%"...
if not exist "%DEST%" mkdir "%DEST%"
:: keep the replaced EXE and _internal as timestamped backups (never overwrite a backup).
:: NOTE: STAMP is set on its own line, outside any ( ) block - inside a block %STAMP% expands too early (empty).
for /f %%t in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd_HHmmss"') do set STAMP=%%t
if exist "%DEST%\BurnListCreator.exe" if not exist "%DEST%\BurnListCreator_%STAMP%.exe.bak" copy "%DEST%\BurnListCreator.exe" "%DEST%\BurnListCreator_%STAMP%.exe.bak" >nul
if exist "%DEST%\_internal" if not exist "%DEST%\_internal_%STAMP%.bak" move "%DEST%\_internal" "%DEST%\_internal_%STAMP%.bak" >nul
copy /y "dist\BurnListCreator\BurnListCreator.exe" "%DEST%\BurnListCreator.exe"
if errorlevel 1 set RC=1
robocopy "dist\BurnListCreator\_internal" "%DEST%\_internal" /E /NFL /NDL /NJH /NJS /NP >nul
if errorlevel 8 set RC=1
echo === Done: %DEST%\BurnListCreator.exe (+ _internal) ===

:end
if /i not "%~1"=="nopause" pause
exit /b %RC%
