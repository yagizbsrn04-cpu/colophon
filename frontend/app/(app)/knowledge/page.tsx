import { getLocale, getTranslations } from "next-intl/server";
import { PageHeader } from "@/components/shell/app-shell";
import { NotConnectedState } from "@/components/ui/states";
import type { Locale } from "@/lib/locales";
import { getViewer } from "@/lib/session";
import { SampleDocuments } from "./sample";
import { Knowledge } from "./screen";
export default async function Page() {
  const viewer = await getViewer();
  if (viewer.kind === "signed-in") return viewer.org ? <Knowledge key={viewer.org.id} me={viewer.me} org={viewer.org} /> : null;
  if (viewer.kind === "preview") {
    const { getSamples } = await import("@/samples");
    return <SampleDocuments documents={(await getSamples((await getLocale()) as Locale)).documents} />;
  }
  const t = await getTranslations();
  return <><PageHeader title={t("nav.knowledge")} /><NotConnectedState title={t("common.notConnectedTitle")} body={t("common.needsServer")} /></>;
}
