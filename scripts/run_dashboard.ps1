# Start the dashboard with the built-in emulator (Windows). Plug and play:
# creates .venv and installs requirements on first run, then opens the browser.
# Usage:  powershell -ExecutionPolicy Bypass -File scripts\run_dashboard.ps1 [-Port 8000]
param([int]$Port = 8000)
# "Continue": Windows PowerShell 5.1 turns any stderr line from python/pip into an error
# under "Stop", so exit codes are checked by hand instead.
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

function Test-Cmd([string[]]$cmd, [string]$code) {
    try { & $cmd[0] @($cmd | Select-Object -Skip 1) -c $code *> $null; return ($LASTEXITCODE -eq 0) } catch { return $false }
}

# find Python 3.10+ ("py" launcher first, then "python")
$py = $null
foreach ($cand in @(@("py", "-3"), @("python"))) {
    if (Test-Cmd $cand "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)") { $py = $cand; break }
}
if (-not $py) {
    Write-Host "Python 3.10 or newer is needed. Install it from https://www.python.org/downloads/ and tick 'Add python.exe to PATH'." -ForegroundColor Red
    exit 1
}

$venvPy = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPy)) {
    Write-Host "First run: creating .venv and installing requirements (about a minute)..."
    & $py[0] @($py | Select-Object -Skip 1) -m venv .venv
    if (-not (Test-Path $venvPy)) { Write-Host "Could not create .venv." -ForegroundColor Red; exit 1 }
}
if (-not (Test-Cmd @($venvPy) "import fastapi, uvicorn, networkx")) {
    & $venvPy -m pip install -q --disable-pip-version-check -r requirements.txt
    if ($LASTEXITCODE -ne 0) { Write-Host "pip install failed; check your internet connection." -ForegroundColor Red; exit 1 }
}

Write-Host ""
Write-Host "Dashboard: http://localhost:$Port   (press Ctrl+C to stop)"
Start-Process "http://localhost:$Port"
& $venvPy -m uvicorn dashboard.server:app --port $Port
