# Nightbrew AI Trading Terminal — Phase 1 完成清单与后续检查点

> 版本：v1.0 | 日期：2026-11-30 | 作者：tech-engineer（程远）
> 仓库：`profunction/TradingAI`（当前工作副本分支 `main`；**本阶段未执行 commit / push，由主理人统一提交**）
>
> **状态标记**：`✅ 已完成` / `⚠️ 已完成但需目标机验证` / `⏳ 未完成或不属于 Phase 1` / `🚫 禁止在当前电脑执行`

---

## 1. Phase 1 需求对照

| # | MASTER_PROMPT Phase 1 要求 | 状态 | 证据 / 说明 |
| --- | --- | --- | --- |
| 1 | 检查开源项目（官方仓库、许可证、维护状态、兼容性） | ✅ | `docs/OPEN_SOURCE_RESEARCH.md`：24 个项目逐一核查；GitHub API + `LICENSE` 原文；含「不兼容或需替代」清单 |
| 2 | 验证硬件配置 | ⚠️ | `docs/COST_ESTIMATE.md` 给出 16GB/32GB 两套估算模型；**真实目标电脑硬件检测只能在目标机执行**，当前电脑未安装/检测运行依赖 |
| 3 | 设计系统架构 | ✅ | `docs/ARCHITECTURE.md`：6 层模块清单、Mermaid 数据流图、六阶段 Agent 流程、Decision/Risk 边界、Demo/Live 隔离、Adapter Pattern、假设与验证对照 |
| 4 | 建立统一数据中心 | ⚠️ | `docs/DATA_CENTER.md`（data-analyst）：Canonical Model、8 字段、Snapshot、Quality Gate、Data Gate、查询 API 契约已设计；**所有外部源默认 `UNVERIFIED`**，目标电脑探针 `nc.cli probe` 尚未执行 |
| 5 | 建立数据库 | ✅ | `docs/DATABASE_SCHEMA.md`（队友产出）+ `docker-compose.yml` 中 PostgreSQL/TimescaleDB 与 Alembic 迁移骨架 |
| 6 | 实现专业 GUI | ⚠️ | `frontend/` Next.js + Tailwind + shadcn/ui 骨架已存在；**Wickline 经核查不能作为主框架**，图表采用 Lightweight Charts（详细集成在后续阶段），15 页尚未全部实现 |
| 7 | Docker Compose 配置 | ⚠️ | `docker-compose.yml` 已存在（PG/TimescaleDB、Redis 7.2、Prometheus、Grafana、可选 Langfuse）；🚫 当前电脑禁止 `docker compose up` |
| 8 | 环境变量模板 | ✅ | `.env.example`：付费 Key 全空、Live 默认 false、预算 S$15、自动充值 false |
| 9 | GitHub Actions CI | ⚠️ | `.github/workflows/ci.yml` 已存在；需在首次推送后由主理人确认 Actions 实际运行结果 |
| 10 | 仓库转 Private | ⏳ | 需求明确要求，须主理人在 GitHub Settings 操作；本Agent无权限且不擅自改远端设置 |
| 11 | 云/目标机分工边界 | ✅ | `docs/INSTALL.md` + 架构第 4 节明确当前电脑只写代码、目标电脑做硬件检测与安装 |
| 12 | 成本估算（RAM/存储/电费/API） | ✅ | `docs/COST_ESTIMATE.md`：硬件、100GB 分配、按 S$0.3116/kWh（2026 Q4 已核查）算电费、S$15 分配与压力测试 |

## 2. 本轮（tech-engineer）新增/修改文件

| 文件 | 内容 | 状态 |
| --- | --- | --- |
| `docs/OPEN_SOURCE_RESEARCH.md` | 24 项目许可证/仓库/维护状态/可行性；9 项不兼容或替代结论 | ✅ |
| `docs/ARCHITECTURE.md` | 系统架构、数据流、Cloud-First 流程、Agent 六阶段、Decision/Risk 边界、Demo/Live 隔离、Adapter Pattern | ✅ |
| `docs/COST_ESTIMATE.md` | 硬件/电费/API 预算估算，明确非承诺 | ✅ |
| `docs/PHASE1_CHECKLIST.md` | 本文件 | ✅ |

