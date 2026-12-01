# Sinf nazorat agentini o'rnatish (administrator huquqi bilan). install.bat shu skriptni chaqiradi.
#   install.ps1 [-Server https://...] [-Exe path\SinfNazorat.exe] [-DryRun]
# Natija:
#   C:\Program Files\SinfNazorat\SinfNazorat.exe   (o'quvchi o'zgartira olmaydi)
#   C:\ProgramData\SinfNazorat\config.json         (agent yozadi: device_id, token)
#   Task Scheduler: \SinfNazorat\SinfNazorat - har qanday foydalanuvchi tizimga kirganda, oddiy huquq bilan
param(
    [string]$Server = "",
    [string]$Exe = "",
    [switch]$DryRun
)
$ErrorActionPreference = "Stop"

$TaskName = "SinfNazorat"
$TaskPath = "\SinfNazorat\"
$InstallDir = Join-Path $env:ProgramFiles "SinfNazorat"
$DataDir = Join-Path $env:ProgramData "SinfNazorat"
$ExeName = "SinfNazorat.exe"
$Target = Join-Path $InstallDir $ExeName
$StopFlag = Join-Path $InstallDir "stop.flag"
$UsersSid = "S-1-5-32-545"   # BUILTIN\Users (Windows tiliga bog'liq emas)

function Say($text) { Write-Host "  - $text" }

function New-AgentTask {
    $usersName = (New-Object System.Security.Principal.SecurityIdentifier($UsersSid)).Translate(
        [System.Security.Principal.NTAccount]).Value
    $action = New-ScheduledTaskAction -Execute $Target -WorkingDirectory $InstallDir
    $trigger = New-ScheduledTaskTrigger -AtLogOn
    # ikkala jarayon ham o'ldirilsa - 5 daqiqada qayta ishga tushadi (ishlayotgan bo'lsa yangisi darhol chiqadi)
    $trigger.Repetition = (New-ScheduledTaskTrigger -Once -At (Get-Date) `
        -RepetitionInterval (New-TimeSpan -Minutes 5)).Repetition
    $principal = New-ScheduledTaskPrincipal -GroupId $usersName -RunLevel Limited
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -ExecutionTimeLimit (New-TimeSpan -Seconds 0) -MultipleInstances IgnoreNew `
        -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -StartWhenAvailable
    return New-ScheduledTask -Action $action -Trigger $trigger -Principal $principal -Settings $settings `
        -Description "Sinf nazorat agenti: faqat dars vaqtida ekranni ustozga ko'rsatadi va bloklaydi."
}

if ($DryRun) {
    $task = New-AgentTask
    Write-Host "DRY RUN - tizimga hech narsa yozilmaydi"
    Say "Exe:       $Target"
    Say "Config:    $DataDir\config.json"
    Say "Vazifa:    $TaskPath$TaskName, guruh: $($task.Principal.GroupId), RunLevel: $($task.Principal.RunLevel)"
    Say "Trigger:   AtLogOn, takror: $($task.Triggers[0].Repetition.Interval)"
    Say ("Sozlama:   ExecutionTimeLimit=$($task.Settings.ExecutionTimeLimit) " +
         "MultipleInstances=$($task.Settings.MultipleInstances) RestartCount=$($task.Settings.RestartCount)")
    exit 0
}

$me = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Host "XATO: administrator huquqi kerak (install.bat ni ishga tushiring)." -ForegroundColor Red
    exit 1
}

if (-not $Exe) { $Exe = Join-Path $PSScriptRoot $ExeName }
if (-not (Test-Path $Exe)) {
    Write-Host "XATO: $Exe topilmadi. install.bat SinfNazorat.exe bilan bir papkada bo'lishi kerak." -ForegroundColor Red
    exit 1
}

Write-Host "Sinf nazorat o'rnatilmoqda..."

# 1) Eski nusxani to'xtatish (watchdog qayta ishga tushirmasligi uchun avval stop.flag)
New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
Set-Content -Path $StopFlag -Value "install" -Encoding ASCII
$old = Get-ScheduledTask -TaskName $TaskName -TaskPath $TaskPath -ErrorAction SilentlyContinue
if ($old) { Stop-ScheduledTask -TaskName $TaskName -TaskPath $TaskPath -ErrorAction SilentlyContinue }
for ($i = 0; $i -lt 3; $i++) {
    Get-Process -Name "SinfNazorat" -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
    Start-Sleep -Seconds 1
}
Say "eski jarayonlar to'xtatildi"

# 2) Faylni nusxalash
Copy-Item -Path $Exe -Destination $Target -Force
Unblock-File -Path $Target -ErrorAction SilentlyContinue   # "internetdan yuklangan" belgisi (SmartScreen)
Say "nusxalandi: $Target"

# 3) Config papkasi: agent oddiy foydalanuvchi sifatida config.json yoza olishi kerak
New-Item -ItemType Directory -Force -Path $DataDir | Out-Null
& icacls $DataDir /grant "*${UsersSid}:(OI)(CI)M" /T /Q | Out-Null
$cfgFile = Join-Path $DataDir "config.json"
if ($Server) {
    $cfg = @{}
    if (Test-Path $cfgFile) {
        try {
            (Get-Content $cfgFile -Raw | ConvertFrom-Json).PSObject.Properties | ForEach-Object { $cfg[$_.Name] = $_.Value }
        } catch {}
    }
    $cfg["server_url"] = $Server.TrimEnd("/")
    [System.IO.File]::WriteAllText($cfgFile, ($cfg | ConvertTo-Json), (New-Object System.Text.UTF8Encoding($false)))
    Say "server manzili yozildi: $($cfg['server_url'])"
}

# 4) Autostart: Task Scheduler
Register-ScheduledTask -TaskName $TaskName -TaskPath $TaskPath -InputObject (New-AgentTask) -Force | Out-Null
Say "Task Scheduler vazifasi yaratildi ($TaskPath$TaskName, har kirishda)"

# 5) Ishga tushirish
Remove-Item -Path $StopFlag -Force -ErrorAction SilentlyContinue
try { Start-ScheduledTask -TaskName $TaskName -TaskPath $TaskPath } catch {}
Start-Sleep -Seconds 4
if (-not (Get-Process -Name "SinfNazorat" -ErrorAction SilentlyContinue)) {
    # vazifa hozirgi sessiyada ishga tushmagan bo'lsa - explorer orqali oddiy (admin bo'lmagan) huquq bilan
    Start-Process -FilePath "explorer.exe" -ArgumentList "`"$Target`""
    Start-Sleep -Seconds 3
}
if (Get-Process -Name "SinfNazorat" -ErrorAction SilentlyContinue) {
    Say "agent ishga tushdi"
} else {
    Say "agent keyingi kirishda avtomatik ishga tushadi"
}
Write-Host ""
Write-Host "Tayyor. Ro'yxatdan o'tish oynasi chiqsa: ism va ustoz bergan kodni kiriting." -ForegroundColor Green
exit 0
