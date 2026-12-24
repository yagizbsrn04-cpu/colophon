"use client";
import { Plus, Printer, Square, Trash2 } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useFormatter, useLocale, useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { EvidenceList, EvidenceText } from "@/components/evidence/answer";
import { VerdictLabel } from "@/components/evidence/verdict";
import { PageHeader } from "@/components/shell/app-shell";
import { Button, IconButton } from "@/components/ui/button";
import { buttonClass } from "@/components/ui/button-class";
import { Select } from "@/components/ui/field";
import { Sheet } from "@/components/ui/overlay";
import { toAnswer } from "@/lib/answer";
import { api, type Schemas } from "@/lib/api";
import { useAssistant } from "@/lib/use-assistant";
import { useLocalTime } from "@/lib/use-local-time";
import { useMedia } from "@/lib/use-media";
import { useProblem } from "@/lib/use-problem";
import { useResource } from "@/lib/use-resource";
import { Loaded, useChange, type SettingsProps } from "../settings/shared";

type Org = Pick<SettingsProps, "org">;
type Report = Schemas["ResearchDetail"];
type Section = Schemas["SectionOut"];
const ALL = "all", LONG = 1000;
const working = (r: { status: string }) => r.status === "queued" || r.status === "running";

export function ResearchScreen({ org }: Org) {
  const id = useSearchParams().get("r");
  return id ? <ReportScreen key={id} org={org} id={id} /> : <Start org={org} />;
}

function Start({ org }: Org) {
  const t = useTranslations(), locale = useLocale(), router = useRouter(), explain = useProblem(), when = useLocalTime(), assistant = useAssistant(org), state = assistant.data;
  const all = useResource<Schemas["ResearchOut"][]>(`/orgs/${org.id}/research`), bases = useResource<Schemas["BaseOut"][]>(`/orgs/${org.id}/knowledge-bases`), change = useChange(all.reload);
  const [topic, setTopic] = useState(""), [kb, setKb] = useState(ALL), [busy, setBusy] = useState(false), [failure, setFailure] = useState<string | null>(null);
  const readable = (bases.data ?? []).filter((b) => b.level), { reload } = all, open = all.data?.some(working);
  useEffect(() => { if (!open) return; const timer = setInterval(reload, 4000); return () => clearInterval(timer); }, [open, reload]);
  const start = () => {
    if (topic.trim().length < 3 || busy) return;
    setBusy(true); setFailure(null);
    api<Schemas["ResearchOut"]>("POST", `/orgs/${org.id}/research`, { topic: topic.trim(), language: locale, ...(kb === ALL ? {} : { kb_id: kb }) })
      .then((r) => router.push(`/research?r=${r.id}`), (e: unknown) => { setFailure(explain(e)); setBusy(false); });
  };
  return (
    <>
      <PageHeader title={t("nav.research")} />
      <div className="px-5 py-10 md:px-10"><div className="mx-auto max-w-[42rem]">
        <h2 className="text-28">{t("research.empty")}</h2><p className="mt-3 text-16 text-muted">{t("research.emptyBody")}</p>
        <form onSubmit={(e) => { e.preventDefault(); start(); }} className="mt-6">
          <textarea value={topic} rows={3} maxLength={LONG} aria-label={t("research.topic")} placeholder={t("research.topic")} onChange={(e) => setTopic(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); start(); } }}
            className="field-sizing-content block max-h-64 min-h-24 w-full resize-none rounded-float border border-line-strong bg-surface px-4 py-3 text-16 placeholder:text-muted" />
          <div className="mt-3 flex flex-wrap items-end gap-3">
            {readable.length > 1 ? <Select label={t("kb.label")} value={kb} onChange={setKb} options={[{ value: ALL, label: t("search.all") }, ...readable.map((b) => ({ value: b.id, label: b.name }))]} /> : null}
            <Button type="submit" variant="primary" disabled={busy || topic.trim().length < 3} className="ms-auto">{t("research.start")}</Button>
          </div>
          {failure ? <p role="alert" className="mt-3 border-s-2 border-unsupported ps-3">{failure}</p> : null}
          {state && state.state !== "ready" ? <p role="status" className="mt-3 border-s-2 border-partial ps-3">{state.state === "downloading" ? t("workspace.downloading", { percent: state.percent ?? 0 }) : t("workspace.loading")}</p> : null}
        </form>
        <Loaded from={all}>{(rows) => (rows.length ? <section className="mt-14"><h2 className="border-b border-line pb-3 text-16">{t("research.recent")}</h2><ul className="divide-y divide-line">{rows.map((r) => (
          <li key={r.id} className="flex items-center gap-3 py-1"><Link href={`/research?r=${r.id}`} className="min-w-0 flex-1 py-2.5 hover:underline"><bdi className="line-clamp-2 wrap-anywhere">{r.title}</bdi><span className="block text-13 text-muted">{when(r.created_at)}</span></Link>
            <span className="text-13 text-muted">{t(`research.state.${r.status}`)}</span>
            <IconButton label={`${t("common.delete")}: ${r.title}`} onClick={() => change(() => api("DELETE", `/orgs/${org.id}/research/${r.id}`))}><Trash2 size={14} /></IconButton></li>))}</ul></section> : <span />)}</Loaded>
      </div></div>
    </>
  );
}

