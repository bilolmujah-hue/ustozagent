@echo off
REM 5-bosqich sinovi: shu kompyuterda server + panel, notebook esa LAN orqali ulanadi.
REM Panel faqat SHU kompyuterda (localhost) Telegramsiz ochiladi (DEV_TEACHER_BYPASS).
setlocal
cd /d "%~dp0.."
set PY=.venv\Scripts\python.exe
if not exist %PY% set PY=python

set ENROLL_CODE=test-kod
set DEV_TEACHER_BYPASS=1
set DATABASE_PATH=data\test.db
set PUBLIC_URL=http://127.0.0.1:8000
set TEACHER_IDS=1

echo.
echo ==== Notebookda server manzili sifatida quyidagilardan birini kiriting: ====
%PY% -c "import socket; [print('   http://%%s:8000' %% ip) for ip in socket.gethostbyname_ex(socket.gethostname())[2] if not ip.startswith('127.')]"
echo ==== Ro'yxatdan o'tish kodi: test-kod ====
echo (Windows Firewall so'rasa — "Private networks" ga ruxsat bering)
echo.
start "" http://127.0.0.1:8000/panel/
%PY% -m uvicorn server.main:app --host 0.0.0.0 --port 8000
