// Settings（§13 #15）。主题/语言切换真实可用；安全区仅展示约束，不提供假解锁控件。

import { PageShell } from "@/components/PageShell";
import { SettingsPanel } from "@/components/SettingsPanel";

export default function SettingsPage() {
  return (
    <PageShell slug="settings">
      <SettingsPanel />
    </PageShell>
  );
}
