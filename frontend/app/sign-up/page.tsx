import { redirect } from "next/navigation";
import { getTranslations } from "next-intl/server";
import { AuthLayout } from "@/components/auth/layout";
import { getViewer } from "@/lib/session";
import { SignUpForm } from "./form";
export default async function Page() {
  const t = await getTranslations("auth"), viewer = await getViewer();
  if (viewer.kind === "signed-in") redirect("/home");
  if (viewer.kind === "preview" || viewer.kind === "unconnected") redirect("/sign-in");
  return <AuthLayout title={t("signUp")}><SignUpForm /></AuthLayout>;
}
