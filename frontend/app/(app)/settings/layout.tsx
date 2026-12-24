import { getTranslations } from "next-intl/server";
import type { ReactNode } from "react";
import { PageHeader } from "@/components/shell/app-shell";
import { NotConnectedState } from "@/components/ui/states";
import { getViewer } from "@/lib/session";
import { SettingsNavigation } from "./navigation";
export default async function SettingsLayout({ children }: { children: ReactNode }) {
  const t = await getTranslations(), viewer = await getViewer(), admin = viewer.kind === "signed-in" && (viewer.org?.role === "owner" || viewer.org?.role === "admin");
  return (
    <><PageHeader title={t("nav.settings")} />
      {viewer.kind !== "signed-in" ? <NotConnectedState title={t("common.notConnectedTitle")} body={t("common.needsServer")} />
        : <div className="grid flex-1 content-start gap-x-12 px-5 py-6 md:px-10 xl:grid-cols-[12rem_minmax(0,1fr)]"><SettingsNavigation admin={admin} /><div className="min-w-0 max-w-[52rem] pt-6 xl:pt-1">{children}</div></div>}</>
  );
}
