// 15 个主页面的路由与文案键（MASTER_PROMPT §13 Main Pages）。

export interface NavItem {
  slug: string;
  href: string;
  labelKey: string;
}

export const NAV_ITEMS: NavItem[] = [
  { slug: "overview", href: "/", labelKey: "nav.overview" },
  { slug: "market", href: "/market", labelKey: "nav.market" },
  { slug: "chart", href: "/chart", labelKey: "nav.chart" },
  { slug: "research", href: "/research", labelKey: "nav.research" },
  { slug: "debate", href: "/debate", labelKey: "nav.debate" },
  { slug: "strategies", href: "/strategies", labelKey: "nav.strategies" },
  { slug: "demo", href: "/demo", labelKey: "nav.demo" },
  { slug: "live", href: "/live", labelKey: "nav.live" },
  { slug: "risk", href: "/risk", labelKey: "nav.risk" },
  { slug: "data", href: "/data", labelKey: "nav.data" },
  { slug: "backtest", href: "/backtest", labelKey: "nav.backtest" },
  { slug: "portfolio", href: "/portfolio", labelKey: "nav.portfolio" },
  { slug: "cost", href: "/cost", labelKey: "nav.cost" },
  { slug: "health", href: "/health", labelKey: "nav.health" },
  { slug: "settings", href: "/settings", labelKey: "nav.settings" },
];

/** 每页展示的规划能力文案键；只是路线图状态，不代表已实现。 */
export const PAGE_FEATURES: Record<string, string[]> = {
  overview: ["feat.signals", "feat.dataQuality", "feat.systemHealth"],
  market: ["feat.sources", "feat.dataQuality", "feat.alerts"],
  chart: ["feat.candles", "feat.timeframes", "feat.indicators", "feat.levels"],
  research: ["feat.agents", "feat.researchStages", "feat.evidence", "feat.debate"],
  debate: ["feat.voting", "feat.debate", "feat.evidence"],
  strategies: ["feat.orders", "feat.riskLimits", "feat.opa"],
  demo: ["feat.demoAccount", "feat.orders"],
  live: ["feat.liveAccount", "feat.killSwitch", "feat.riskLimits"],
  risk: ["feat.riskLimits", "feat.killSwitch", "feat.opa"],
  data: ["feat.sources", "feat.dataQuality", "feat.alerts"],
  backtest: ["feat.backtest", "feat.portfolio"],
  portfolio: ["feat.portfolio", "feat.equity"],
  cost: ["feat.budget", "feat.cost"],
  health: ["feat.systemHealth", "feat.alerts"],
  settings: ["feat.settings", "feat.liveAccount"],
};
