# Nächtliche Datensicherung (Aufgabenplanung, täglich 02:30).
param([string]$Ziel = "")
$Basis = "C:\ToSmile"
if (-not $Ziel) { $Ziel = (Get-Content (Join-Path $Basis "backup-ziel.txt") -ErrorAction SilentlyContinue) }
if (-not $Ziel) { $Ziel = Join-Path $Basis "backup" }
$env:ABRECHNUNG_DB = Join-Path $Basis "daten\abrechnung.db"
$env:PYTHONUTF8 = "1"
Set-Location (Join-Path $Basis "programm")
& (Join-Path $Basis "venv\Scripts\python.exe") -m abrechnung.backup --ziel $Ziel *>> (Join-Path $Basis "logs\backup.log")
exit $LASTEXITCODE
