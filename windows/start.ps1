# Startet die To-Smile-Abrechnung (wird von der Aufgabenplanung beim Hochfahren aufgerufen).
$ErrorActionPreference = "Stop"
$Basis = "C:\ToSmile"
$Programm = Join-Path $Basis "programm"
Set-Location $Programm

# .env einlesen (Passwort, Mail-Schlüssel) – Zeilen "NAME=Wert"
$EnvDatei = Join-Path $Basis ".env"
if (Test-Path $EnvDatei) {
    foreach ($z in Get-Content $EnvDatei -Encoding UTF8) {
        if ($z -match '^\s*([A-Z_][A-Z0-9_]*)\s*=\s*(.*)$') {
            [Environment]::SetEnvironmentVariable($Matches[1], $Matches[2].Trim(), "Process")
        }
    }
}
$env:ABRECHNUNG_DB = Join-Path $Basis "daten\abrechnung.db"
if (-not $env:ABRECHNUNG_EINGANG) { $env:ABRECHNUNG_EINGANG = Join-Path $Basis "3Shape-Eingang" }
$env:PYTHONUTF8 = "1"

$Log = Join-Path $Basis "logs\programm.log"
& (Join-Path $Basis "venv\Scripts\python.exe") -m uvicorn main:app --host 0.0.0.0 --port 8000 *>> $Log
