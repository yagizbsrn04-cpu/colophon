"use client";
import { Check, Copy, ExternalLink } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { PageHeader } from "@/components/shell/app-shell";
import { Button } from "@/components/ui/button";
import { TextField } from "@/components/ui/field";
import { Sheet } from "@/components/ui/overlay";
import { NoAccessState } from "@/components/ui/states";
import { api, type Schemas } from "@/lib/api";
import { useLocalTime } from "@/lib/use-local-time";
import { useFileProblem, useProblem } from "@/lib/use-problem";
import { useResource } from "@/lib/use-resource";
import { Confirm, isAdmin, Loaded, useChange, type SettingsProps } from "../settings/shared";

type Org = Pick<SettingsProps, "org">;
type Data = Schemas["ConnectorsOut"];
type Connector = Schemas["ConnectorOut"];
const RESULTS = { connected: "connected", declined: "declined", invalid: "invalid" } as const;
/** The pages of Google's console, in the order of the steps. */
const CONSOLE = ["projectcreate", "apis/library/drive.googleapis.com", "auth/overview", "auth/audience", "auth/clients"].map((p) => `https://console.cloud.google.com/${p}`);
const busy = (c: Connector) => c.syncing || c.status === "connecting" || c.status === "removing";

export function IntegrationsScreen({ org }: Org) {
  const t = useTranslations();
  return <><PageHeader title={t("nav.integrations")} />{isAdmin(org) ? <Google org={org} /> : <NoAccessState title={t("states.noAccessTitle")} body={t("integrations.adminOnly")} />}</>;
}
function Google({ org }: Org) {
  const t = useTranslations("integrations"), path = `/orgs/${org.id}/connectors`, all = useResource<Data>(path), { data, reload } = all, [result] = useState(useSearchParams().get("result")), said = result && result in RESULTS ? RESULTS[result as keyof typeof RESULTS] : null, working = data?.connectors.some(busy);
  useEffect(() => { if (result) window.history.replaceState(null, "", "/integrations"); }, [result]);
  useEffect(() => { const timer = setInterval(reload, working ? 2000 : 15_000); return () => clearInterval(timer); }, [working, reload]);
  return (
    <div className="px-5 py-8 md:px-10"><div className="mx-auto grid max-w-[46rem] gap-10">
      <header><h2 className="text-28">Google Drive</h2><p className="mt-3 text-16 text-muted">{t("intro")}</p></header>
      {said ? <p role="status" className={`border-s-2 ps-3 ${said === "connected" ? "border-supported" : "border-partial"}`}>{t(said)}</p> : null}
      <Loaded from={all}>{(d) => (d.available ? <>
        {d.connectors.length ? <section><h3 className="border-b border-line pb-3 text-16">{t("list")}</h3><ul className="divide-y divide-line">{d.connectors.map((c) => <Row key={c.id} org={org} c={c} reload={reload} />)}</ul></section> : null}
        {d.client_id ? <Connect path={path} /> : null}
        <Access key={d.client_id} data={d} path={path} reload={reload} />
      </> : <p className="border-s-2 border-partial ps-3">{t("noKey")}</p>)}</Loaded>
    </div></div>
  );
}
function Connect({ path }: { path: string }) {
  const t = useTranslations("integrations"), explain = useProblem(), [folder, setFolder] = useState(""), [failure, setFailure] = useState<string>(), [wait, setWait] = useState(false);
  const go = () => { if (!folder.trim() || wait) return; setWait(true); setFailure(undefined); api<Schemas["ConsentOut"]>("POST", path, { folder: folder.trim() }).then((r) => window.location.assign(r.url), (e: unknown) => { setFailure(explain(e)); setWait(false); }); };
  return (
    <form onSubmit={(e) => { e.preventDefault(); go(); }} className="grid gap-4">
      <TextField label={t("folder")} hint={t("folderHint")} error={failure} value={folder} maxLength={500} dir="ltr" placeholder="https://drive.google.com/drive/folders/…" onChange={(e) => setFolder(e.target.value)} />
      <div className="flex flex-wrap items-center gap-x-4 gap-y-3"><Button type="submit" variant="primary" disabled={!folder.trim() || wait}>{t("connect")}</Button><p className="min-w-0 flex-1 basis-60 text-13 text-muted">{t("warning")}</p></div>
      <p className="text-13 text-muted">{t("rights")}</p>
    </form>
  );
}
/** Access data of the organization's own Google project. Open until it is stored, then behind a button. */
function Access({ data, path, reload }: { data: Data; path: string; reload: () => void }) {
  const t = useTranslations("integrations"), explain = useProblem(), members = useTranslations("members"), [open, setOpen] = useState(!data.client_id), [id, setId] = useState(data.client_id ?? ""), [secret, setSecret] = useState(""), [failure, setFailure] = useState<string>(), [copied, setCopied] = useState(false);
  if (!open) return <div><Button variant="quiet" className="-ms-2.5" onClick={() => setOpen(true)}>{t("change")}</Button></div>;
  const save = () => { setFailure(undefined); api("PUT", `${path}/google/app`, { client_id: id.trim(), client_secret: secret.trim() }).then(() => { setSecret(""); setOpen(false); reload(); }, (e: unknown) => setFailure(explain(e))); };
  return (
    <section><h3 className="border-b border-line pb-3 text-16">{t("setup")}</h3>
      <ol className="mt-4 grid list-decimal gap-3 ps-5 marker:text-muted">{(["s1", "s2", "s3", "s4", "s5"] as const).map((s, i) => (
        <li key={s} className="ps-1">{t(s)} <a href={CONSOLE[i]} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-accent underline underline-offset-4"><bdi>console.cloud.google.com</bdi><ExternalLink size={12} aria-hidden /></a>
          {s === "s5" ? <div className="mt-2 flex flex-wrap items-center gap-2"><span className="sr-only">{t("redirect")}</span><code dir="ltr" className="min-w-0 rounded-control bg-raised px-2 py-1 font-mono text-13 break-all select-all">{data.redirect_uri}</code><Button variant="quiet" onClick={() => void navigator.clipboard.writeText(data.redirect_uri).then(() => setCopied(true), () => {})}>{copied ? <Check size={14} aria-hidden /> : <Copy size={14} aria-hidden />}{copied ? members("copied") : members("copy")}</Button></div> : null}</li>))}
        <li className="ps-1">{t("s6")}</li></ol>
      <form onSubmit={(e) => { e.preventDefault(); save(); }} className="mt-6 grid gap-4">
        <TextField label={t("clientId")} value={id} dir="ltr" autoComplete="off" placeholder="….apps.googleusercontent.com" onChange={(e) => setId(e.target.value)} />
        <TextField label={t("clientSecret")} hint={t("secretNote")} value={secret} type="password" dir="ltr" autoComplete="new-password" onChange={(e) => setSecret(e.target.value)} />
        {failure ? <p role="alert" className="border-s-2 border-unsupported ps-3">{failure}</p> : null}
        <div><Button type="submit" variant={data.client_id ? "secondary" : "primary"} disabled={!id.trim() || secret.trim().length < 10}>{t("save")}</Button></div>
      </form></section>
  );
}
function Row({ org, c, reload }: Org & { c: Connector; reload: () => void }) {
  const t = useTranslations(), when = useLocalTime(), explain = useProblem(), path = `/orgs/${org.id}/connectors/${c.id}`, change = useChange(reload), [asking, setAsking] = useState(false), [problems, setProblems] = useState(false), [failure, setFailure] = useState<string | null>(null);
  const again = () => { api<Schemas["ConsentOut"]>("POST", `${path}/reconnect`).then((r) => window.location.assign(r.url), (e: unknown) => setFailure(explain(e))); };
  const state = c.status === "waiting" || c.status === "reconnect" ? t("integrations.status.waiting") : c.syncing ? t("integrations.syncing") : t(`integrations.status.${c.status}`), name = c.folder_name ?? "Google Drive";
  const errors = ["consent", "scope", "app", "api_disabled", "folder", "too_many", "key"] as const, error = errors.find((e) => e === c.error);
  return (
    <li className="grid gap-3 py-5">
      <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1"><h4 className="min-w-0 font-medium wrap-anywhere">{c.kb_id ? <Link href={`/knowledge?kb=${c.kb_id}`} className="underline-offset-4 hover:underline"><bdi>{name}</bdi></Link> : <bdi>{name}</bdi>}</h4>
        <p role="status" className="flex items-center gap-2 text-13"><span aria-hidden className={`size-2 rounded-full ${busy(c) ? "animate-pulse bg-accent motion-reduce:animate-none" : c.status === "active" ? "bg-supported" : "bg-partial"}`} />{state}</p></div>
      <p className="flex flex-wrap gap-x-4 gap-y-1 text-13 text-muted">{c.account ? <span className="wrap-anywhere">{t("integrations.account", { account: c.account })}</span> : null}{c.last_synced_at ? <><span>{t("integrations.files", { count: c.files })}</span><span>{t("integrations.last", { time: when(c.last_synced_at) })}</span></> : null}</p>
      {error ? <p className="border-s-2 border-partial ps-3">{t(`integrations.error.${error}`)}</p> : null}{failure ? <p role="alert" className="border-s-2 border-unsupported ps-3">{failure}</p> : null}
      <div className="flex flex-wrap gap-2">
        {c.status === "active" || c.status === "failed" ? <Button disabled={busy(c)} onClick={() => change(() => api("POST", `${path}/sync`))}>{t("integrations.syncNow")}</Button> : null}
        {c.mine && ["waiting", "reconnect", "failed"].includes(c.status) ? <Button variant="primary" onClick={again}>{t("integrations.reconnect")}</Button> : null}
        {c.problems && c.mine ? <Button variant="quiet" onClick={() => setProblems(true)}>{t("integrations.problems", { count: c.problems })}</Button> : null}
        {c.status === "removing" ? null : <Button variant="quiet" onClick={() => setAsking(true)}>{t("integrations.remove")}</Button>}</div>
      {asking ? <Confirm title={`${t("integrations.remove")}: ${name}`} body={t("integrations.removeBody")} action={t("integrations.remove")} onConfirm={() => change(() => api("DELETE", path))} onClose={() => setAsking(false)} /> : null}
      <Sheet open={problems} onOpenChange={setProblems} title={t("integrations.problemsTitle")}>{problems ? <Problems path={path} /> : null}</Sheet>
    </li>
  );
}
function Problems({ path }: { path: string }) {
  const t = useTranslations(), explain = useFileProblem(), all = useResource<Schemas["ProblemOut"][]>(`${path}/problems`), own = ["type", "download", "too_large"] as const;
  const reason = (r: string) => { const key = own.find((o) => o === r); return key ? t(`integrations.reason.${key}`) : (explain(r) ?? t("knowledge.failed")); };
  return <Loaded from={all}>{(rows) => <ul className="divide-y divide-line">{rows.map((p, i) => <li key={i} className="px-5 py-3"><bdi className="block wrap-anywhere">{p.name}</bdi><span className="text-13 text-muted">{reason(p.reason)}</span></li>)}</ul>}</Loaded>;
}
