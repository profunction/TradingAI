"use client";

// MASTER_PROMPT §13 Trading Signal Card：全部字段来自 props，无信号时只显示 EMPTY。
// 禁止填入任何示例价格、收益或审批结果。

import { EmptyState } from "./EmptyState";
import { useI18n } from "@/lib/i18n";
import type { TradingSignal } from "@/lib/types";

interface Field {
  labelKey: string;
  value: string;
  emphasis?: boolean;
}

function asText(value: string | number | null, fallback: string): string {
  return value === null ? fallback : String(value);
}

export function TradingSignalCard({ signal }: { signal: TradingSignal | null }) {
  const { t } = useI18n();
  const na = t("signal.na");

  if (signal === null) {
    return (
      <section className="space-y-3" aria-label={t("signal.title")}>
        <h2 className="text-sm font-medium">{t("signal.title")}</h2>
        <EmptyState variant="empty" note={t("signal.empty")} />
      </section>
    );
  }

  const fields: Field[] = [
    { labelKey: "signal.pair", value: asText(signal.pair, na), emphasis: true },
    { labelKey: "signal.exchange", value: asText(signal.exchange, na) },
    { labelKey: "signal.market", value: asText(signal.market, na) },
    { labelKey: "signal.aiMode", value: asText(signal.aiMode, na) },
    { labelKey: "signal.strategy", value: asText(signal.strategy, na) },
    { labelKey: "signal.entry", value: asText(signal.entryPrice, na) },
    {
      labelKey: "signal.entryZone",
      value: signal.entryZone ? signal.entryZone.join(" – ") : na,
    },
    { labelKey: "signal.stopLoss", value: asText(signal.stopLoss, na) },
    { labelKey: "signal.takeProfit", value: asText(signal.takeProfit, na) },
    { labelKey: "signal.positionSize", value: asText(signal.positionSize, na) },
    { labelKey: "signal.expectedNetReturn", value: asText(signal.expectedNetReturn, na) },
    { labelKey: "signal.fees", value: asText(signal.fees, na) },
    { labelKey: "signal.riskReward", value: asText(signal.riskReward, na) },
    {
      labelKey: "signal.aiApproval",
      value: asText(signal.aiApproval, t("signal.pending")),
    },
    {
      labelKey: "signal.riskApproval",
      value: asText(signal.riskApproval, t("signal.pending")),
    },
    { labelKey: "signal.signalExpiry", value: asText(signal.signalExpiry, na) },
    { labelKey: "signal.dataTimestamp", value: asText(signal.dataTimestamp, na) },
    { labelKey: "signal.explanation", value: asText(signal.explanation, na) },
  ];

  return (
    <section className="space-y-3" aria-label={t("signal.title")}>
      <h2 className="text-sm font-medium">{t("signal.title")}</h2>
      <div className="overflow-hidden rounded-lg border bg-card">
        <dl className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3">
          {fields.map((field) => (
            <div key={field.labelKey} className="border-b border-r px-4 py-3 last:border-b-0">
              <dt className="text-[11px] uppercase tracking-wider text-muted-foreground">
                {t(field.labelKey)}
              </dt>
              <dd
                className={
                  field.emphasis
                    ? "mt-1 break-words text-sm font-semibold"
                    : "mt-1 break-words font-mono text-xs"
                }
              >
                {field.value}
              </dd>
            </div>
          ))}
        </dl>
      </div>
    </section>
  );
}
