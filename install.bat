@echo off
REM =============================================================================
REM Nightbrew AI Trading Terminal — Windows 一键安装（骨架，Phase 6）
REM 仅创建 Python 虚拟环境与安装项目依赖；不下载大型模型，不写入任何密钥。
REM 模型必须由用户在看到硬件档位建议后，手动确认并执行 ollama pull。
REM =============================================================================
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0" || exit /b 3

REM 管理员权限提示（非管理员也可继续，但部分系统级操作可能失败）
net session >nul 2>&1
if errorlevel 1 echo [提示] 当前不是管理员会话；如遇权限问题请右键"以管理员身份运行"。

echo [1/6] 检查 Python（要求 3.11+）
where python >nul 2>&1
if errorlevel 1 (
  echo [错误] 未找到 python，请先安装 Python 3.11 或更新版本并加入 PATH。
  exit /b 2
)
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)"
if errorlevel 1 (
  echo [错误] Python 版本低于 3.11。
  exit /b 2
)

echo [2/6] 检查项目文件
if not exist "pyproject.toml" (
  echo [错误] 当前目录不是项目根目录（缺少 pyproject.toml）。
  exit /b 3
)

echo [3/6] 创建虚拟环境（已存在则跳过，保持幂等）
if not exist ".venv\Scripts\python.exe" (
  python -m venv .venv
  if errorlevel 1 (
    echo [错误] 创建虚拟环境失败。
    exit /b 4
  )
) else (
  echo [跳过] .venv 已存在。
)

echo [4/6] 安装 Python 依赖与 CCXT 公开行情支持
call ".venv\Scripts\activate.bat"
if errorlevel 1 (
  echo [错误] 激活虚拟环境失败。
  exit /b 5
)
python -m pip install --upgrade pip
if errorlevel 1 (
  echo [错误] 升级 pip 失败。
  exit /b 5
)
python -m pip install -e ".[exchange]"
if errorlevel 1 (
  echo [错误] 安装项目依赖失败；请检查网络与 Python 环境。
  exit /b 6
)

echo [5/6] 检测硬件并输出本地模型档位建议
python -X utf8 scripts\detect_hardware.py
if errorlevel 1 (
  echo [错误] 硬件检测失败；请记录输出后手工排查。
  exit /b 7
)

echo [6/6] 检查 Ollama 与模型（不自动下载）
where ollama >nul 2>&1
if errorlevel 1 (
  echo [提示] 未检测到 ollama；Free Mode 将不可用。请先到 https://ollama.com 安装。
) else (
  set /p "DOWNLOAD=是否现在手动下载本地模型？模型体积较大，请输入 Y 确认 [y/N]: "
  if /i "!DOWNLOAD!"=="Y" (
    echo [提示] 请按上方档位建议自行执行，例如：
    echo   ollama pull ^<按档位选择的模型名^>
    echo [说明] 本项目不自动下载模型；下载前请确认磁盘空间与模型许可证。
  ) else (
    echo [跳过] 未下载模型。
  )
)

if not exist ".env" (
  copy /Y ".env.example" ".env" >nul
  if errorlevel 1 (
    echo [错误] 无法创建 .env。
    exit /b 8
  )
  echo [完成] 已生成 .env 模板；请确认其中 API Key 全部留空、LIVE_TRADING_ENABLED=false。
) else (
  echo [提示] .env 已存在，未覆盖；请手动核对安全默认值。
)

echo [完成] 安装结束。下一步：start.bat；真实数据源需 probe_sources.py 实测后才可启用。
exit /b 0
