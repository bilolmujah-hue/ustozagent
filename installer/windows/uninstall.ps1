# Sinf nazorat agentini o'chirish (administrator huquqi bilan). uninstall.bat shu skriptni chaqiradi.
#   uninstall.ps1 [-KeepConfig]   (-KeepConfig: ro'yxatdan o'tish ma'lumotlari saqlanadi)
param([switch]$KeepConfig)
$ErrorActionPreference = "Stop"

$TaskName = "SinfNazorat"
$TaskPath = "\SinfNazorat\"
$InstallDir = Join-Path $env:ProgramFiles "SinfNazorat"
$DataDir = Join-Path $env:ProgramData "SinfNazorat"

$me = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Host "XATO: administrator huquqi kerak (uninstall.bat ni ishga tushiring)." -ForegroundColor Red
    exit 1
}
Write-Host "Sinf nazorat o'chirilmoqda..."

# 1) stop.flag - watchdog hech narsani qayta ishga tushirmaydi
if (Test-Path $InstallDir) { Set-Content -Path (Join-Path $InstallDir "stop.flag") -Value "uninstall" -Encoding ASCII }

# 2) Autostart vazifasi
$task = Get-ScheduledTask -TaskName $TaskName -TaskPath $TaskPath -ErrorAction SilentlyContinue
if ($task) {
    Stop-ScheduledTask -TaskName $TaskName -TaskPath $TaskPath -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $TaskName -TaskPath $TaskPath -Confirm:$false
    Write-Host "  - Task Scheduler vazifasi o'chirildi"
}

# 3) Jarayonlar (barcha foydalanuvchilarniki)
for ($i = 0; $i -lt 3; $i++) {
    Get-Process -Name "SinfNazorat" -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
    Start-Sleep -Seconds 1
}
Write-Host "  - jarayonlar to'xtatildi"

# 4) Fayllar
if (Test-Path $InstallDir) {
    Remove-Item -Path $InstallDir -Recurse -Force
    Write-Host "  - $InstallDir o'chirildi"
}
if (-not $KeepConfig -and (Test-Path $DataDir)) {
    Remove-Item -Path $DataDir -Recurse -Force
    Write-Host "  - $DataDir o'chirildi (qurilmani ustoz panelidan ham o'chiring)"
}
Write-Host "Tayyor." -ForegroundColor Green
exit 0
