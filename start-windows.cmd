@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" goto setup
where py >nul 2>nul
if errorlevel 1 goto plainpython
py -3.12 -m venv .venv && goto setup
:plainpython
python -m venv .venv || goto failed
:setup
".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto failed
echo Open http://127.0.0.1:8000 after the server starts. Press Ctrl+C to stop.
".venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
if errorlevel 1 goto failed
exit /b 0
:failed
echo Check that Python 3.12 is installed and read the error above.
pause
exit /b 1
