$ErrorActionPreference = "Stop"

$RootDir = Split-Path -Parent $PSScriptRoot
Set-Location $RootDir

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "[SubRadar] Created .env from .env.example" -ForegroundColor Cyan
}

$PythonExe = "python"
if (Test-Path "$RootDir\.venv\Scripts\python.exe") {
    $PythonExe = "$RootDir\.venv\Scripts\python.exe"
} elseif (Test-Path "$RootDir\backend\.venv\Scripts\python.exe") {
    $PythonExe = "$RootDir\backend\.venv\Scripts\python.exe"
}

$Env:SUBRADAR_DATA_DIR = "$RootDir\data"

Write-Host "[SubRadar] Running database migrations (alembic upgrade head)..." -ForegroundColor Cyan
Push-Location "$RootDir\backend"
& $PythonExe -m alembic upgrade head
Pop-Location

Write-Host "[SubRadar] Starting FastAPI backend on http://127.0.0.1:8000 ..." -ForegroundColor Green
$BackendProc = Start-Process -FilePath $PythonExe `
    -ArgumentList "-m", "uvicorn", "app.main:app", "--reload", "--host", "127.0.0.1", "--port", "8000" `
    -WorkingDirectory "$RootDir\backend" `
    -PassThru -NoNewWindow

Write-Host "[SubRadar] Starting Vite frontend on http://127.0.0.1:5173 ..." -ForegroundColor Green
try {
    Push-Location "$RootDir\frontend"
    npm run dev
} finally {
    Pop-Location
    if ($BackendProc -and -not $BackendProc.HasExited) {
        Write-Host "[SubRadar] Stopping FastAPI backend..." -ForegroundColor Yellow
        Stop-Process -Id $BackendProc.Id -Force -ErrorAction SilentlyContinue
    }
}
