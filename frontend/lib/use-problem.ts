"use client";
import { useTranslations } from "next-intl";
import { useCallback } from "react";
import { ApiError } from "./api";

const FILE = {
  file_type: "file_type", file_name: "file_type", file_mismatch: "file_mismatch", file_damaged: "damaged", file_protected: "protected", file_unsafe: "unsafe", file_empty: "empty",
  content_too_large: "too_large", duplicate_file: "duplicate", damaged: "damaged", protected: "protected", no_text: "no_text", too_long: "too_long", too_complex: "too_complex", internal: "internal",
} as const;
/** Explains why a file was refused or could not be read. */
export function useFileProblem() {
  const t = useTranslations("file");
  return useCallback((code: string) => { const key = FILE[code as keyof typeof FILE]; return key ? t(key) : null; }, [t]);
}
const KNOWN = {
  unavailable: "unavailable", forbidden: "forbidden", wrong_origin: "forbidden", sign_up_closed: "forbidden", last_owner: "lastOwner", email_taken: "emailTaken",
  weak_password: "weak", wrong_credentials: "wrong", already_member: "member", conflict: "conflict", invitation_invalid: "invitation",
} as const;
/** Turns a failure into a sentence for the person. */
export function useProblem() {
  const t = useTranslations("problem"), kb = useTranslations("kb"), workspace = useTranslations("workspace"), evaluation = useTranslations("evaluation"), integrations = useTranslations("integrations"), file = useFileProblem();
  return useCallback((e: unknown) => {
    if (!(e instanceof ApiError)) return t("failed");
    if (e.code === "too_many_requests") return t("tooMany", { minutes: Math.max(1, Math.ceil(e.retryAfter / 60)) });
    if (e.code === "model_unavailable") return workspace("away");
    if (e.code === "folder_address") return integrations("badFolder");
    if (e.code === "connected") return integrations("managed");
    if (e.code === "secrets_unavailable") return integrations("noKey");
    if (e.code === "already_running") return evaluation("running");
    if (e.code === "too_many_questions") return evaluation("tooMany");
    if (e.code === "not_empty") return kb("notEmpty");
    return file(e.code) ?? t(KNOWN[e.code as keyof typeof KNOWN] ?? "failed");
  }, [t, kb, workspace, evaluation, integrations, file]);
}
