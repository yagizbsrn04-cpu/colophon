"use client";
import { useTranslations } from "next-intl";
import type { Check } from "../ui/form";
/** Checks named fields. The API repeats them; this only answers faster. */
export function useChecks() {
  const t = useTranslations("auth");
  const rules: Record<string, (v: string) => string | false> = {
    email: (v) => !/^\S+@\S+\.\S+$/.test(v) && t("emailError"), password: (v) => !v && t("passwordError"), new: (v) => v.length < 12 && t("passwordRule"),
    name: (v) => !v.trim() && t("nameError"), organization: (v) => !v.trim() && t("organizationError"), current: (v) => !v && t("passwordError"),
  };
  return (...fields: string[]): Check => (data) => Object.fromEntries(fields.flatMap((f) => { const e = rules[f]?.(data[f] ?? ""); return e ? [[f, e]] : []; }));
}
