// AI Debate and Voting（§13 #5）。
// records 传空数组：无辩论记录显示 NO DATA，绝不硬编码 5/5 同意、投票或审批结果。

import { DebateBoard } from "@/components/DebateBoard";
import { PageShell } from "@/components/PageShell";

export default function DebatePage() {
  return (
    <PageShell slug="debate">
      <DebateBoard records={[]} />
    </PageShell>
  );
}
