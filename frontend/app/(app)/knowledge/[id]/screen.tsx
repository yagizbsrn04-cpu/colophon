"use client";
import { ArrowLeft, Download, Ellipsis, Lock } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useFormatter, useLocale, useTranslations } from "next-intl";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { PageHeader } from "@/components/shell/app-shell";
import { Button, IconButton } from "@/components/ui/button";
import { buttonClass } from "@/components/ui/button-class";
import { Progress, StatusLabel } from "@/components/ui/data";
import { Menu } from "@/components/ui/overlay";
import { api, type Schemas } from "@/lib/api";
import { joinFacts } from "@/lib/locales";
import { FILE_TYPES } from "@/lib/product";
import { upload } from "@/lib/upload";
import { useLocalTime } from "@/lib/use-local-time";
import { useFileProblem, useProblem } from "@/lib/use-problem";
import { useResource } from "@/lib/use-resource";
import { Loaded, useChange, type SettingsProps } from "../../settings/shared";
import { stateOf, useDocumentActions, type Doc } from "../actions";

export function DocumentScreen({ id, org }: SettingsProps & { id: string }) {
  const document = useResource<Doc>(`/orgs/${org.id}/documents/${id}`), { data, reload } = document, working = !!data && stateOf(data) === "processing";
  useEffect(() => { if (!working) return; const timer = setInterval(reload, 2000); return () => clearInterval(timer); }, [working, reload]);
  return <Loaded from={document}>{(d) => <Opened org={org} d={d} reload={reload} />}</Loaded>;
}
function Opened({ org, d, reload }: Pick<SettingsProps, "org"> & { d: Doc; reload: () => void }) {
  const t = useTranslations(), router = useRouter(), locale = useLocale(), f = useFormatter(), when = useLocalTime(), explainFile = useFileProblem(), address = useSearchParams().toString();
  const languages = useMemo(() => new Intl.DisplayNames([locale], { type: "language" }), [locale]), list = `/knowledge?${new URLSearchParams({ kb: d.kb_id, ...(d.folder_id ? { folder: d.folder_id } : {}) }).toString()}`;
  const actions = useDocumentActions(org, reload, () => router.replace(list)), state = stateOf(d), mb = d.size >= 1_000_000;
  const facts: [string, ReactNode][] = [
    [t("knowledge.status"), <StatusLabel key="s" status={state}>{t(`knowledge.${state}`)}</StatusLabel>],
    ...(d.language ? [[t("knowledge.language"), languages.of(d.language)] as [string, ReactNode]] : []),
    ...(d.restricted ? [[t("knowledge.access"), <span key="a" className="inline-flex items-center gap-1.5"><Lock size={13} aria-hidden className="text-muted" />{t("knowledge.restricted")}</span>] as [string, ReactNode]] : []),
    [t("doc.added"), when(d.created_at)], [t("doc.size"), <span key="z">{f.number(d.size / (mb ? 1e6 : 1e3), { style: "unit", unit: mb ? "megabyte" : "kilobyte", maximumFractionDigits: mb ? 1 : 0, minimumSignificantDigits: 1, maximumSignificantDigits: 3 })}</span>],
    ...(d.tags.length ? [[t("doc.tags"), <bdi key="t">{joinFacts(locale, d.tags)}</bdi>] as [string, ReactNode]] : []),
  ];
  return (
    <>
      <PageHeader title={d.title}><Link href={list} className={buttonClass("quiet")}><ArrowLeft size={14} aria-hidden className="rtl:rotate-180" />{t("doc.back")}</Link>{d.can_write ? <Menu trigger={<IconButton label={t("common.actions", { name: d.title })}><Ellipsis size={16} /></IconButton>}>{actions.items(d)}</Menu> : null}</PageHeader>
      <div className="grid flex-1 content-start gap-x-14 gap-y-8 px-5 py-6 md:px-10 xl:grid-cols-[minmax(0,1fr)_20rem]">
        <aside className="xl:order-last">
          <h2 className="mb-2 text-14 font-semibold">{t("doc.details")}</h2>
          <dl className="mb-8 border-t border-line">{facts.map(([name, value]) => <div key={name} className="flex justify-between gap-6 border-b border-line py-2"><dt className="text-muted">{name}</dt><dd className="min-w-0 text-end wrap-anywhere">{value}</dd></div>)}</dl>
          <Versions org={org} d={d} reload={reload} />
        </aside>
        <section aria-label={t("doc.text")} className="min-w-0">
          {d.archived ? <Note>{t("audit.document_archived")}</Note> : null}
          {state === "failed" ? <Note alert>{explainFile(d.error ?? "") ?? t("file.internal")}{d.version > 1 ? ` ${t("doc.stale")}` : ""}</Note> : null}
          {state === "processing" && d.version > 1 ? <Note>{t("doc.stale")}</Note> : null}
          {d.warnings.filter((w) => w.code === "pages_without_text").map((w) => <Note key={w.code}>{t("doc.noPages", { pages: joinFacts(locale, w.pages.map((p) => f.number(p))) })}</Note>)}
          <DocumentText key={`${d.version}-${d.status}-${address}`} org={org} d={d} />
        </section>
      </div>
      {actions.dialog}
    </>
  );
}
const Note = ({ alert, children }: { alert?: boolean; children: ReactNode }) => <p role={alert ? "alert" : "note"} className={`mb-5 max-w-[68ch] border-s-2 ps-3 ${alert ? "border-unsupported" : "border-partial"}`}>{children}</p>;

