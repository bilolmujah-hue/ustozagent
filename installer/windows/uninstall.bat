@echo off
REM Sinf nazorat agentini o'chirish. Administrator huquqini o'zi so'raydi.
REM Ixtiyoriy: uninstall.bat -KeepConfig  (ro'yxatdan o'tish ma'lumotlari saqlanadi)
setlocal
net session >nul 2>&1
if errorlevel 1 (
  echo Administrator huquqi so'ralmoqda...
  powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -ArgumentList '%*' -Verb RunAs"
  exit /b
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0uninstall.ps1" %*
echo.
pause
