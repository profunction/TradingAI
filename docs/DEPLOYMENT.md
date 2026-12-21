# Nightbrew AI Trading Terminal — 目标电脑部署指南

> 版本：v1.0（Phase 6 工程骨架） | 日期：2026-11-30 | 作者：tech-engineer（程远）
>
> **状态声明**：本文对应的脚本与 workflow 是**骨架**，已在云端做静态检查与单测，
> **未在目标 Windows 电脑实际执行**。所有真实安装、硬件检测、交易所连通、
> 模型下载与 Live 解锁都必须在目标电脑验证后才可宣称可用。

---

## 1. 两种安装路径

当前下载入口是源码，使用[本地启动步骤](../README.md#在-windows-上打开终端)。安装包流程供维护者在发布前验收。

| 路径 | 适用人群 | 入口 | Git 要求 |
| --- | --- | --- | --- |
| **GitHub Releases 安装包**（推荐给不懂 Git 的用户） | 只想使用的目标电脑用户 | 下载 `NightbrewSetup.exe` → 双击安装 → 首次运行 `install.bat` | 不需要 |
| **源码 + 一键脚本** | 需要改代码 / 参与开发 | `git clone` → 运行 `install.bat` | 需要 |

两条路径都遵守同一安全基线：
- Live 真实交易默认锁定（`LIVE_TRADING_ENABLED=false`）；
- API Key 全部留空，禁止写入仓库、禁止发给 AI；
- 自动充值关闭，预算 S$15/月；
- 安装包**不内嵌**任何密钥、真实账户资料或大模型文件；
- 模型只由用户在硬件检测后手动确认下载。

---

## 2. Releases 下载安装（无需懂 Git）

1. 打开仓库 Releases 页面，下载最新版 `NightbrewSetup.exe` 与 `NightbrewSetup.sha256`。
2. 校验文件完整性（PowerShell）：
   ```powershell
   Get-FileHash .\NightbrewSetup.exe -Algorithm SHA256
   ```
   将输出哈希与 `.sha256` 文件中的值逐字符对比；**不一致立即删除文件，不要安装**。
3. 双击 `NightbrewSetup.exe`，按向导完成安装（需要管理员权限）。
4. 安装完成后，进入安装目录运行 `install.bat`：它会检测硬件、给出模型档位建议、创建 Python 环境并安装依赖。
5. 看到档位建议后，用户自行决定是否执行 `ollama pull <模型名>`：
   - 本项目**不会自动下载大模型**；
   - 模型许可证需自行确认（Ollama 是 MIT，不等于模型也是 MIT）。
6. 运行 `start.bat` 启动系统。

> 更新：下载新版本安装包并覆盖安装；不要对 Release 安装目录运行 `update.bat`（它面向 Git 克隆）。

---

## 3. 源码安装（Git 用户）

前置条件：Windows 10/11、Python 3.11+、Git、Node.js 20+。
PostgreSQL 客户端（含 `pg_dump`）用于数据库备份，Ollama 用于 Free Mode。

```bat
git clone https://github.com/profunction/TradingAI.git
cd TradingAI
copy .env.example .env
install.bat
cd frontend
npm ci
cd ..
start.bat
```

`install.bat` 的行为：
1. 检查 Python 版本与项目根目录；
2. 幂等创建 `.venv`（已存在则跳过）；
3. 安装项目依赖和 CCXT 公开行情依赖；
4. 调用 `scripts/detect_hardware.py` 输出硬件档位建议；
5. 检测 Ollama；如用户明确输入 `Y` 才提示手动下载模型；
6. 若 `.env` 不存在则复制模板，已存在则不覆盖。

---

## 4. 硬件档位表（来自 `scripts/detect_hardware.py`）

| 档位 | 触发条件 | 模型规模 / 量化 | 并发 | 上下文 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `MINIMAL` | RAM 无法确认 / <16GB / 可用磁盘 <30GB | 3B `Q4_K_M` | 1 | 2048 | CPU Only，严格顺序加载 |
| `SMALL_4BIT_SEQUENTIAL` | RAM ≥16GB | 7B `Q4_K_M` | 1 | 4096 | 16GB 最低运行目标；用完释放内存 |
| `MEDIUM_4BIT` | RAM ≥32GB | 14B `Q4_K_M` | 2 | 8192 | 32GB 推荐档；按实测再收敛 |
| `LARGE_GPU` | RAM ≥32GB 且 VRAM ≥16GB | 32B `Q4_K_M` | 2 | 16384 | 须用户手动选择，不自动启用 |

检测细节：
- CPU：逻辑核数 + 型号；型号不可用时输出 `UNAVAILABLE`。
- RAM：Windows 用 `ctypes.GlobalMemoryStatusEx`，Linux 读 `/proc/meminfo`，最后才尝试 `psutil`。
- GPU：优先 `nvidia-smi`；失败降级为 `UNAVAILABLE`，**不假装没有 GPU**。
- 磁盘：`shutil.disk_usage` 读取可用空间。
- 输出 JSON；可用 `python scripts\detect_hardware.py > hardware.json` 保存。

> 硬件检测本身对系统只读，但**云端未实际执行过**，档位阈值需在目标电脑实测后调整。

---

## 5. 日常操作

| 操作 | 脚本 | 说明 |
| --- | --- | --- |
| 启动 | `start.bat` | 先后台启动后端（127.0.0.1:8000）与前端（127.0.0.1:3000）；前端依赖缺失时跳过并提示 |
| 停止 / 紧急停止 | `stop.bat` | 先 POST Kill Switch（撤单 + 锁定 Live），再按端口停止后端/前端进程；重复执行幂等 |
| 更新 | `update.bat` | 停服 → **备份强制** → `git pull --ff-only` → 重跑 `install.bat` |
| 卸载 | `uninstall.bat` | 必须输入 `UNINSTALL` 二次确认；默认保留数据、备份、`.env` 与 Ollama 模型 |

**重要**：`stop.bat` 调用的 Kill Switch 端点 `/api/oms/kill-switch` 已在 API 层实现（`backend/app/api/routes.py`，需 operator/admin + `KILL_SWITCH` 权限，返回真实撤销计数），但**尚未在目标电脑实测**。
当前脚本在端点不可达时会打印警告并继续停止本地进程，**不宣称 Kill Switch 已生效**；真实撤单与 Live 锁定必须在目标电脑验证。

---

## 6. 备份与恢复

### 6.1 自动备份（`update.bat`）
- 备份目录：`backups\<时间戳>\`
- 内容：PostgreSQL 自定义格式转储 `nightbrew.dump`、`.env`、`docker-compose.yml`
- **备份失败立即中止更新**，禁止跳过。

### 6.2 手动备份
```bat
pg_dump -h 127.0.0.1 -p 5432 -U nightbrew -d nightbrew -F c -f backups\manual.dump
copy .env backups\.env
```

### 6.3 恢复
```bat
call stop.bat
pg_restore -h 127.0.0.1 -p 5432 -U nightbrew -d nightbrew -c backups\nightbrew.dump
copy /Y backups\.env .env
start.bat
```
恢复后必须重新运行数据源探针，确认快照与时钟有效。

> `.env` 与备份目录含敏感信息，**不得提交 Git、不得上传到任何 AI 对话**。

---

## 7. 地区 / 数据源探针（目标电脑执行）

`scripts/probe_sources.py` 本身**不联网**，只输出完整探测清单与判定规则：

```bat
python scripts\probe_sources.py > probe_manifest.json
```

清单覆盖 MASTER_PROMPT §5 的全部 9 个交易所（OKX、Coinbase、Kraken、Binance、
Luno、Hata、Coinhako、Independent Reserve、MX Global）以及 CoinGecko、DefiLlama、
Alternative.me、FRED、MAS、BNM、Securities Commission Malaysia、官方新闻、汇率源。
所有条目默认 `UNVERIFIED` / `enabled=false`。

判定为 `VERIFIED` 必须同时满足：
1. REST 时间接口可达；
2. 地区与账户资格确认（`region_permitted=true`）；
3. 时钟偏移合格；
4. 24 小时 WebSocket 心跳成功率 ≥99%；
5. 限频已观测；
6. `verified_by` 非空（人工签署）。

无公开 API 的来源标 `UNSUPPORTED`（如 Hata 若确认无 API）；网络不通标 `UNAVAILABLE`；
验证超过 30 天降为 `STALE_VERIFICATION`。**禁止用样例数据填补任何未验证来源。**

---

## 8. 安全基线（部署后必须核对）

- `.env` 中所有付费 AI Key 留空（Free Mode）或按需填写（Hybrid Mode）；
- `LIVE_TRADING_ENABLED=false`，提现权限 `EXCHANGE_API_CAN_WITHDRAW=false`；
- `AUTO_TOPUP_ENABLED=false`，预算 S$15 / S$0.50 / S$0.10；
- 数据库端口只绑定 `127.0.0.1`；Grafana / Langfuse 仅本地访问；
- 备份目录与 `.env` 不进 Git；
- 外部新闻/网页内容视为不可信输入，防 Prompt Injection。

---

## 9. 未验证事项（禁止宣称已解决）

### 9.1 Phase 4 遗留
1. **OPA 一致性**：本机无 `opa` 二进制，`policy.rego` 未跑 `opa check` / `opa eval`；
   当前全部走 Python 确定性回退，Rego 与 Python 的一致性需目标电脑验证。
2. **GPL 法务**：Freqtrade / OctoBot / FreqAI / NFI 的进程隔离方案尚待 legal-advisor 结论。
3. **交易所 API**：未实际连接；Live 成交路径在 OMS 中明确拒绝 / NotImplementedError，Phase 6 后续才实测。
4. **测试夹具**：单测中的报价与投票是显式测试输入，不是行情，不得对外展示。
5. **Demo 盯市估值**：目前用平均成本估值，生产环境需接入 Data Engine 实时价格计算 equity / drawdown。
6. **CI 工具链**：本地无 pytest / ruff / pydantic 且禁止安装，仅做了 unittest（29/29）+ compileall + 行宽检查；
   Actions 首次运行才是真实验证。

### 9.2 Phase 6 工程部分
7. **脚本未执行**：五个 `.bat` 只做了静态检查，未在 Windows 实机运行；批处理引号、权限、端口占用处理需实测。
8. **Release workflow 未运行**：PyInstaller 打包、Inno Setup 生成 `NightbrewSetup.exe`、SHA256 与 Release Assets 上传均未实跑；
   `softprops/action-gh-release` 权限与 Tag 触发需在真实仓库验证。
9. **硬件检测未实跑**：档位阈值来自设计假设，需目标电脑记录真实 RAM / VRAM / 磁盘后调参。
10. **探针清单非结果**：`probe_sources.py` 只产出清单，所有来源仍是 UNVERIFIED。
11. **Kill Switch 端点未实测**：`/api/oms/kill-switch` 已在 API 层实现并有 RBAC 校验，但真实撤单与 Live 锁定行为尚未在目标电脑验证；端点不可达时 `stop.bat` 会降级为仅停止本地进程。
12. **止损成交价**：不保证实际成交价格，极端行情可能超过预设亏损；系统不承诺盈利。

---

## 10. 发布物料核对清单（Release 维护者）

- [ ] `NightbrewSetup.exe` 已生成且 SHA256 已写入 `.sha256`；
- [ ] 安装包内无 `.env`、无密钥、无模型文件、无真实账户资料；
- [ ] 更新日志包含版本号与校验值；
- [ ] 安装后 `start.bat` 可用；`update.bat` 备份步骤可成功；
- [ ] 目标电脑完成硬件检测与数据源探针后，才可在 GUI 显示任何「已连接」状态。
