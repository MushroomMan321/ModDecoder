@echo off
rem Starts the ModDecoder app. The first time, it sets up its own Python environment in app\.venv.
rem Anything after the file name is passed to assist.py (for example --settings other.json).
setlocal
title ModDecoder app
cd /d "%~dp0app" || goto :fail

set "VENV=%CD%\.venv"
set "VPY=%VENV%\Scripts\python.exe"
set "STAMP=%VENV%\requirements.sha256"

rem ---- 1. Python environment -------------------------------------------------------------------
if not exist "%VPY%" goto :make_venv
"%VPY%" -c "import sys" >nul 2>&1 || goto :make_venv
goto :check_reqs

:make_venv
call :find_python || goto :no_python
echo Setting up ModDecoder for the first time (Python %PYVER%).
if exist "%VENV%" rmdir /s /q "%VENV%"
%PY% -m venv "%VENV%" || goto :fail

:check_reqs
set "NEW="
set "OLD="
"%VPY%" -c "import hashlib;print(hashlib.sha256(open('requirements.txt','rb').read()).hexdigest())" >"%VENV%\requirements.new" 2>nul
if exist "%VENV%\requirements.new" set /p NEW=<"%VENV%\requirements.new"
if exist "%STAMP%" set /p OLD=<"%STAMP%"
if defined NEW if "%NEW%"=="%OLD%" goto :settings
echo Installing the app's Python packages. This takes a few minutes the first time...
"%VPY%" -m pip install --disable-pip-version-check -q --upgrade pip || goto :pip_failed
"%VPY%" -m pip install --disable-pip-version-check -q -r requirements.txt || goto :pip_failed
>"%STAMP%" echo %NEW%
echo Packages installed.

rem ---- 2. settings.json ------------------------------------------------------------------------
:settings
if exist settings.json goto :signin
copy /y settings.example.json settings.json >nul || goto :fail
echo.
echo Created app\settings.json from settings.example.json.
echo Open it in a text editor and set "pack" to your modpack's name and version, for example:
echo     "pack": "FTB Evolution 2 1.10.1 (Minecraft 26.1.2, NeoForge)",
echo The other settings are explained in README.md, under "Set up the app".
echo.
pause

rem ---- 3. Claude sign-in (not needed for a local model) ---------------------------------------
:signin
set "BACKEND=auto"
"%VPY%" -c "import json;print(json.load(open('settings.json',encoding='utf-8-sig')).get('backend','auto'))" >"%VENV%\backend.txt" 2>nul && set /p BACKEND=<"%VENV%\backend.txt"
if /i "%BACKEND%"=="local" goto :run
if defined ANTHROPIC_API_KEY goto :run
if exist api_key.txt goto :run
where claude >nul 2>&1 && goto :run
echo.
echo ModDecoder needs a way to reach Claude, and none was found. Pick one (details in README.md, "Sign in to Claude"):
echo   1. Claude Pro or Max (recommended): install Claude Code in PowerShell with
echo          irm https://claude.ai/install.ps1 ^| iex
echo      then run "claude" once and sign in in your browser.
echo   2. An API key from https://console.anthropic.com/ : set the ANTHROPIC_API_KEY environment variable,
echo      or paste the key into app\api_key.txt
echo Or use a model on your own PC instead: see "Using a local model instead of Claude" in README.md.
echo The app will start anyway, but it can't answer until one of these is set up.
echo.
pause

rem ---- 4. Run -----------------------------------------------------------------------------------
:run
echo Starting ModDecoder. Leave this window open while you play.
"%VPY%" assist.py %*
if errorlevel 1 goto :fail
exit /b 0

rem ---- helpers ----------------------------------------------------------------------------------
:find_python
rem Sets PY and PYVER to a Python 3.11 or newer: the py launcher first, then python on PATH.
set "PY="
py -3 -c "import sys;sys.exit(0 if sys.version_info>=(3,11) else 1)" >nul 2>&1 && set "PY=py -3"
if not defined PY python -c "import sys;sys.exit(0 if sys.version_info>=(3,11) else 1)" >nul 2>&1 && set "PY=python"
if not defined PY exit /b 1
for /f "usebackq delims=" %%v in (`%PY% -c "import platform;print(platform.python_version())"`) do set "PYVER=%%v"
exit /b 0

:no_python
echo.
echo ModDecoder needs Python 3.11 or newer, and it wasn't found.
echo Download it from https://www.python.org/downloads/ and, in the installer, tick
echo "Add python.exe to PATH". Then run this file again.
echo.
pause
exit /b 1

:pip_failed
echo.
echo Installing the Python packages failed (see the messages above). Check your internet connection and
echo run this file again. If it keeps failing, see Troubleshooting in README.md.
echo.
pause
exit /b 1

:fail
echo.
echo ModDecoder stopped with an error (see above). The app's log is app\work\assist.log.
echo.
pause
exit /b 1
