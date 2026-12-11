$ErrorActionPreference = "Stop"

$RootDir = Split-Path -Parent $PSScriptRoot
Set-Location $RootDir

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "[PingVault] Created .env from .env.example" -ForegroundColor Cyan
}

$PythonExe = "python"
if (Test-Path "$RootDir\.venv\Scripts\python.exe") {
    $PythonExe = "$RootDir\.venv\Scripts\python.exe"
} elseif (Test-Path "$RootDir\backend\.venv\Scripts\python.exe") {
    $PythonExe = "$RootDir\backend\.venv\Scripts\python.exe"
}

$Env:PINGVAULT_DATA_DIR = "$RootDir\data"

Write-Host "[PingVault] Running database migrations (alembic upgrade head)..." -ForegroundColor Cyan
Push-Location "$RootDir\backend"
& $PythonExe -m alembic upgrade head
Pop-Location

Write-Host "[PingVault] Starting FastAPI backend on http://127.0.0.1:8000 ..." -ForegroundColor Green
$BackendProc = Start-Process -FilePath $PythonExe `
    -ArgumentList "-m", "uvicorn", "app.main:app", "--reload", "--host", "127.0.0.1", "--port", "8000" `
    -WorkingDirectory "$RootDir\backend" `
    -PassThru -NoNewWindow

Write-Host "[PingVault] Starting Vite frontend on http://127.0.0.1:5173 ..." -ForegroundColor Green
try {
    Push-Location "$RootDir\frontend"
    npm run dev
} finally {
    Pop-Location
    if ($BackendProc -and -not $BackendProc.HasExited) {
        Write-Host "[PingVault] Stopping FastAPI backend..." -ForegroundColor Yellow
        Stop-Process -Id $BackendProc.Id -Force -ErrorAction SilentlyContinue
    }
}
