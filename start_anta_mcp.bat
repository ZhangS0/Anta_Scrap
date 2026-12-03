@echo off
cd /d "%~dp0"

echo ============================================================
echo   Anta BI MCP server (external, port 8002)
echo ============================================================

if defined ANTA_MCP_API_KEY goto RUN

echo.
echo ANTA_MCP_API_KEY is not set in environment.
set /p "ANTA_MCP_API_KEY=Enter API key (empty = quit; open mode needs ANTA_MCP_ALLOW_OPEN=1): "
echo.

:RUN
if defined ANTA_MCP_API_KEY goto AUTH
if not defined ANTA_MCP_ALLOW_OPEN goto NOKEY
echo [WARN] ANTA_MCP_ALLOW_OPEN=1 -^> OPEN mode. Do NOT expose to the internet this way.
goto START

:NOKEY
echo.
echo [ERROR] No API key. This server listens on 0.0.0.0, so open mode is refused.
echo         Deploy machine : set ANTA_MCP_API_KEY as a persistent user environment variable
echo                          ^(also required by scripts\mcp_watchdog.py, which restarts this bat unattended^)
echo         Local debug    : set ANTA_MCP_ALLOW_OPEN=1 to allow open mode
echo.
pause
exit /b 2

:AUTH
echo [OK]   Auth enabled (Authorization: Bearer ^<ANTA_MCP_API_KEY^>)

:START
echo.
echo Endpoint: http://0.0.0.0:8002/mcp
echo Press Ctrl+C to stop.
echo.

".venv\Scripts\anta-mcp.exe" --host 0.0.0.0 --port 8002
