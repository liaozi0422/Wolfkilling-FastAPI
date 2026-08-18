# start.ps1 - Wolfkilling-FastAPI launcher
# Pure PowerShell, no .bat compatibility issues
# Double-click via start.bat, or run: .\start.ps1

$ErrorActionPreference = 'Continue'
Set-Location $PSScriptRoot

# ---- 1. Read port ----
$port = 8000
if ($env:WOLFKILLING_PORT) {
    try { $port = [int]$env:WOLFKILLING_PORT } catch { $port = 8000 }
}

# ---- 2. Check venv ----
$py = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    Write-Host ""
    Write-Host "[ERROR] $py not found" -ForegroundColor Red
    Write-Host "        Run these first in project root:" -ForegroundColor Red
    Write-Host "            python -m venv .venv" -ForegroundColor Red
    Write-Host "            .venv\Scripts\python.exe -m pip install -r requirements.txt" -ForegroundColor Red
    Write-Host ""
    Read-Host "Press Enter to exit"
    exit 1
}

# ---- 3. Port check & cleanup ----
& (Join-Path $PSScriptRoot "port_check.ps1") -Port $port

# ---- 4. Launch service (sync, so URLs are printed to this console) ----
Write-Host ""
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  Wolfkilling-FastAPI" -ForegroundColor Cyan
Write-Host "  Port: $port" -ForegroundColor Cyan
Write-Host "  Press Ctrl+C to stop" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host ""

& $py main.py
exit $LASTEXITCODE