**未修改**：`MASTER_PROMPT.md`、`README.md`；**未执行**：`git commit`、`git push`。

---

## 3. Phase 1 退出条件（Gate）

进入 Phase 2 前必须全部满足：

- [x] 24 个开源项目核查完成，许可证与 URL 均有出处，查不到的写「未能验证」
- [x] 明确列出不兼容/需替代项目及替代方案（Redis 8+ / Wickline / TradingAgents / GPL 系 / TSL / Langfuse / MLflow / Grafana）
- [x] 架构文档明确 AI 无下单权、Data Gate 前置、Demo/Live 隔离、Kill Switch 快速路径
- [x] 成本估算标注「估算非承诺」，电价与 API 计费口径有依据
- [ ] GitHub Actions 在首次推送后实际跑绿（主理人执行）
- [ ] 仓库已改为 Private（主理人执行）
- [ ] 目标电脑完成硬件检测与数据源探针（安装后执行，不阻塞云端 Phase 2 编码，但阻塞任何「已连接」声明）

---

## 4. Phase 2-6 依赖检查点

### Phase 2 — Ollama 5 免费 AI + Free Mode

**前置依赖**：Phase 1 的 M01/M02 骨架可跑；M03 Query API 契约与单测通过。

| 检查点 | 通过标准 | 阻塞则 |
| --- | --- | --- |
| Ollama 安装（目标机） | 硬件检测输出 CPU/RAM/GPU/VRAM/磁盘；按档位下载 4-bit 模型成功 | 保持 Free Mode 不可用，GUI 显示未配置 |
| 5 模型可加载 | Model Scheduler 顺序加载/释放，16GB 档不 OOM | 降低并发或上下文长度 |
| 六阶段图（Mock 模型） | Independent→Peer Review→Cross Verification→Debate→Revision→Final Vote 全阶段可跑，最多 3 轮 | 不得进入 Phase 3 |
| 独立性与反从众 | 每 Agent 先独立输出再读他人意见；有单测证明 | 修复流程后再继续 |
| 5/5 投票门槛 | 非一致即 `WAIT/NO TRADE`；反对意见保留 | 修复后再继续 |
| 零 API 费用 | Free Mode 下付费 Key 全空仍可运行 | 修复后再继续 |

### Phase 3 — LiteLLM 5 付费 AI + Hybrid + Budget Controller

**前置依赖**：Phase 2 六阶段图稳定；`submit_vote()` 权限隔离测试通过。

| 检查点 | 通过标准 | 阻塞则 |
| --- | --- | --- |
| LiteLLM 网关 | 5 个付费模型可切换版本；`response_cost` 与实际账单可对账 | 不得称「费用统计可用」 |
| Budget Controller | 调用前预留 + 并发锁；超额拒绝；80% 预警；自动充值 false | 禁止启用 Hybrid |
| 动态价格 | 无硬编码永久价格；定期同步 cost map | 修复后再继续 |
| Evidence Package | 不含完整 K 线/全量新闻；Function Calling 返回限长并记来源时间戳 | 修复后再继续 |
| 5/5 付费同意 | 不一致不进入风险审核；修改后旧审批失效 | 修复后再继续 |
| 预算压力测试 | S$0.10/会议 × 5 次/日 × 30 天不超 S$15；不足时降级模型档位而非超支 | 调整模型档位或上报提高预算 |

### Phase 4 — 量化策略 + Decision Engine + Risk Engine + Demo

**前置依赖**：Phase 3 预算与 Hybrid 流程通过；数据源在目标机完成验证并写入 `data_source_registry`。