/** Brings the passage from the search into view, once. */
const show = (e: HTMLElement | null) => e?.scrollIntoView({ block: "center" });
/** The text as the search will see it: headings and pages stay attached to every passage. */
function DocumentText({ org, d }: Pick<SettingsProps, "org"> & { d: Doc }) {
  const wanted = Number(useSearchParams().get("p") ?? NaN), found = Number.isInteger(wanted) && wanted >= 0 ? wanted : null, start = found === null ? -1 : Math.max(-1, found - 3);
  const t = useTranslations(), explain = useProblem(), at = `/orgs/${org.id}/documents/${d.id}/text`, first = useResource<Schemas["PassagePage"]>(`${at}?after=${start}`), [more, setMore] = useState<Schemas["PassagePage"][]>([]), [failure, setFailure] = useState<string | null>(null);
  return (
    <Loaded from={first}>{(page) => {
      const pages = [page, ...more], passages = pages.flatMap((p) => p.passages), next = pages.at(-1)?.next_after;
      if (!passages.length) return stateOf(d) === "failed" ? null : <p role="status" className="text-muted">{t("doc.noText")}</p>;
      return <>{start >= 0 ? <Link href={`/knowledge/${d.id}`} className={buttonClass("secondary", "mb-5")}>{t("doc.fromStart")}</Link> : null}<div lang={d.language ?? undefined} className="max-w-[68ch]">{passages.map((p, i) => {
        const before = passages[i - 1], heading = p.heading_path.join(" › "), fresh = heading && heading !== before?.heading_path.join(" › "), page = p.page_from !== null && (p.page_from !== before?.page_from || p.page_to !== before.page_to);
        return <div key={p.ordinal} ref={p.ordinal === found ? show : undefined} data-found={p.ordinal === found || undefined} className="mb-5 data-found:border-s-2 data-found:border-accent data-found:bg-accent-wash data-found:py-3 data-found:ps-4 data-found:pe-3">
          {page ? <Where from={p.page_from!} to={p.page_to ?? p.page_from!} /> : null}
          {fresh ? <h2 dir="auto" className="mb-1 text-16 wrap-anywhere">{heading}</h2> : null}
          <p dir="auto" className="source-voice text-16 leading-relaxed wrap-anywhere whitespace-pre-line">{p.content}</p></div>;
      })}</div>
      {next != null ? <Button onClick={() => void api<Schemas["PassagePage"]>("GET", `${at}?after=${next}`).then((p) => setMore((m) => [...m, p]), (e: unknown) => setFailure(explain(e)))}>{t("audit.more")}</Button> : null}{failure ? <p role="alert" className="mt-3">{failure}</p> : null}</>;
    }}</Loaded>
  );
}
function Where({ from, to }: { from: number; to: number }) {
  const t = useTranslations(), locale = useLocale();
  return <p lang={locale} className="mb-1 font-sans text-13 text-muted">{from === to ? t("evidence.page", { n: from }) : t("doc.pageRange", { from, to })}</p>;
}
function Versions({ org, d, reload }: Pick<SettingsProps, "org"> & { d: Doc; reload: () => void }) {
  const t = useTranslations(), locale = useLocale(), when = useLocalTime(), explain = useProblem(), picker = useRef<HTMLInputElement>(null), at = `/orgs/${org.id}/documents/${d.id}/versions`, versions = useResource<Schemas["VersionOut"][]>(at);
  const [percent, setPercent] = useState<number | null>(null), [failure, setFailure] = useState<string | null>(null), refresh = () => { versions.reload(); reload(); }, change = useChange(refresh), again = versions.reload;
  useEffect(() => { again(); }, [d.status, d.version, again]);
  const send = async (file: File) => { setFailure(null); setPercent(0); try { await upload(at, file, setPercent); refresh(); } catch (e) { setFailure(explain(e)); } finally { setPercent(null); } };
  return (
    <section><div className="mb-2 flex min-h-8 flex-wrap items-center justify-between gap-2"><h2 className="text-14 font-semibold">{t("doc.versions")}</h2>
      {d.can_write ? <><input ref={picker} type="file" hidden accept={FILE_TYPES.join(",")} data-testid="version" onChange={(e) => { const file = e.target.files?.[0]; e.target.value = ""; if (file) void send(file); }} /><Button disabled={percent !== null} onClick={() => picker.current?.click()}>{t("doc.newVersion")}</Button></> : null}</div>
      {percent !== null ? <div className="mb-3"><Progress label={t("doc.uploading")} value={percent} /></div> : null}{failure ? <p role="alert" className="mb-3 border-s-2 border-unsupported ps-3">{failure}</p> : null}
      <Loaded from={versions}>{(all) => <ul className="border-t border-line">{all.map((v) => (
        <li key={v.id} className="grid grid-cols-[minmax(0,1fr)_auto] items-start gap-x-2 border-b border-line py-2.5"><div className="min-w-0"><p className="font-medium">{t("doc.version", { n: v.version })}{v.current ? <span className="font-normal text-muted"> ({t("doc.inUse")})</span> : null}</p>
          <p className="text-13 text-muted wrap-anywhere">{v.author ? <><bdi>{v.author}</bdi>{joinFacts(locale, ["", ""])}</> : null}<bdi>{when(v.created_at)}</bdi></p><p className="text-13 text-muted wrap-anywhere"><bdi>{v.file_name}</bdi></p>
          {d.can_write && !v.current && v.status === "ready" ? <Button variant="quiet" className="-ms-3" onClick={() => change(() => api("POST", `${at}/${v.id}/restore`))}>{t("doc.restore")}</Button> : null}</div>
          <a href={`/api/v1${at}/${v.id}/file`} download aria-label={`${t("doc.download")}: ${t("doc.version", { n: v.version })}`} className={buttonClass("quiet", "w-8 px-0! pointer-coarse:w-11")}><Download size={16} aria-hidden /></a></li>))}</ul>}</Loaded>
    </section>
  );
}
