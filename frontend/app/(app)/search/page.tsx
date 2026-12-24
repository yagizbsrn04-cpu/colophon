import { getTranslations } from "next-intl/server";
import { PageHeader } from "@/components/shell/app-shell";
import { NotConnectedState } from "@/components/ui/states";
import { getViewer } from "@/lib/session";
import { SearchScreen } from "./screen";
export default async function Page() {
  const viewer = await getViewer();
  if (viewer.kind === "signed-in") return viewer.org ? <SearchScreen key={viewer.org.id} org={viewer.org} /> : null;
  const t = await getTranslations();
  return <><PageHeader title={t("nav.find")} /><NotConnectedState title={t("common.notConnectedTitle")} body={t("common.needsServer")} /></>;
}
