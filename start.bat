@echo off
REM =============================================================================
REM Nightbrew AI Trading Terminal — 启动脚本（骨架，Phase 6）
REM Live 交易默认锁定；未通过地区/数据源探针前，GUI 不得显示任何源为已连接。
REM =============================================================================
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0" || exit /b 2

echo [1/4] 检查运行环境
if not exist ".venv\Scripts\python.exe" (
  echo [错误] 未找到 .venv，请先运行 install.bat。
  exit /b 2
)
if not exist ".env" (
  echo [错误] 未找到 .env，请先运行 install.bat 生成并核对配置。
  exit /b 2
)

echo [2/4] 检查前端依赖
if exist "frontend\package.json" (
  if not exist "frontend\node_modules" (
    echo [提示] 未找到 frontend\node_modules，请先在该目录执行 npm ci。
  )
) else (
  echo [提示] 未找到 frontend\package.json，跳过前端启动。
)

echo [3/4] 启动后端（本地回环地址）
start "Nightbrew-Backend" ".venv\Scripts\python.exe" -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
if errorlevel 1 (
  echo [错误] 后端启动命令失败。
  exit /b 3
)

echo [4/4] 启动前端（如已安装依赖）
if exist "frontend\node_modules" (
  start "Nightbrew-Frontend" /D "%~dp0frontend" cmd /d /c "npm run dev -- --hostname 127.0.0.1 --port 3000"
  if errorlevel 1 (
    echo [错误] 前端启动命令失败。后端已启动。
    exit /b 4
  )
  echo [完成] 前端地址 http://127.0.0.1:3000
) else (
  echo [跳过] 前端依赖未安装。
)

echo [完成] 后端地址 http://127.0.0.1:8000
echo [提醒] Live 默认锁定；数据源默认 UNVERIFIED；未验证前不得启用真实交易。
exit /b 0
