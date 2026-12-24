"use client";
import { useTranslations } from "next-intl";
import { Button } from "@/components/ui/button";
import { ErrorState } from "@/components/ui/states";
export default function AppError({ reset, error }: { reset: () => void; error: Error & { digest?: string } }) {
  const t = useTranslations("states");
  return <ErrorState title={t("errorTitle")} body={error.digest ? `${t("errorBody")} (${error.digest})` : t("errorBody")} action={<Button onClick={reset}>{t("retry")}</Button>} />;
}
