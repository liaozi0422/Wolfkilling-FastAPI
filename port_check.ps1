# port_check.ps1
# Port-occupancy check and cleanup helper for start.bat
# Standalone, English-only to avoid PS 5.x encoding issues
# Usage: port_check.ps1 -Port 8000

param(
    [Parameter(Mandatory=$false)]
    [int]$Port = 8000
)

$ErrorActionPreference = 'Continue'
$tag = 'Port'  # use variable to avoid PS 5.x parsing [Port] as array index

Write-Host ("[{0}] Checking port {1}..." -f $tag, $Port)

$conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if (-not $conn) {
    Write-Host ("[{0}] Port {1} is free" -f $tag, $Port)
    exit 0
}

$pids = $conn | ForEach-Object { $_.OwningProcess } | Sort-Object -Unique
$killed = $false

foreach ($procId in $pids) {  # avoid $pid, which is read-only in PowerShell
    if ($procId -le 0) { continue }
    $proc = Get-Process -Id $procId -ErrorAction SilentlyContinue
    if (-not $proc) { continue }
    $name = $proc.ProcessName
    if ($name -match '^(python|uvicorn|main|py)$') {
        Write-Host ("[{0}] Occupied by {1} (PID={2}), killing..." -f $tag, $name, $procId)
        try {
            Stop-Process -Id $procId -Force -ErrorAction Stop
            Write-Host ("[{0}] Killed PID={1}" -f $tag, $procId)
            $killed = $true
        } catch {
            Write-Host ("[{0}] Kill failed! Run manually: Stop-Process -Id {1} -Force ({2})" -f $tag, $procId, $_.Exception.Message)
        }
    } else {
        Write-Host ("[{0}] Occupied by {1} (PID={2}) - not our process, skipping" -f $tag, $name, $procId)
    }
}

if ($killed) {
    Write-Host ("[{0}] Waiting for port to release..." -f $tag)
    Start-Sleep -Seconds 2
    $still = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    if ($still) {
        Write-Host ("[{0}] WARNING: port still occupied, startup may fail" -f $tag)
    } else {
        Write-Host ("[{0}] Port released" -f $tag)
    }
}
exit 0