| 检查点 | 通过标准 | 阻塞则 |
| --- | --- | --- |
| Strategy Adapter | 所有策略经统一 Adapter；自带下单通道已禁用 | 禁止接入策略 |
| GPL 隔离 | Freqtrade/OctoBot/Hummingbot/NFI 仅进程隔离，未复制源码；legal-advisor 结论已出 | 只用概念自研实现 |
| OPA 策略单测 | 覆盖 5/5、数据有效、未过期、预算内、Live 授权；不满足即 BLOCK | 不得启用交易 |
| Risk Engine | Spot Only、0.5%/日损 1%/回撤 5%、点差/滑点/流动性限额、Kill Switch 全部可测 | 不得启用交易 |
| OMS 幂等 | 重复下单测试通过；Demo/Live 表与实例完全隔离 | 不得启用交易 |
| Demo 真实行情 | 数据来自已验证源；模拟手续费/滑点/部分成交；禁止样例数据 | 保持 Demo 不可用并明示 |
| 防未来数据 | 信号不使用未来数据、不把 repainting 当实时信号 | 修复后再继续 |

### Phase 5 — 回测 + Free/Hybrid 对比 + 优化

**前置依赖**：Phase 4 Demo 隔离与回测数据质量通过。

| 检查点 | 通过标准 | 阻塞则 |
| --- | --- | --- |
| 回测完整性 | Walk-Forward、Out-of-Sample、Monte Carlo、Stress 均支持；无 Look-Ahead/Data Leakage | 结果不得用于决策 |
| 指标记录 | Net Profit/Win Rate/Max DD/Sharpe/Profit Factor/费用/滑点/API 成本/延迟/False Signals 齐全 | 修复后再继续 |
| 对照组 | Free / Hybrid / 无 AI 策略 / Buy & Hold / Cash 五组对比 | 修复后再继续 |
| 优化边界 | AI 不得自动修改 Live 策略与风险规则；新策略须回测+Demo+用户批准 | 回滚优化 |
| 可观测性决策 | 依据实测 RAM 决定是否引入 Langfuse/MLflow，不盲目全上 | 保持轻量自建 trace |

### Phase 6 — 安全 + 交易所 API + 一键脚本 + Live

**前置依赖**：Phase 1-5 全部 Gate 通过；许可证复核完成。

| 检查点 | 通过标准 | 阻塞则 |
| --- | --- | --- |
| 密钥安全 | 加密存储、无提现权限、不发给 AI、不入 Git；RBAC 与审计日志可用 | Live 保持锁定 |
| 注入防护 | 新闻/网页视为不可信内容；Prompt Injection 测试通过 | 修复后再继续 |
| 交易所 API | 每家 SG/MY 资格、权限、限频、WS 实测通过；不支持的标 `UNSUPPORTED` | 不启用该交易所 |
| 一键脚本 | `install/start/stop/update/uninstall.bat` 在目标 Windows 全链路通过；更新前备份 | 不得宣称可一键安装 |
| 安装包 | GitHub Releases 产物含版本号、SHA256、更新日志；无密钥/模型内嵌 | 不得发布 |
| Live 默认锁定 | 用户显式授权才开启；Kill Switch 实测；止损不等待投票 | 保持锁定 |
| 风险披露 | GUI/文档明示「止损不保证成交价，极端行情可能超额亏损」「不承诺盈利」 | 不得上线 |
| 许可证复核 | GPL/AGPL/TSL/RSAL 与模型许可证由 legal-advisor 给出可用结论 | 相关组件禁用 |

---

## 5. 未验证事项总清单（禁止当作已完成）

1. 目标电脑硬件规格与模型运行性能（RAM/VRAM/延迟）。
2. 所有交易所与辅助数据源在 SG/MY 的合法性、可达性、API 权限。
3. Ollama 上 5 个模型各自的许可证（Ollama 本身 MIT 不代表模型 MIT）。
4. TA-Lib 底层 C 库的再分发条款；CCXT 是否覆盖小众交易所。
5. Langfuse / MLflow / Grafana / Prometheus 在 16GB 机器上的资源开销。
6. API 实际单价与 S$0.10/会议目标的可行性（Phase 3 实测）。
7. GitHub Actions 首次推送后的实际结果、仓库 Private 设置。
