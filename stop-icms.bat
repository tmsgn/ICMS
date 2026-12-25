@echo off
setlocal EnableExtensions

set "NO_PAUSE=0"
for %%A in (%*) do (
    if /I "%%~A"=="--nopause" set "NO_PAUSE=1"
)

echo ========================================================
echo   Stopping ICMS (ports 8000 and 5173)
echo ========================================================
echo.

powershell -NoProfile -Command ^
    "$ports = @(8000, 5173); " ^
    "$pids = @(); " ^
    "foreach ($port in $ports) { " ^
    "  $conns = Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue; " ^
    "  foreach ($c in $conns) { if ($c.OwningProcess -gt 0 -and $pids -notcontains $c.OwningProcess) { $pids += $c.OwningProcess } } " ^
    "} " ^
    "$stopped = 0; " ^
    "foreach ($procId in $pids) { " ^
    "  $proc = Get-Process -Id $procId -ErrorAction SilentlyContinue; " ^
    "  if ($proc) { " ^
    "    Write-Host ('Stopping ' + $proc.ProcessName + ' (PID ' + $procId + ')...'); " ^
    "    & taskkill /PID $procId /T /F | Out-Null; " ^
    "    $stopped++; " ^
    "  } " ^
    "} " ^
    "$cmds = Get-CimInstance Win32_Process -Filter \"Name = 'cmd.exe'\" -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -match 'title ICMS (Backend|Web)' }; " ^
    "foreach ($cmd in $cmds) { " ^
    "  & taskkill /PID $cmd.ProcessId /T /F | Out-Null; " ^
    "  $stopped++; " ^
    "} " ^
    "if ($stopped -eq 0) { Write-Host 'ICMS is not running.' } else { Write-Host 'ICMS stopped.' }"

echo.
if "%NO_PAUSE%"=="0" pause
exit /b 0
