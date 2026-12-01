@echo off
REM Sinf nazorat agentini o'rnatish. Administrator huquqini o'zi so'raydi.
REM SinfNazorat.exe shu fayl bilan bir papkada bo'lishi kerak.
REM Ixtiyoriy: install.bat -Server https://sizning-server.up.railway.app
setlocal
net session >nul 2>&1
if errorlevel 1 (
  echo Administrator huquqi so'ralmoqda...
  powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -ArgumentList '%*' -Verb RunAs"
  exit /b
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
echo.
pause