function ReportScreen({ org, id }: Org & { id: string }) {
  const t = useTranslations(), path = `/orgs/${org.id}/research/${id}`, report = useResource<Report>(path), { data, reload } = report, active = !!data && working(data);
  const [selected, setSelected] = useState<string | null>(null), [sheet, setSheet] = useState(false), wide = useMedia("(min-width: 1200px)"), explain = useProblem(), [failure, setFailure] = useState<string | null>(null);
  useEffect(() => { if (!active) return; const timer = setInterval(reload, 1500); return () => clearInterval(timer); }, [active, reload]);
  const act = (what: "stop" | "continue") => { setFailure(null); api("POST", `${path}/${what}`).then(reload, (e: unknown) => setFailure(explain(e))); };
  const sections = data?.sections ?? [], sources = sections.flatMap((s) => toAnswer("", s).sources), pick = (source: string) => { setSelected(source); if (!wide) setSheet(true); };
  return (
    <>
      <PageHeader title={t("nav.research")}>
        {data && !active && sources.length ? <Button variant="quiet" onClick={() => window.print()}><Printer size={16} aria-hidden />{t("research.print")}</Button> : null}
        <Link href="/research" className={buttonClass("secondary")}><Plus size={16} aria-hidden />{t("research.new")}</Link>
      </PageHeader>
      <div className="grid min-h-0 flex-1 xl:grid-cols-[minmax(0,1fr)_22rem] print:block">
        <div className="min-w-0 px-5 py-8 md:px-10 print:p-0"><div className="mx-auto max-w-[42rem] print:max-w-none">
          <Loaded from={report}>{(r) => <Body r={r} selected={selected} onPick={pick} onStop={() => act("stop")} onContinue={() => act("continue")} />}</Loaded>
          {failure ? <p role="alert" className="mt-4 border-s-2 border-unsupported ps-3">{failure}</p> : null}
          <PrintedSources sources={sources} />
        </div></div>
        <aside aria-label={t("evidence.title")} className="hidden border-s border-line bg-surface xl:block print:hidden"><div className="sticky top-0 max-h-dvh overflow-y-auto"><h2 className="border-b border-line px-5 py-3 text-14">{t("evidence.title")}</h2><EvidenceList sources={sources} selected={selected} onSelect={setSelected} /></div></aside>
      </div>
      {wide ? null : <Sheet open={sheet} onOpenChange={setSheet} title={t("evidence.title")}><EvidenceList revealAtOnce sources={sources} selected={selected} onSelect={setSelected} /></Sheet>}
    </>
  );
}

