# start_tunneled.ps1 - Wolfkilling-FastAPI + SakuraFrp tunnel one-click launcher
#
# Starts:
#   1. frpc (tools\frpc.exe) with tunnel config from tunnel.local.ps1
#   2. The game with WOLFKILLING_PUBLIC_HOST / WOLFKILLING_PORT set so the
#      join QR code points at the public tunnel address
#
# Port alignment rule: the game listens on RemotePort (same as tunnel remote
# port), so public_base_url() == actual public URL. Do not "fix" this.
#
# Run: .\start_tunneled.ps1

$ErrorActionPreference = 'Continue'
Set-Location $PSScriptRoot

# ---- 1. Load tunnel config ----
$configPath = Join-Path $PSScriptRoot "tunnel.local.ps1"
if (-not (Test-Path $configPath)) {
    Write-Host ""
    Write-Host "[ERROR] $configPath not found" -ForegroundColor Red
    Write-Host "        Copy tunnel.local.ps1.example -> tunnel.local.ps1" -ForegroundColor Red
    Write-Host "        and fill in Token / TunnelId / PublicHost / RemotePort" -ForegroundColor Red
    Write-Host ""
    Read-Host "Press Enter to exit"
    exit 1
}

$c = & $configPath
$missing = @()
if (-not $c.Token)                      { $missing += "Token (访问密钥)" }
if (-not $c.TunnelId -or $c.TunnelId -le 0)   { $missing += "TunnelId (隧道 ID)" }
if (-not $c.PublicHost)                 { $missing += "PublicHost (节点域名)" }
if (-not $c.RemotePort -or $c.RemotePort -le 0 -or $c.RemotePort -gt 65535) { $missing += "RemotePort (远程端口)" }
if ($missing.Count -gt 0) {
    Write-Host ""
    Write-Host "[ERROR] tunnel.local.ps1 missing values:" -ForegroundColor Red
    foreach ($m in $missing) { Write-Host "        - $m" -ForegroundColor Red }
    Write-Host ""
    Read-Host "Press Enter to exit"
    exit 1
}

$host_ = [string]$c.PublicHost
$port  = [int]$c.RemotePort   # game listens on the SAME port as the tunnel remote port

# ---- 2. Check venv ----
$py = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    Write-Host ""
    Write-Host "[ERROR] $py not found" -ForegroundColor Red
    Write-Host "        Run: python -m venv .venv" -ForegroundColor Red
    Write-Host "             .venv\Scripts\python.exe -m pip install -r requirements.txt" -ForegroundColor Red
    Write-Host ""
    Read-Host "Press Enter to exit"
    exit 1
}

# ---- 3. Check frpc exists ----
$frpc = Join-Path $PSScriptRoot "tools\frpc.exe"
if (-not (Test-Path $frpc)) {
    Write-Host ""
    Write-Host "[ERROR] $frpc not found" -ForegroundColor Red
    Write-Host "        Download frpc_windows_amd64.exe from:" -ForegroundColor Red
    Write-Host "        https://nya.globalslb.net/natfrp/client/frpc/" -ForegroundColor Red
    Write-Host "        and save it as tools\frpc.exe" -ForegroundColor Red
    Write-Host ""
    Read-Host "Press Enter to exit"
    exit 1
}

# ---- 4. Kill leftover frpc started by this script (stale from a crashed run) ----
Get-Process -Name frpc -ErrorAction SilentlyContinue |
    Where-Object { $_.Path -eq $frpc } |
    ForEach-Object {
        Write-Host "[Tunnel] Killing stale frpc (PID=$($_.Id))"
        Stop-Process -Id $_.Id -Force
    }

# ---- 5. Port check & cleanup (game listens on $port) ----
& (Join-Path $PSScriptRoot "port_check.ps1") -Port $port

# ---- 6. Start frpc in background, log to temp\ ----
$frpcOut = Join-Path $PSScriptRoot "temp\frpc.out.log"
$frpcErr = Join-Path $PSScriptRoot "temp\frpc.err.log"
$frpcProc = Start-Process -FilePath $frpc `
    -ArgumentList @("-f", "$($c.Token):$($c.TunnelId)", "--disable_log_color") `
    -WindowStyle Hidden -PassThru `
    -RedirectStandardOutput $frpcOut -RedirectStandardError $frpcErr

Write-Host ""
Write-Host "[Tunnel] frpc started (PID=$($frpcProc.Id)), logs: temp\frpc.out.log"
Start-Sleep -Seconds 3
if ($frpcProc.HasExited) {
    Write-Host "[Tunnel] frpc exited! Last log lines:" -ForegroundColor Red
    Get-Content $frpcOut -Tail 15 -ErrorAction SilentlyContinue | Write-Host
    Get-Content $frpcErr -Tail 15 -ErrorAction SilentlyContinue | Write-Host
    Write-Host "[Tunnel] Common causes: wrong Token/TunnelId, tunnel offline, node down" -ForegroundColor Red
    Read-Host "Press Enter to exit"
    exit 1
}
Get-Content $frpcOut -Tail 5 -Encoding UTF8 -ErrorAction SilentlyContinue | Write-Host

# ---- 7. Launch game (sync, so URLs + judge key are printed to this console) ----
$env:WOLFKILLING_PORT = [string]$port
$env:WOLFKILLING_PUBLIC_HOST = $host_

Write-Host ""
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  Wolfkilling-FastAPI (tunneled via SakuraFrp)" -ForegroundColor Cyan
Write-Host "  Public : http://${host_}:${port}/" -ForegroundColor Cyan
Write-Host "  Local  : http://127.0.0.1:${port}/" -ForegroundColor Cyan
Write-Host "  Judge URL + admin key: see banner below (starts with /judge?key=)" -ForegroundColor Cyan
Write-Host "  Press Ctrl+C to stop game AND tunnel" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host ""

try {
    & $py main.py
} finally {
    # Game exited (Ctrl+C / crash) -> stop the tunnel too
    if (-not $frpcProc.HasExited) {
        Write-Host "[Tunnel] Stopping frpc (PID=$($frpcProc.Id))"
        Stop-Process -Id $frpcProc.Id -Force -ErrorAction SilentlyContinue
    }
}

exit $LASTEXITCODE
