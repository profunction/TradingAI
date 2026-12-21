@echo off
REM =============================================================================
REM Nightbrew AI Trading Terminal — 停止 / 紧急停止脚本（骨架，Phase 6）
REM 顺序：先请求 Kill Switch 撤销挂单并锁定 Live，再停止本地服务进程。
REM 注意：Kill Switch HTTP 端点需由 API 层实现并在目标电脑验证；本脚本不假定它已存在。
REM =============================================================================
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0" || exit /b 2

set "KILL_SWITCH_URL=http://127.0.0.1:8000/api/oms/kill-switch"

echo [1/3] 请求 Kill Switch（撤单 + 锁定 Live）
where curl >nul 2>&1
if errorlevel 1 (
  echo [警告] 未找到 curl，跳过 HTTP Kill Switch；请从 GUI 或 API 手动触发。
) else (
  curl -sS -X POST "%KILL_SWITCH_URL%" --max-time 5
  if errorlevel 1 (
    echo [警告] Kill Switch 请求失败或端点尚未实现；继续执行本地进程停止。
  ) else (
    echo [完成] Kill Switch 请求已发送。
  )
)

echo [2/3] 停止监听 8000 端口的进程
set "STOPPED=0"
for /f "tokens=5" %%P in ('netstat -ano ^| findstr ":8000" ^| findstr "LISTENING"') do (
  taskkill /PID %%P /F >nul 2>&1
  if not errorlevel 1 set "STOPPED=1"
)
if "%STOPPED%"=="0" echo [提示] 未发现后端监听进程（幂等：视为已停止）。

echo [3/3] 停止监听 3000 端口的进程
set "STOPPED_FE=0"
for /f "tokens=5" %%P in ('netstat -ano ^| findstr ":3000" ^| findstr "LISTENING"') do (
  taskkill /PID %%P /F >nul 2>&1
  if not errorlevel 1 set "STOPPED_FE=1"
)
if "%STOPPED_FE%"=="0" echo [提示] 未发现前端监听进程（幂等：视为已停止）。

echo [完成] 已执行停止流程。持仓风险请通过 GUI 复核；本脚本不保证实际成交价格。
exit /b 0