function Body({ r, selected, onPick, onStop, onContinue }: { r: Report; selected: string | null; onPick: (id: string) => void; onStop: () => void; onContinue: () => void }) {
  const t = useTranslations(), format = useFormatter(), active = working(r), summary = r.sections.find((s) => s.ordinal === 0), asked = r.sections.filter((s) => s.ordinal), missing = asked.filter((s) => s.status === "missing");
  const before = (s: Section) => r.sections.slice(0, r.sections.indexOf(s)).reduce((n, x) => n + x.citations.length, 1), checked = r.sections.flatMap((s) => s.citations).filter((c) => c.verdict !== "unchecked").length;
  const ended = r.status === "cancelled" ? t("research.cancelled") : r.status === "incomplete" ? t("research.incomplete") : r.status === "failed" ? t(r.reason === "model_unavailable" ? "research.modelAway" : "research.failed") : null;
  const read = (s: Section) => <p className="text-13 text-muted print:hidden">{t("research.read", { count: s.passages })}{s.searches.length > 1 ? <span dir="auto" className="block">{t("research.searched", { queries: format.list(s.searches.map((q) => `“${q}”`), { type: "unit" }) })}</span> : null}</p>;
  return (
    <article className="grid gap-10">
      <header className="grid gap-3"><h2 dir="auto" className="text-28 wrap-anywhere">{r.title}</h2>{r.topic !== r.title ? <p dir="auto" className="text-16 whitespace-pre-line text-muted wrap-anywhere">{r.topic}</p> : null}
        {active ? <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-2 border-s-2 border-accent ps-4"><div className="min-w-0 flex-1"><p role="status" className="flex items-center gap-2 font-medium"><span aria-hidden className="size-2 shrink-0 animate-pulse rounded-full bg-accent motion-reduce:animate-none" />{r.stage ? t(`research.${r.stage}`) : t("research.state.queued")}</p>
          <p className="text-13 text-muted">{asked.length ? <>{t("research.progress", { done: asked.filter((s) => s.status !== "pending").length, all: asked.length })}. </> : null}{t("research.background")}</p></div><Button onClick={onStop}><Square size={12} fill="currentColor" aria-hidden />{t("research.stop")}</Button></div> : null}
        {ended ? <p className="mt-2 flex flex-wrap items-center gap-3 border-s-2 border-partial ps-4 print:hidden">{ended}<Button onClick={onContinue}>{t("research.continue")}</Button></p> : null}
      </header>
      {r.status === "complete" && !asked.length ? <div className="grid gap-2 border-s-2 border-line-strong ps-4"><p className="text-16 font-medium">{t("research.nothing")}</p><p className="text-muted">{t("research.nothingBody")}</p></div> : null}
      {summary ? <section className="grid gap-3 border-y border-line py-6"><h3 className="text-16">{t("research.summary")}</h3><EvidenceText answer={toAnswer("", summary)} selected={selected} onSelect={onPick} first={before(summary)} /></section> : null}
      {asked.filter((s) => s.status !== "missing").map((s) => (
        <section key={s.id} className="grid gap-3"><h3 dir="auto" className={s.status === "pending" ? "text-20 text-muted wrap-anywhere" : "text-20 wrap-anywhere"}>{s.question}</h3>
          {s.status === "done" ? <EvidenceText answer={toAnswer("", s)} selected={selected} onSelect={onPick} first={before(s)} /> : <p className="text-muted">{active && r.current === s.ordinal && r.stage ? t(`research.${r.stage}`) : t("research.next")}</p>}
          {s.follow_up ? <p className="text-13 text-muted print:hidden">{t("research.followUp")}</p> : null}{s.status === "done" ? read(s) : null}</section>))}
      {missing.length ? <section className="grid gap-3 border-t border-line pt-6"><h3 className="text-16">{t("research.missing")}</h3><p className="text-muted">{t("research.missingBody")}</p><ul className="grid gap-4">{missing.map((s) => <li key={s.id} className="grid gap-1 border-s-2 border-line-strong ps-4"><span dir="auto" className="wrap-anywhere">{s.question}</span>{read(s)}</li>)}</ul></section> : null}
      {checked && !active ? <p className="text-13 text-muted">{t("evidence.checked", { count: checked })} <bdi>({r.model})</bdi>. {t("workspace.caution")}</p> : null}
    </article>
  );
}
/** On paper nothing can be clicked, so the sources follow the text. */
function PrintedSources({ sources }: { sources: ReturnType<typeof toAnswer>["sources"] }) {
  const t = useTranslations();
  if (!sources.length) return null;
  return (
    <section aria-hidden className="mt-10 hidden border-t border-line pt-6 print:block"><h3 className="text-16">{t("evidence.title")}</h3>
      <ol className="mt-3 grid gap-3 text-13">{sources.map((s, i) => <li key={s.id} className="break-inside-avoid"><span className="tabular-nums">{i + 1}. </span><VerdictLabel verdict={s.verdict}>{t(`verdict.${s.verdict}`)}</VerdictLabel> <q lang={s.language ?? undefined} className="source-voice">{s.quote}</q> <bdi>{s.document}</bdi>{s.page === null ? null : `, ${t("evidence.page", { n: s.page })}`}</li>)}</ol></section>
  );
}
