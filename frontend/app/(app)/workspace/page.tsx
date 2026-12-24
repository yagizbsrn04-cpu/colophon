import { getLocale, getTranslations } from "next-intl/server";
import { PageHeader } from "@/components/shell/app-shell";
import { NotConnectedState } from "@/components/ui/states";
import type { Locale } from "@/lib/locales";
import { getViewer } from "@/lib/session";
import { SampleWorkspace } from "./sample";
import { Workspace } from "./screen";
export default async function Page() {
  const viewer = await getViewer();
  if (viewer.kind === "signed-in") return viewer.org ? <Workspace key={viewer.org.id} org={viewer.org} /> : null;
  if (viewer.kind === "preview") {
    const { getSamples } = await import("@/samples");
    return <SampleWorkspace answer={(await getSamples((await getLocale()) as Locale)).answer} />;
  }
  const t = await getTranslations();
  return <><PageHeader title={t("nav.workspace")} /><NotConnectedState title={t("common.notConnectedTitle")} body={t("common.needsServer")} /></>;
}
