@echo off
REM Agent .exe ni lokal yig'ish (CI dagi bilan bir xil). Natija: build\dist\SinfNazorat.exe
REM Server manzilini ichiga yozish: build_exe.bat https://example.up.railway.app [versiya]
setlocal
cd /d "%~dp0.."
set PY=.venv\Scripts\python.exe
if not exist %PY% set PY=python
set VER=%~2
if "%VER%"=="" set VER=local
if not "%~1"=="" (
  > agent\build_info.py echo SERVER_URL = "%~1"
  >> agent\build_info.py echo VERSION = "%VER%"
)
%PY% -m PyInstaller --noconfirm --clean --onefile --noconsole --name SinfNazorat --paths . ^
  --hidden-import agent.windows.keyhook --hidden-import agent.windows.apps --hidden-import agent.tray --hidden-import pystray._win32 --distpath build\dist --workpath build\work --specpath build agent_entry.py
if not "%~1"=="" git checkout -- agent\build_info.py
echo.
echo Tayyor: build\dist\SinfNazorat.exe
