"use client";
import { Check, Copy } from "lucide-react";
import { useTranslations } from "next-intl";
import { useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/overlay";
import { useToast } from "@/components/ui/providers";
import { ErrorState, SkeletonRows } from "@/components/ui/states";
import type { Schemas } from "@/lib/api";
import { useProblem } from "@/lib/use-problem";
import type { Resource } from "@/lib/use-resource";

export type SettingsProps = { me: Schemas["Me"]; org: Schemas["OrganizationOut"] };
export const isAdmin = (org: SettingsProps["org"]) => org.role === "owner" || org.role === "admin";
export const row = "flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-line py-3";

export function SettingsSection({ title, action, children }: { title: string; action?: ReactNode; children: ReactNode }) {
  return <section className="mb-12"><div className="mb-3 flex min-h-8 flex-wrap items-center justify-between gap-3"><h2 className="text-16">{title}</h2>{action}</div>{children}</section>;
}
export function Loaded<T>({ from, header, children }: { from: Resource<T>; header?: ReactNode; children: (data: T) => ReactNode }) {
  const t = useTranslations("states"), explain = useProblem();
  if (from.data !== null) return children(from.data);
  return <>{header}{from.error ? <ErrorState title={t("errorTitle")} body={explain(from.error)} action={<Button onClick={from.reload}>{t("retry")}</Button>} /> : <SkeletonRows rows={3} label={t("loading")} />}</>;
}
/** Runs a change, says that it worked or why not, and refreshes. */
export function useChange(after: () => void) {
  const toast = useToast(), t = useTranslations("common"), explain = useProblem();
  return (change: () => Promise<unknown>) => void change().then(() => { toast(t("saved")); after(); }, (e: unknown) => { toast(explain(e)); after(); });
}
/** Shows a secret that will not be shown again. */
export function SecretOnce({ note, value, onClose }: { note: string; value: string; onClose: () => void }) {
  const t = useTranslations("members"), common = useTranslations("common"), [copied, setCopied] = useState(false);
  return (
    <div role="status" className="mb-6 grid gap-3 border-s-2 border-accent bg-surface p-4">
      <p>{note}</p><code dir="ltr" className="block font-mono text-13 break-all select-all">{value}</code>
      <div className="flex gap-2"><Button onClick={() => void navigator.clipboard.writeText(value).then(() => setCopied(true), () => {})}>{copied ? <Check size={14} /> : <Copy size={14} />}{copied ? t("copied") : t("copy")}</Button><Button variant="quiet" onClick={onClose}>{common("close")}</Button></div>
    </div>
  );
}
export function Confirm({ title, body, action, onConfirm, onClose }: { title: string; body: string; action: string; onConfirm: () => void; onClose: () => void }) {
  const t = useTranslations("common");
  return <Dialog open onOpenChange={(o) => { if (!o) onClose(); }} title={title} description={body}><div className="flex flex-wrap justify-end gap-2"><Button variant="quiet" onClick={onClose}>{t("cancel")}</Button><Button variant="danger" onClick={() => { onConfirm(); onClose(); }}>{action}</Button></div></Dialog>;
}
