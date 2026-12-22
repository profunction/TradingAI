@echo off
REM =============================================================================
REM Nightbrew AI Trading Terminal — 更新脚本（骨架，Phase 6）
REM 顺序：停止服务 → 备份数据库与配置 → 拉取更新 → 重新执行 install.bat。
REM 从 GitHub Releases 安装（无 Git）的用户：请下载新安装包后运行，勿用本脚本。
REM =============================================================================
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0" || exit /b 2

net session >nul 2>&1
if errorlevel 1 echo [提示] 非管理员会话；更新数据库备份可能需要更高权限。

echo [1/5] 先停止服务（含 Kill Switch 请求）
call "%~dp0stop.bat"
if errorlevel 1 (
  echo [警告] stop.bat 返回非零，仍继续执行备份；请人工确认服务状态。
)

echo [2/5] 生成备份目录
for /f %%T in ('echo %DATE:~0,4%%DATE:~5,2%%DATE:~8,2%-%TIME:~0,2%%TIME:~3,2%%TIME:~6,2%') do set "STAMP=%%T"
set "STAMP=%STAMP: =0%"
set "BACKUP=backups\%STAMP%"
if exist "%BACKUP%" (
  echo [警告] 备份目录已存在：%BACKUP%；将使用原名覆盖同名文件。
) else (
  mkdir "%BACKUP%"
  if errorlevel 1 (
    echo [错误] 无法创建备份目录。
    exit /b 2
  )
)

echo [3/5] 备份数据库（需本机安装 pg_dump；密码按提示手动输入，不得写入脚本）
where pg_dump >nul 2>&1
if errorlevel 1 (
  echo [错误] 未找到 pg_dump，备份中止。请安装 PostgreSQL 客户端后重试，禁止跳过备份直接更新。
  exit /b 3
)
for /f "usebackq tokens=1,* delims==" %%A in (`findstr /B "POSTGRES_DB= POSTGRES_USER= POSTGRES_PORT=" .env 2^>nul`) do (
  if "%%A"=="POSTGRES_DB" set "DB_NAME=%%B"
  if "%%A"=="POSTGRES_USER" set "DB_USER=%%B"
  if "%%A"=="POSTGRES_PORT" set "DB_PORT=%%B"
)
if not defined DB_NAME set "DB_NAME=nightbrew"
if not defined DB_USER set "DB_USER=nightbrew"
if not defined DB_PORT set "DB_PORT=5432"
pg_dump -h 127.0.0.1 -p %DB_PORT% -U %DB_USER% -d %DB_NAME% -F c -f "%BACKUP%\nightbrew.dump"
if errorlevel 1 (
  echo [错误] 数据库备份失败，更新已中止。
  exit /b 4
)

echo [4/5] 备份配置（.env 含敏感信息，禁止提交到 Git）
if exist ".env" copy /Y ".env" "%BACKUP%\.env" >nul
if exist "docker-compose.yml" copy /Y "docker-compose.yml" "%BACKUP%\docker-compose.yml" >nul
echo [完成] 备份已写入 %BACKUP%

echo [5/5] 拉取更新（无 Git 的 Release 用户请改用安装包）
if exist ".git" (
  where git >nul 2>&1
  if errorlevel 1 (
    echo [错误] 检测到 .git 但未找到 git 命令。
    exit /b 5
  )
  git pull --ff-only
  if errorlevel 1 (
    echo [错误] git pull 失败；备份已保留，可安全重试或手动恢复。
    exit /b 6
  )
  call "%~dp0install.bat"
  if errorlevel 1 (
    echo [错误] 更新后安装步骤失败；请依据备份恢复。
    exit /b 7
  )
) else (
  echo [提示] 未检测到 .git（Release 安装）；请从 GitHub Releases 下载新版本安装包。
)

echo [完成] 更新流程结束。请运行 start.bat 并复核数据源探针状态。
exit /b 0
