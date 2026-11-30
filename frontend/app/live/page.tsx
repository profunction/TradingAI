// Live Trading（§13 #8）。默认 LOCKED，不提供任何「解锁」假控件，也不读取/展示密钥。

import { InfoPanel } from "@/components/InfoPanel";
import { PageShell } from "@/components/PageShell";

export default function LivePage() {
  return (
    <PageShell slug="live">
      <InfoPanel
        titleKey="settings.security"
        itemKeys={["settings.liveLocked", "settings.keyTitle", "feat.killSwitch"]}
        noteKey="settings.keyBody"
        locked
      />
    </PageShell>
  );
}
