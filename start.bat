@echo off
setlocal
cd /d "%~dp0"
if not defined RESEARCH_PORT set "RESEARCH_PORT=8765"
if not exist ".venv\Scripts\python.exe" (
    where py >nul 2>&1
    if errorlevel 1 (
        python -m venv .venv || goto error
    ) else (
        py -3 -m venv .venv || goto error
    )
)
fc /b "backend\requirements.txt" ".venv\research-requirements" >nul 2>&1
if errorlevel 1 (
    ".venv\Scripts\python.exe" -m pip install -r backend\requirements.txt || goto error
    copy /y "backend\requirements.txt" ".venv\research-requirements" >nul || goto error
)
fc /b "frontend\package-lock.json" "frontend\node_modules\.research-lock" >nul 2>&1
if errorlevel 1 (
    pushd frontend
    call npm ci --no-audit --no-fund || goto frontend_error
    copy /y "package-lock.json" "node_modules\.research-lock" >nul || goto frontend_error
    popd
)
pushd frontend
call npm run build || goto frontend_error
popd
echo.
echo Research Library is available at http://127.0.0.1:%RESEARCH_PORT%
echo.
".venv\Scripts\python.exe" -m uvicorn backend.main:app --host 127.0.0.1 --port "%RESEARCH_PORT%" --no-proxy-headers
exit /b %errorlevel%

:frontend_error
popd
:error
echo Launch failed. See the error above. Python 3.11+ and Node.js 22+ are required.
exit /b 1
