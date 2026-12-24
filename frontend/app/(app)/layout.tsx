import { redirect } from "next/navigation";
import { getTranslations } from "next-intl/server";
import type { ReactNode } from "react";
import { AppShell } from "@/components/shell/app-shell";
import { CreateOrganization } from "@/components/shell/create-organization";
import { ErrorState } from "@/components/ui/states";
import { getLook } from "@/lib/look";
import { getViewer } from "@/lib/session";
export default async function AppLayout({ children }: { children: ReactNode }) {
  const { theme } = await getLook(), viewer = await getViewer(), t = await getTranslations();
  if (viewer.kind === "signed-out") redirect("/sign-in");
  const account = viewer.kind === "signed-in" ? { me: viewer.me, org: viewer.org } : null;
  return (
    <AppShell theme={theme} preview={viewer.kind === "preview"} account={account}>
      {viewer.kind === "unavailable" ? <ErrorState title={t("states.errorTitle")} body={t("problem.unavailable")} /> : account && !account.org ? <CreateOrganization /> : children}
    </AppShell>
  );
}
