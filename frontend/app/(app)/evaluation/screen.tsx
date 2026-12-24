"use client";
import { CircleCheck, CircleDashed, CircleX, Plus, Square, Trash2, type LucideIcon } from "lucide-react";
import Link from "next/link";
import { useFormatter, useLocale, useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { PageHeader } from "@/components/shell/app-shell";
import { Button, IconButton } from "@/components/ui/button";
import { LineChart } from "@/components/ui/charts";
import { Figure, Progress } from "@/components/ui/data";
import { Checkbox, TextArea } from "@/components/ui/field";
import { Dialog } from "@/components/ui/overlay";
import { api, type Schemas } from "@/lib/api";
import { useAssistant } from "@/lib/use-assistant";
import { useLocalTime } from "@/lib/use-local-time";
import { useProblem } from "@/lib/use-problem";
import { useResource } from "@/lib/use-resource";
import { Loaded, useChange, type SettingsProps } from "../settings/shared";

type Org = Pick<SettingsProps, "org">;
type Data = Schemas["EvaluationOut"];
type Run = Schemas["RunOut"];
type Case = Schemas["CaseOut"];
type Result = Schemas["ResultOut"];
type Figures = Schemas["Figures"];
const active = (r: Run) => r.status === "queued" || r.status === "running";
const GRADES = { correct: [CircleCheck, "text-supported", "gradeCorrect"], partial: [CircleDashed, "text-partial", "gradePartial"], wrong: [CircleX, "text-unsupported", "gradeWrong"] } as const satisfies Record<string, readonly [LucideIcon, string, string]>;

export function EvaluationScreen({ org }: Org) {
  const t = useTranslations(), locale = useLocale(), explain = useProblem(), path = `/orgs/${org.id}/evaluation`, all = useResource<Data>(path), { data, reload } = all;
  const running = data?.runs.find(active), assistant = useAssistant(org).data, [adding, setAdding] = useState(false), [failure, setFailure] = useState<string | null>(null), [busy, setBusy] = useState(false);
  useEffect(() => { if (!running) return; const timer = setInterval(reload, 1500); return () => clearInterval(timer); }, [running, reload]);
  const start = (what: "questions" | "runs") => { setFailure(null); setBusy(true); api("POST", `${path}/${what}`, { language: locale }).then(reload, (e: unknown) => setFailure(explain(e))).finally(() => setBusy(false)); };
  const off = busy || !!running, first = !!data && !data.cases.length;
  return (
    <>
      <PageHeader title={t("nav.evaluation")}>{data ? <><Button variant="quiet" onClick={() => setAdding(true)}><Plus size={16} aria-hidden />{t("evaluation.add")}</Button>{first ? null : <Button variant="primary" disabled={off} onClick={() => start("runs")}>{t("evaluation.measure")}</Button>}</> : null}</PageHeader>
      <div className="px-5 py-8 md:px-10"><div className="mx-auto grid max-w-[60rem] gap-10">
        {assistant && assistant.state !== "ready" ? <p role="status" className="border-s-2 border-partial ps-3">{assistant.state === "downloading" ? t("workspace.downloading", { percent: assistant.percent ?? 0 }) : t("workspace.loading")}</p> : null}
        {failure ? <p role="alert" className="border-s-2 border-unsupported ps-3">{failure}</p> : null}
        {running ? <Working run={running} onStop={() => { api("POST", `${path}/runs/${running.id}/stop`).then(reload, (e: unknown) => setFailure(explain(e))); }} /> : null}
        <Loaded from={all}>{(d) => <Body org={org} data={d} off={off} onPrepare={() => start("questions")} reload={reload} />}</Loaded>
      </div></div>
      {adding ? <AddQuestion org={org} onClose={() => setAdding(false)} onAdded={reload} /> : null}
    </>
  );
}
function Working({ run, onStop }: { run: Run; onStop: () => void }) {
  const t = useTranslations(), label = run.status === "queued" ? t("research.state.queued") : t(run.kind === "questions" ? "evaluation.preparing" : "evaluation.measuring"), done = Math.min(run.current ?? 0, run.total);
  return (
    <div className="flex flex-wrap items-center gap-x-6 gap-y-3 border-s-2 border-accent ps-4"><div className="min-w-0 flex-1 basis-60"><p role="status" className="font-medium">{label}</p><div className="my-2 max-w-md"><Progress label={label} value={(done / run.total) * 100} /></div>
      <p className="text-13 text-muted"><bdi className="tabular-nums">{done} / {run.total}</bdi>. {t("research.background")}</p></div><Button onClick={onStop}><Square size={12} fill="currentColor" aria-hidden />{t("research.stop")}</Button></div>
  );
}
function Body({ org, data, off, onPrepare, reload }: Org & { data: Data; off: boolean; onPrepare: () => void; reload: () => void }) {
  const t = useTranslations(), last = data.runs[0], measured = data.runs.filter((r) => r.kind === "measure" && r.figures);
  const note = !last || active(last) ? null : last.status === "failed" ? t("evaluation.failed") : last.status === "cancelled" ? t("evaluation.stopped") : last.kind === "questions" && !data.cases.length ? t("evaluation.nothing") : null;
  const prepare = <Button variant={data.cases.length ? "secondary" : "primary"} disabled={off} onClick={onPrepare}>{t("evaluation.prepare")}</Button>;
  return (
    <>
      {note ? <p className="border-s-2 border-partial ps-3">{note}</p> : null}
      {data.cases.length ? null : <section><h2 className="text-28">{t("evaluation.empty")}</h2><p className="mt-3 mb-6 max-w-[42rem] text-16 text-muted">{t("evaluation.emptyBody")}</p>{prepare}</section>}
      {measured[0]?.figures ? <Results now={measured[0]} before={measured[1]?.figures ?? null} all={measured} /> : null}
      {data.cases.length ? <Questions key={measured[0]?.id} org={org} cases={data.cases} run={measured[0]?.id} prepare={prepare} reload={reload} /> : null}
    </>
  );
}
const share = ([n, all]: readonly [number, number]) => (all ? n / all : 0);
function Results({ now, before, all }: { now: Run; before: Figures | null; all: Run[] }) {
  const t = useTranslations("evaluation"), f = useFormatter(), when = useLocalTime(), figures = now.figures!, none = useTranslations("home")("noData");
  const count = ([n, of]: readonly [number, number]) => (of ? `${f.number(n)} / ${f.number(of)}` : null), seconds = (s: number | null) => (s === null ? null : f.number(s, { style: "unit", unit: "second", unitDisplay: "narrow" }));
  const earlier = (v: string | null | undefined) => (v ? t("before", { value: v }) : "");
  const history = all.slice(0, 10).reverse(), labels = history.map((r, i) => `${i + 1}`);
  return (
    <section className="grid gap-6">
      <p className="text-muted">{when(now.created_at)}. <bdi>{now.version}, {now.model}, {now.search_model}</bdi></p>
      <dl className="grid gap-x-12 border-y border-line md:grid-cols-2 [&>div]:border-b [&>div]:border-line md:[&>div:nth-last-child(-n+2)]:border-b-0 max-md:[&>div:last-child]:border-b-0">
        <Figure label={t("correct")} value={count(figures.correct)} period={[figures.partial ? t("partial", { count: figures.partial }) : "", earlier(before && count(before.correct))].filter(Boolean).join(". ")} empty={none} />
        <Figure label={t("found")} value={count(figures.found)} period={earlier(before && count(before.found))} empty={none} />
        <Figure label={t("refused")} value={count(figures.refused)} period={earlier(before && count(before.refused))} empty={none} />
        <Figure label={t("supported")} value={count(figures.supported)} period={earlier(before && count(before.supported))} empty={none} />
        <Figure label={t("seconds")} value={seconds(figures.seconds)} period={earlier(before && seconds(before.seconds))} empty={none} />
      </dl>
      <p className="max-w-[42rem] text-13 text-muted">{t("caveat")}</p>
      {history.length > 1 ? <div><h2 className="mb-4 text-16">{t("trend")}</h2><LineChart title={t("trend")} labels={labels} series={[{ name: t("correct"), values: history.map((r) => Math.round(share(r.figures!.correct) * 100) / 100) }, { name: t("found"), values: history.map((r) => Math.round(share(r.figures!.found) * 100) / 100) }]} /></div> : null}
    </section>
  );
}
const ORDER = { wrong: 0, partial: 1, none: 2, correct: 3 };
function Questions({ org, cases, run, prepare, reload }: Org & { cases: Case[]; run?: string; prepare: React.ReactNode; reload: () => void }) {
  const t = useTranslations(), path = `/orgs/${org.id}/evaluation`, change = useChange(reload), [results, setResults] = useState<Map<string, Result>>(new Map());
  useEffect(() => { if (!run) return; let current = true; api<Result[]>("GET", `${path}/runs/${run}`).then((r) => { if (current) setResults(new Map(r.map((x) => [x.case_id, x]))); }, () => {}); return () => { current = false; }; }, [path, run]);
  const rank = (c: Case) => ORDER[results.get(c.id)?.verdict ?? "none"], sorted = [...cases].sort((a, b) => rank(a) - rank(b)); // what went wrong comes first
  return (
    <section><div className="flex flex-wrap items-center justify-between gap-3 border-b border-line pb-3"><h2 className="text-16">{t("evaluation.questions")} <span className="font-normal text-muted tabular-nums">{cases.length}</span></h2>{prepare}</div>
      <ul className="divide-y divide-line">{sorted.map((c) => { const r = results.get(c.id), grade = r?.verdict ? GRADES[r.verdict] : null, Icon = grade?.[0] ?? CircleDashed; return (
        <li key={c.id} className="grid gap-x-6 gap-y-2 py-4 md:grid-cols-[9rem_minmax(0,1fr)_auto]">
          <span className="flex items-start gap-1.5"><Icon size={16} aria-hidden className={`mt-[3px] shrink-0 ${grade?.[1] ?? "text-muted"}`} />{t(`evaluation.${grade?.[2] ?? "notMeasured"}`)}</span>
          <div className="grid min-w-0 gap-1.5"><p dir="auto" className="font-medium wrap-anywhere">{c.question}</p>
            <p className="text-muted wrap-anywhere">{t("evaluation.expected")}: {c.kind === "none" ? t("evaluation.none") : <bdi>{c.expected}</bdi>}</p>
            {r ? <p className="wrap-anywhere">{t("evaluation.given")}: {r.found && r.answer ? <bdi>{r.answer}</bdi> : t("evaluation.declined")}</p> : null}
            {c.document ? <p className="text-13 text-muted"><Link href={`/knowledge/${c.document_id}`} className="underline underline-offset-4"><bdi>{c.document}</bdi></Link>{c.page_from ? <>, {t("evidence.page", { n: c.page_from })}</> : null}{r ? <span className="block">{r.place ? t("evaluation.place", { n: r.place }) : t("evaluation.missed")}</span> : null}</p> : null}</div>
          <IconButton label={`${t("common.delete")}: ${c.question}`} onClick={() => change(() => api("DELETE", `${path}/cases/${c.id}`))} className="justify-self-start"><Trash2 size={14} /></IconButton>
        </li>); })}</ul></section>
  );
}
function AddQuestion({ org, onClose, onAdded }: Org & { onClose: () => void; onAdded: () => void }) {
  const t = useTranslations(), explain = useProblem(), [question, setQuestion] = useState(""), [expected, setExpected] = useState(""), [none, setNone] = useState(false), [failure, setFailure] = useState<string | null>(null);
  const ready = question.trim().length > 2 && (none || !!expected.trim());
  const save = () => { if (!ready) return; api("POST", `/orgs/${org.id}/evaluation/cases`, { question: question.trim(), kind: none ? "none" : "answer", expected: none ? "" : expected.trim() }).then(() => { onAdded(); onClose(); }, (e: unknown) => setFailure(explain(e))); };
  return (
    <Dialog open onOpenChange={(o) => { if (!o) onClose(); }} title={t("evaluation.add")}><form onSubmit={(e) => { e.preventDefault(); save(); }} className="grid gap-4">
      <TextArea label={t("evaluation.question")} value={question} maxLength={500} onChange={(e) => setQuestion(e.target.value)} />
      <Checkbox label={t("evaluation.noAnswer")} checked={none} onChange={setNone} />
      {none ? null : <TextArea label={t("evaluation.expected")} value={expected} maxLength={500} onChange={(e) => setExpected(e.target.value)} />}
      {failure ? <p role="alert" className="border-s-2 border-unsupported ps-3">{failure}</p> : null}
      <div className="flex justify-end gap-2"><Button variant="quiet" onClick={onClose}>{t("common.cancel")}</Button><Button type="submit" variant="primary" disabled={!ready}>{t("evaluation.add")}</Button></div>
    </form></Dialog>
  );
}
