@echo off
setlocal
cd /d "%~dp0"
echo Building osu! Skin Studio ... (full log: build_log.txt)
echo.
python -m pip install -r requirements.txt pyinstaller > build_log.txt 2>&1
if errorlevel 1 goto fail
python logo.py >> build_log.txt 2>&1
set ICON=
if exist icon.ico set ICON=--icon icon.ico
python -m PyInstaller --noconfirm --clean --noconsole --onedir --name OsuSkinStudio --collect-all soundfile --collect-all _soundfile_data --add-data "assets/fonts;assets/fonts" --add-data "new_icon.png;." %ICON% main.py >> build_log.txt 2>&1
if errorlevel 1 goto fail
set "ISCC="
for %%I in ("%LOCALAPPDATA%\Programs\Inno Setup 7\ISCC.exe" "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" "%ProgramFiles%\Inno Setup 7\ISCC.exe" "%ProgramFiles(x86)%\Inno Setup 7\ISCC.exe" "%ProgramFiles%\Inno Setup 6\ISCC.exe" "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe") do if exist "%%~I" set "ISCC=%%~I"
if not defined ISCC for /f "delims=" %%I in ('where ISCC.exe 2^>nul') do if not defined ISCC set "ISCC=%%I"
if defined ISCC (
    "%ISCC%" /Qp OsuSkinStudio.iss >> build_log.txt 2>&1
    if errorlevel 1 goto fail
) else (
    echo Inno Setup was not found; the portable app is ready.
    echo Install Inno Setup 6 or 7, then rerun this script to build the installer.
)
echo.
echo Portable app: dist\OsuSkinStudio\OsuSkinStudio.exe
if defined ISCC echo Installer:    dist\OsuSkinStudio-Setup.exe
pause
exit /b 0
:fail
echo.
echo Something went wrong. Open build_log.txt in this folder to see why.
pause
exit /b 1
