// Overview Dashboard — Phase 1 骨架占位页。
// 禁止在此页写入任何价格、收益率、AI 投票或成交记录等虚构数据。
// 下方模块清单仅描述路线图状态（来自 MASTER_PROMPT.md），不代表功能已实现。
// 专业 K 线后续使用 tradingview/lightweight-charts（Apache-2.0）；
// Wickline 是 Electron + 静态 JS 应用，无 React 组件/npm SDK，不作为前端框架接入。

type ModuleStatus = "骨架占位" | "未实现";

type PlannedModule = {
  name: string;
  targetPhase: string;
  status: ModuleStatus;
};

const plannedModules: PlannedModule[] = [
  { name: "Overview Dashboard", targetPhase: "Phase 1", status: "骨架占位" },
  { name: "Live Market", targetPhase: "Phase 1+", status: "未实现" },
  { name: "Professional Trading Chart", targetPhase: "Phase 1+", status: "未实现" },
  { name: "Data Center", targetPhase: "Phase 1+", status: "未实现" },
  { name: "System Health", targetPhase: "Phase 1（后端 /health）", status: "未实现" },
  { name: "AI Research Room", targetPhase: "Phase 2", status: "未实现" },
  { name: "AI Debate and Voting", targetPhase: "Phase 2-3", status: "未实现" },
  { name: "AI Cost Management", targetPhase: "Phase 3", status: "未实现" },
  { name: "Strategy Management", targetPhase: "Phase 4", status: "未实现" },
  { name: "Demo Trading", targetPhase: "Phase 4", status: "未实现" },
  { name: "Risk Management", targetPhase: "Phase 4", status: "未实现" },
  { name: "Portfolio", targetPhase: "Phase 4", status: "未实现" },
  { name: "Backtesting", targetPhase: "Phase 5", status: "未实现" },
  { name: "Live Trading（默认锁定）", targetPhase: "Phase 6", status: "未实现" },
  { name: "Settings", targetPhase: "Phase 6", status: "未实现" },
];

export default function Home() {
  return (
    <main className="mx-auto flex min-h-screen max-w-6xl flex-col gap-8 px-6 py-10">
      <header className="space-y-3 border-b pb-6">
        <p className="text-xs font-medium uppercase tracking-widest text-muted-foreground">
          Phase 1 · Skeleton
        </p>
        <h1 className="text-3xl font-semibold tracking-tight">Overview Dashboard</h1>
        <p className="max-w-3xl text-sm leading-relaxed text-muted-foreground">
          Nightbrew AI Trading Terminal 的导航与布局占位页。当前仓库仅包含 Phase 1
          骨架：后端提供真实的健康检查与阶段状态，前端尚未接入任何数据源。
          本页不显示价格、盈亏、AI 投票或成交记录。
        </p>
      </header>

      <section
        aria-labelledby="data-status-heading"
        className="rounded-lg border bg-card p-6 text-card-foreground"
      >
        <h2 id="data-status-heading" className="text-lg font-medium">
          数据状态
        </h2>
        <p className="mt-2 text-sm text-muted-foreground">
          未接入真实数据源 —— 当前无行情可显示。按项目要求，禁止用虚构数据占位。
        </p>
      </section>

      <section aria-labelledby="modules-heading">
        <h2 id="modules-heading" className="text-lg font-medium">
          计划模块（路线图状态）
        </h2>
        <ul className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {plannedModules.map((module) => (
            <li key={module.name} className="rounded-lg border p-4">
              <p className="text-sm font-medium">{module.name}</p>
              <p className="mt-1 text-xs text-muted-foreground">目标：{module.targetPhase}</p>
              <p className="mt-3 inline-flex rounded-md bg-muted px-2 py-1 text-xs text-muted-foreground">
                {module.status}
              </p>
            </li>
          ))}
        </ul>
      </section>

      <footer className="mt-auto border-t pt-6 text-xs leading-relaxed text-muted-foreground">
        资本保全优先 · 不承诺任何盈利 · Live 真实资金交易默认锁定，须用户明确授权。
      </footer>
    </main>
  );
}
