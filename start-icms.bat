@echo off
setlocal EnableExtensions

set "NO_BROWSER=0"
set "NO_PAUSE=0"
for %%A in (%*) do (
    if /I "%%~A"=="--no-browser" set "NO_BROWSER=1"
    if /I "%%~A"=="--nopause" set "NO_PAUSE=1"
)

set "REPO=%~dp0"
if "%REPO:~-1%"=="\" set "REPO=%REPO:~0,-1%"
set "BACKEND=%REPO%\backend"
set "WEB=%REPO%\web"

echo ========================================================
echo   ICMS Local Launcher (Bahir Dar University)
echo ========================================================
echo.

if not exist "%BACKEND%\alembic.ini" (
    echo [ERROR] Could not find backend\alembic.ini under "%REPO%".
    goto :fail
)
if not exist "%WEB%\package.json" (
    echo [ERROR] Could not find web\package.json under "%REPO%".
    goto :fail
)

REM --- Check if ports 8000 or 5173 are already running ---
powershell -NoProfile -Command "$p8000 = Get-NetTCPConnection -State Listen -LocalPort 8000 -ErrorAction SilentlyContinue; $p5173 = Get-NetTCPConnection -State Listen -LocalPort 5173 -ErrorAction SilentlyContinue; if ($p8000 -and $p5173) { exit 3 } elseif ($p8000 -or $p5173) { exit 2 } else { exit 0 }"
set "PORT_STATE=%ERRORLEVEL%"
if "%PORT_STATE%"=="3" (
    echo ICMS is already running on http://localhost:5173 and http://localhost:8000.
    echo Run stop-icms.bat first if you want a clean restart.
    if "%NO_BROWSER%"=="0" start "" "http://localhost:5173"
    goto :done
)
if "%PORT_STATE%"=="2" (
    echo [ERROR] One of ports 8000 or 5173 is already in use.
    echo Run stop-icms.bat first, then try again.
    goto :fail
)

REM --- Locate Python 3.12+ with uvicorn and alembic ---
set "PY_EXE="
set "PY_ARG="
if defined ICMS_PYTHON call :try_python "%ICMS_PYTHON%"
if not defined PY_EXE call :try_python "%BACKEND%\.venv\Scripts\python.exe"
if not defined PY_EXE call :try_python "%REPO%\.venv\Scripts\python.exe"
if not defined PY_EXE call :try_python "%USERPROFILE%\Desktop\TimetableApp\.venv\Scripts\python.exe"
if not defined PY_EXE call :try_py_launcher
if not defined PY_EXE call :try_python_path

if not defined PY_EXE (
    echo [ERROR] Could not find Python 3.12+ with ICMS backend packages installed.
    echo Create backend\.venv and install requirements-dev.txt, or set ICMS_PYTHON.
    goto :fail
)
echo [1/5] Using Python: %PY_EXE% %PY_ARG%

REM --- Check Node.js and npm ---
where npm >nul 2>nul
if errorlevel 1 (
    echo [ERROR] npm was not found on PATH. Install Node.js 20+ and try again.
    goto :fail
)
echo [2/5] Checking web dependencies...
if not exist "%WEB%\node_modules\.bin\vite.cmd" (
    echo Installing web dependencies ^(first time only^)...
    pushd "%WEB%"
    call npm ci
    if errorlevel 1 (
        popd
        echo [ERROR] npm ci failed in web\.
        goto :fail
    )
    popd
)

REM --- Run migrations and seed default staff users (no passwords stored) ---
echo [3/5] Running database migrations and checking staff accounts...
pushd "%BACKEND%"
set "PYTHONPATH=%BACKEND%"
"%PY_EXE%" %PY_ARG% -m alembic upgrade head
if errorlevel 1 (
    popd
    echo [ERROR] Database migration failed.
    goto :fail
)
echo.
"%PY_EXE%" %PY_ARG% -m app.core.seed
if errorlevel 1 (
    popd
    echo [ERROR] Seeding staff accounts failed.
    goto :fail
)
popd
echo.
echo --------------------------------------------------------
echo   If any account above shows "CREATED", copy its
echo   one-time password before closing this window.
echo   Passwords are never written to any file.
echo --------------------------------------------------------
echo.

REM --- Start backend and web servers in titled minimized windows ---
echo [4/5] Starting Backend ^(http://127.0.0.1:8000^) and Web ^(http://localhost:5173^)...
if not defined CORS_ORIGINS set "CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173"
if not defined VITE_API_URL set "VITE_API_URL=http://127.0.0.1:8000"
if defined PY_ARG (
    start "ICMS Backend" /D "%BACKEND%" /MIN cmd /k "title ICMS Backend && "%PY_EXE%" %PY_ARG% -m uvicorn app.main:app --host 127.0.0.1 --port 8000"
) else (
    start "ICMS Backend" /D "%BACKEND%" /MIN cmd /k "title ICMS Backend && "%PY_EXE%" -m uvicorn app.main:app --host 127.0.0.1 --port 8000"
)
start "ICMS Web" /D "%WEB%" /MIN cmd /k "title ICMS Web && npm run dev -- --host localhost --port 5173 --strictPort"

REM --- Wait for both servers to respond ---
echo [5/5] Waiting for ICMS to become ready...
powershell -NoProfile -Command "$okApi = $false; $okWeb = $false; for ($i = 0; $i -lt 60; $i++) { if (-not $okApi) { try { $r = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8000/health' -TimeoutSec 3; if ($r.StatusCode -eq 200) { $okApi = $true } } catch {} }; if (-not $okWeb) { try { $r = Invoke-WebRequest -UseBasicParsing -Uri 'http://localhost:5173/' -TimeoutSec 5; if ($r.StatusCode -eq 200) { $okWeb = $true } } catch {} }; if ($okApi -and $okWeb) { exit 0 }; Start-Sleep -Seconds 1 }; if (-not $okApi) { Write-Host '[ERROR] Backend did not respond on http://127.0.0.1:8000/health.' }; if (-not $okWeb) { Write-Host '[ERROR] Web app did not respond on http://localhost:5173.' }; exit 1"
if errorlevel 1 (
    echo Check the "ICMS Backend" and "ICMS Web" windows in the taskbar for details.
    goto :fail
)

echo.
echo ========================================================
echo   ICMS is running!
echo   Web app : http://localhost:5173
echo   API docs: http://localhost:8000/docs
echo   Stop    : double-click stop-icms.bat
echo ========================================================
echo.

if "%NO_BROWSER%"=="0" start "" "http://localhost:5173"
goto :done

:try_python
if not exist "%~1" exit /b 0
"%~1" -c "import sys, uvicorn, alembic; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)" >nul 2>nul
if not errorlevel 1 (
    set "PY_EXE=%~1"
    set "PY_ARG="
)
exit /b 0

:try_py_launcher
where py >nul 2>nul
if errorlevel 1 exit /b 0
py -3 -c "import sys, uvicorn, alembic; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)" >nul 2>nul
if not errorlevel 1 (
    set "PY_EXE=py"
    set "PY_ARG=-3"
)
exit /b 0

:try_python_path
where python >nul 2>nul
if errorlevel 1 exit /b 0
python -c "import sys, uvicorn, alembic; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)" >nul 2>nul
if not errorlevel 1 (
    set "PY_EXE=python"
    set "PY_ARG="
)
exit /b 0

:fail
echo.
if "%NO_PAUSE%"=="0" pause
exit /b 1

:done
if "%NO_PAUSE%"=="0" pause
exit /b 0
