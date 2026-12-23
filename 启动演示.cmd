@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  py -3.13 -m venv .venv || goto fail
  .venv\Scripts\python.exe -m pip install -r code\requirements.txt || goto fail
)
echo Local demo: http://127.0.0.1:8032/
echo Keep this window open while presenting.
.venv\Scripts\python.exe code\server.py --open
if not errorlevel 1 exit /b 0
:fail
pause
