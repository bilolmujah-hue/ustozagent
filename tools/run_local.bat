@echo off
REM Lokal sinov: server + 5 ta soxta agent. Panel: http://127.0.0.1:8000/panel/
REM DEV_TEACHER_BYPASS faqat localhost uchun ishlaydi.
setlocal
cd /d "%~dp0.."
set PY=.venv\Scripts\python.exe
if not exist %PY% set PY=python

set ENROLL_CODE=local-kod
set DEV_TEACHER_BYPASS=1
set DATABASE_PATH=data\local.db
set PUBLIC_URL=http://127.0.0.1:8000
set LESSON_MAX_MINUTES=90
if "%BOT_TOKEN%"=="" set BOT_TOKEN=
if "%TEACHER_IDS%"=="" set TEACHER_IDS=1

start "Sinf nazorat server" %PY% -m uvicorn server.main:app --host 127.0.0.1 --port 8000
timeout /t 3 /nobreak >nul
start "" http://127.0.0.1:8000/panel/
%PY% tools\simulate_agents.py --server http://127.0.0.1:8000 --code local-kod --count 5 --static 4
