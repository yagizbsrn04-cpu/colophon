import { redirect } from "next/navigation";
import { getViewer } from "@/lib/session";
import { getTranslations } from "next-intl/server";
import { AuthLayout } from "@/components/auth/layout";
import { Invitation } from "./invitation";
export default async function Page() {
  const t = await getTranslations("auth"), viewer = await getViewer();
  if (viewer.kind === "preview" || viewer.kind === "unconnected") redirect("/sign-in");
  return <AuthLayout title={t("accept")}><Invitation signedInAs={viewer.kind === "signed-in" ? viewer.me.email : null} /></AuthLayout>;
}
