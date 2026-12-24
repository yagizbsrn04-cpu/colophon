"use client";
import { FileText, Search } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useMemo, useState, type FormEvent } from "react";
import { PageHeader } from "@/components/shell/app-shell";
import { Button } from "@/components/ui/button";
import { Select, TextField } from "@/components/ui/field";
import { EmptyState, ErrorState, SkeletonRows } from "@/components/ui/states";
import { api, type Schemas } from "@/lib/api";
import { joinFacts } from "@/lib/locales";
import { useProblem } from "@/lib/use-problem";
import { useResource } from "@/lib/use-resource";
import type { SettingsProps } from "../settings/shared";

type Found = Schemas["SearchResults"];
type Result = Schemas["Result"];
const ALL = "all";
/** The question lives in the address, so a search can be reopened with the back button. It is not sent to other sites: the page links to none. */
const go = (q: string, kb: string) => window.history.pushState(null, "", `/search?${new URLSearchParams({ q, ...(kb === ALL ? {} : { kb }) }).toString()}`);

export function SearchScreen({ org }: Pick<SettingsProps, "org">) {
  const t = useTranslations(), address = useSearchParams(), asked = address.get("q")?.trim() ?? "", kb = address.get("kb") ?? ALL, explain = useProblem();
  const bases = useResource<Schemas["BaseOut"][]>(`/orgs/${org.id}/knowledge-bases`), [text, setText] = useState(asked), [last, setLast] = useState(asked);
  const [round, setRound] = useState(0), request = asked ? `${round}|${kb}|${asked}` : "", [answer, setAnswer] = useState<{ request: string; found?: Found; error?: unknown }>({ request: "" });
  if (last !== asked) { setLast(asked); setText(asked); } // back and forward change the address
  useEffect(() => {
    if (!request) return;
    let current = true;
    api<Found>("POST", `/orgs/${org.id}/search`, { query: asked, limit: 20, ...(kb === ALL ? {} : { kb_id: kb }) }).then((found) => { if (current) setAnswer({ request, found }); }, (error: unknown) => { if (current) setAnswer({ request, error }); });
    return () => { current = false; };
  }, [request, asked, kb, org.id]);
  const send = (e: FormEvent) => { e.preventDefault(); const q = text.trim(); if (!q) return; if (q === asked) setRound((n) => n + 1); else go(q, kb); };
  const readable = (bases.data ?? []).filter((b) => b.level), now = answer.request === request ? answer : null, found = now?.found;
  return (
    <>
      <PageHeader title={t("nav.find")} />
      <div className="w-full max-w-[60rem] px-5 py-6 md:px-10">
        <form role="search" onSubmit={send} className="flex flex-wrap items-center gap-2">
          <div className="min-w-56 flex-1"><TextField label={t("search.placeholder")} hideLabel placeholder={t("search.placeholder")} type="search" maxLength={500} autoFocus icon={<Search size={16} />} value={text} onChange={(e) => setText(e.target.value)} /></div>
          {readable.length > 1 ? <Select label={t("kb.label")} value={readable.some((b) => b.id === kb) ? kb : ALL} onChange={(v) => { if (asked) go(asked, v); else window.history.replaceState(null, "", v === ALL ? "/search" : `/search?kb=${v}`); }} options={[{ value: ALL, label: t("search.all") }, ...readable.map((b) => ({ value: b.id, label: b.name }))]} /> : null}
          <Button type="submit" variant="primary" className="min-h-9">{t("search.submit")}</Button>
        </form>
        {!asked ? <p className="mt-6 text-muted">{t("search.start")}</p>
          : now?.error ? <ErrorState title={t("problem.failed")} body={explain(now.error)} action={<Button onClick={() => setRound((n) => n + 1)}>{t("states.retry")}</Button>} />
          : !found ? <div className="mt-6"><SkeletonRows rows={4} label={t("states.loading")} /></div>
          : <section aria-label={t("nav.find")} className="mt-6">
              {!found.meaning ? <p role="note" className="mb-4 border-s-2 border-partial ps-3">{t("search.noModel")}</p> : found.waiting ? <p role="note" className="mb-4 border-s-2 border-partial ps-3">{t("search.waiting", { count: found.waiting })}</p> : null}
              <Results key={now.request} results={found.results} />
            </section>}
      </div>
    </>
  );
}
function Results({ results }: { results: Result[] }) {
  const t = useTranslations(), [all, setAll] = useState(false), clear = results.filter((r) => !r.weak), weak = results.length - clear.length, shown = all ? results : clear;
  return (
    <>
      <p role="status" className="text-13 text-muted">{shown.length ? t("search.count", { count: shown.length }) : null}</p>
      {shown.length ? <ol className="mt-2 border-t border-line">{shown.map((r) => <Passage key={`${r.document_id}-${r.ordinal}`} r={r} />)}</ol> : <EmptyState title={t("search.none")} body={t("search.noneBody")} />}
      {weak && !all ? <Button className="mt-4" onClick={() => setAll(true)}>{t("search.weaker", { count: weak })}</Button> : null}
    </>
  );
}
function Passage({ r }: { r: Result }) {
  const t = useTranslations(), locale = useLocale(), languages = useMemo(() => new Intl.DisplayNames([locale], { type: "language" }), [locale]);
  const page = r.page_from === null ? null : r.page_from === r.page_to || r.page_to === null ? t("evidence.page", { n: r.page_from }) : t("doc.pageRange", { from: r.page_from, to: r.page_to });
  const facts = [page, r.language ? languages.of(r.language) : null, t(`search.${r.match}`)].filter((x): x is string => !!x);
  return (
    <li className="border-b border-line py-5">
      <Link href={`/knowledge/${r.document_id}?p=${r.ordinal}`} className="group block">
        <h2 className="flex items-start gap-2 text-14 font-semibold"><FileText size={16} aria-hidden className="mt-0.5 shrink-0 text-muted" /><bdi className="wrap-anywhere group-hover:underline">{r.title}</bdi></h2>
        <div lang={r.language ?? undefined} className="mt-2 max-w-[72ch]">
          {r.heading_path.length ? <p dir="auto" className="text-13 font-medium wrap-anywhere">{r.heading_path.join(" › ")}</p> : null}
          <p dir="auto" className="source-voice text-16 leading-relaxed wrap-anywhere whitespace-pre-line"><Marked text={r.excerpt} marks={r.marks} /></p>
        </div>
      </Link>
      <p className="mt-2 text-13 text-muted">{joinFacts(locale, facts)}</p>
    </li>
  );
}
/** The API counts characters, JavaScript counts UTF-16 units; an array of characters makes them agree. */
function Marked({ text, marks }: { text: string; marks: [number, number][] }) {
  const letters = [...text], part = (from: number, to?: number) => letters.slice(from, to).join("");
  return <>{marks.map(([from, to], i) => <span key={from}>{part(marks[i - 1]?.[1] ?? 0, from)}<mark className="rounded-[2px] bg-accent-wash text-ink underline decoration-accent decoration-2 underline-offset-4">{part(from, to)}</mark></span>)}{part(marks.at(-1)?.[1] ?? 0)}</>;
}
