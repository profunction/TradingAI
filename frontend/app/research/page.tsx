// AI Research Room（§13 #4）。
// agents 传空数组：无会话数据则显示 UNVERIFIED，不硬编码任何 Agent 状态或分析结论。

import { PageShell } from "@/components/PageShell";
import { ResearchBoard } from "@/components/ResearchBoard";

export default function ResearchPage() {
  return (
    <PageShell slug="research">
      <ResearchBoard agents={[]} />
    </PageShell>
  );
}
