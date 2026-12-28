@echo off
setlocal
cd /d "%~dp0"

echo ============================================
echo   Folder Search - starting
echo ============================================

if exist venv\Scripts\python.exe goto install
echo First run: creating Python environment...
python -m venv venv
if errorlevel 1 goto nopython

:install
echo Checking required packages...
venv\Scripts\python.exe -m pip install -q --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto pipfailed

if exist .env goto run
copy .env.example .env >nul
echo.
echo Notepad will open. Set SEARCH_FOLDER and ANTHROPIC_API_KEY,
echo save the file, then come back to this window.
start "" notepad .env
pause

:run
echo.
echo When "Running on" appears, open http://localhost:5000
echo Keep this window open. Press Ctrl+C to stop.
echo.
venv\Scripts\python.exe app.py
pause
exit /b

:nopython
echo.
echo [ERROR] Could not create the Python environment.
echo Install Python from https://www.python.org/downloads/
echo and check "Add python.exe to PATH" during setup.
pause
exit /b 1

:pipfailed
echo.
echo [ERROR] Could not install the required packages.
echo Check your internet connection and run this file again.
pause
exit /b 1
