<#
  To Smile – Installation auf einem Windows-Mini-PC (Windows 10/11 Pro)
  Ausführen als Administrator im entpackten Projektordner:
      powershell -ExecutionPolicy Bypass -File windows\installieren.ps1 -BackupZiel "E:\ToSmile-Backup"
  Kann für Updates erneut ausgeführt werden (Daten bleiben erhalten).
#>
param(
    [string]$BackupZiel = "",          # z. B. externe USB-Festplatte E:\ToSmile-Backup
    [int]$Port = 8000
)
$ErrorActionPreference = "Stop"
$Basis = "C:\ToSmile"
$Quelle = Split-Path -Parent $PSScriptRoot

if (-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
        [Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw "Bitte PowerShell 'Als Administrator ausführen'."
}

Write-Host "1/6 Python prüfen ..."
$py = Get-Command py -ErrorAction SilentlyContinue
if (-not $py) {
    Write-Host "   Python wird installiert (winget) ..."
    winget install --id Python.Python.3.12 --scope machine --silent --accept-package-agreements --accept-source-agreements
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine")
}

Write-Host "2/6 Ordner anlegen und Programm kopieren ..."
foreach ($o in "programm", "daten", "logs", "3Shape-Eingang", "backup") {
    New-Item -ItemType Directory -Force -Path (Join-Path $Basis $o) | Out-Null
}
robocopy $Quelle (Join-Path $Basis "programm") /MIR /XD .git data backup venv __pycache__ .pytest_cache /XF .env | Out-Null
if ($LASTEXITCODE -ge 8) { throw "Kopieren fehlgeschlagen (robocopy $LASTEXITCODE)" }

# Daten nur für Administratoren/SYSTEM; Eingangsordner darf der angemeldete Benutzer befüllen
icacls (Join-Path $Basis "daten") /inheritance:r /grant:r "*S-1-5-18:(OI)(CI)F" "*S-1-5-32-544:(OI)(CI)F" | Out-Null
icacls (Join-Path $Basis "3Shape-Eingang") /grant "*S-1-5-32-545:(OI)(CI)M" | Out-Null

Write-Host "3/6 Python-Umgebung einrichten ..."
$venv = Join-Path $Basis "venv"
if (-not (Test-Path "$venv\Scripts\python.exe")) { & py -3.12 -m venv $venv }
& "$venv\Scripts\python.exe" -m pip install --upgrade pip --quiet
& "$venv\Scripts\python.exe" -m pip install -r (Join-Path $Basis "programm\requirements.txt") --quiet

Write-Host "4/6 Zugangsdaten (.env) ..."
$envDatei = Join-Path $Basis ".env"
if (-not (Test-Path $envDatei)) {
    $zeichen = [char[]]"ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"
    $pw = -join (1..20 | ForEach-Object { $zeichen | Get-Random })
    (Get-Content (Join-Path $Basis "programm\.env.beispiel") -Encoding UTF8) `
        -replace '^ABRECHNUNG_PASSWORT=.*$', "ABRECHNUNG_PASSWORT=$pw" |
        Set-Content $envDatei -Encoding UTF8
    icacls $envDatei /inheritance:r /grant:r "*S-1-5-18:F" "*S-1-5-32-544:F" | Out-Null
    Write-Host ""
    Write-Host "   >>> Benutzer: labor   Passwort: $pw   (bitte notieren, steht auch in $envDatei)" -ForegroundColor Yellow
    Write-Host ""
}
if ($BackupZiel) { Set-Content (Join-Path $Basis "backup-ziel.txt") $BackupZiel -Encoding UTF8 }

Write-Host "5/6 Autostart und Datensicherung (Aufgabenplanung) ..."
$ps = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
$system = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
$einst = New-ScheduledTaskSettingsSet -StartWhenAvailable -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Copy-Item (Join-Path $PSScriptRoot "start.ps1"), (Join-Path $PSScriptRoot "sichern.ps1") $Basis -Force

Register-ScheduledTask -TaskName "To Smile Abrechnung" -Force -Principal $system -Settings $einst `
    -Trigger (New-ScheduledTaskTrigger -AtStartup) `
    -Action (New-ScheduledTaskAction -Execute $ps -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$Basis\start.ps1`"") | Out-Null
Register-ScheduledTask -TaskName "To Smile Datensicherung" -Force -Principal $system `
    -Settings (New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun) `
    -Trigger (New-ScheduledTaskTrigger -Daily -At "02:30") `
    -Action (New-ScheduledTaskAction -Execute $ps -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$Basis\sichern.ps1`"") | Out-Null

Write-Host "6/6 Firewall: Port $Port nur im privaten Netzwerk (Labor-WLAN) ..."
Get-NetFirewallRule -DisplayName "To Smile Abrechnung" -ErrorAction SilentlyContinue | Remove-NetFirewallRule
New-NetFirewallRule -DisplayName "To Smile Abrechnung" -Direction Inbound -Protocol TCP -LocalPort $Port `
    -Profile Private -Action Allow | Out-Null

Stop-ScheduledTask -TaskName "To Smile Abrechnung" -ErrorAction SilentlyContinue
Start-ScheduledTask -TaskName "To Smile Abrechnung"
Start-Sleep -Seconds 8
$ip = (Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.PrefixOrigin -eq "Dhcp" -or $_.PrefixOrigin -eq "Manual" } |
       Where-Object { $_.IPAddress -notlike "169.*" } | Select-Object -First 1).IPAddress
try {
    Invoke-WebRequest "http://localhost:$Port/api/status" -UseBasicParsing -TimeoutSec 10 | Out-Null
    Write-Host "Fertig. Abrechnung:  http://localhost:$Port/abrechnung" -ForegroundColor Green
    Write-Host "Handy (im Labor-WLAN): http://${ip}:$Port/ausliefern" -ForegroundColor Green
    Write-Host "3Shape-Downloads hierhin speichern: $Basis\3Shape-Eingang" -ForegroundColor Green
} catch {
    Write-Host "Programm antwortet noch nicht – Protokoll: $Basis\logs\programm.log" -ForegroundColor Red
}
