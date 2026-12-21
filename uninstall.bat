@echo off
REM =============================================================================
REM Nightbrew AI Trading Terminal — 卸载脚本（骨架，Phase 6）
REM 默认保留数据、备份、配置与本地模型；必须输入 UNINSTALL 二次确认。
REM =============================================================================
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0" || exit /b 2

net session >nul 2>&1
if errorlevel 1 echo [提示] 非管理员会话；删除 Python 环境时可能需要更高权限。

echo [警告] 本操作会删除 .venv 与前端 node_modules；数据、备份、.env 与 Ollama 模型默认保留。
set "CONFIRM="
set /p "CONFIRM=请输入 UNINSTALL 确认卸载（其他输入取消）: "
if /i not "%CONFIRM%"=="UNINSTALL" (
  echo [取消] 未执行卸载。
  exit /b 0
)

echo [1/4] 停止服务并触发 Kill Switch
call "%~dp0stop.bat"

echo [2/4] 删除 Python 虚拟环境
if exist ".venv" (
  rmdir /S /Q ".venv"
  if errorlevel 1 echo [警告] 删除 .venv 失败，请手动处理。
) else (
  echo [提示] .venv 不存在，跳过。
)

echo [3/4] 询问是否删除前端依赖
set "DEL_FE="
set /p "DEL_FE=是否删除 frontend\node_modules？输入 Y 删除 [y/N]: "
if /i "%DEL_FE%"=="Y" (
  if exist "frontend\node_modules" rmdir /S /Q "frontend\node_modules"
)

echo [4/4] 保留数据确认
echo [完成] 卸载结束。以下目录均被保留：backups\、data\、.env、Ollama 本地模型。
echo [提醒] 如需彻底删除，请手动处理上述目录，并确认已备份财务与审计记录。
exit /b 0
