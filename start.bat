@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion

title SubRadar V1.0 Local-First Launcher

set "ROOT_DIR=%~dp0"
if "%ROOT_DIR:~-1%"=="\" set "ROOT_DIR=%ROOT_DIR:~0,-1%"
cd /d "%ROOT_DIR%"

echo ============================================================================
echo   SubRadar V1.0 - Local-First Subscription, AI Balance ^& Asset Radar
echo ============================================================================

if not exist ".env" (
    if exist ".env.example" (
        copy /Y ".env.example" ".env" >nul
        echo [SubRadar] Initialized .env from .env.example
    )
)

set "PYTHON_EXE="
if exist "%ROOT_DIR%\.venv\Scripts\python.exe" (
    set "PYTHON_EXE=%ROOT_DIR%\.venv\Scripts\python.exe"
) else if exist "%ROOT_DIR%\backend\.venv\Scripts\python.exe" (
    set "PYTHON_EXE=%ROOT_DIR%\backend\.venv\Scripts\python.exe"
) else (
    where python >nul 2>nul
    if !errorlevel! equ 0 (
        set "PYTHON_EXE=python"
    )
)

if "%PYTHON_EXE%"=="" (
    echo [ERROR] Python 3.11+ was not found. Please install Python or create .venv first.
    pause
    exit /b 1
)

if not exist "%ROOT_DIR%\frontend\dist\index.html" (
    echo [SubRadar] Frontend production bundle not found, building frontend/dist ...
    where npm >nul 2>nul
    if !errorlevel! neq 0 (
        echo [ERROR] Node.js / npm is required to build frontend/dist for the first run.
        pause
        exit /b 1
    )
    pushd "%ROOT_DIR%\frontend"
    if not exist "node_modules" (
        call npm install
        if !errorlevel! neq 0 (
            popd
            echo [ERROR] npm install failed.
            pause
            exit /b 1
        )
    )
    call npm run build
    if !errorlevel! neq 0 (
        popd
        echo [ERROR] Frontend build failed.
        pause
        exit /b 1
    )
    popd
)

if not exist "%ROOT_DIR%\data" mkdir "%ROOT_DIR%\data"
set "SUBRADAR_DATA_DIR=%ROOT_DIR%\data"
if "%PORT%"=="" set "PORT=8000"

echo [SubRadar] Applying SQLite WAL database migrations (alembic upgrade head)...
pushd "%ROOT_DIR%\backend"
"%PYTHON_EXE%" -m alembic upgrade head
if !errorlevel! neq 0 (
    popd
    echo [ERROR] Database migration failed. Ensure dependencies are installed: pip install -r backend/requirements.txt
    pause
    exit /b 1
)

echo.
echo [SubRadar] Starting single-port server at http://127.0.0.1:%PORT% (workers=1)
echo [SubRadar] Press Ctrl+C to stop the server.
echo.
start "" "http://127.0.0.1:%PORT%"
"%PYTHON_EXE%" -m uvicorn app.main:app --host 127.0.0.1 --port %PORT% --workers 1
popd

endlocal
