"use client";
import clsx from "clsx";
import { FileText } from "lucide-react";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";
import { directionOf, joinFacts } from "@/lib/locales";
import type { Answer, Source } from "@/lib/types";
import { useMedia } from "@/lib/use-media";
import { Sheet } from "../ui/overlay";
import { VerdictLabel } from "./verdict";

export function EvidenceList({ sources, selected, onSelect, revealAtOnce }: { sources: Source[]; selected: string | null; onSelect: (id: string) => void; revealAtOnce?: boolean }) {
  const t = useTranslations();
  const locale = useLocale(), names = new Intl.DisplayNames([locale], { type: "language" });
  const chosen = useRef<HTMLButtonElement>(null);
  const shown = useRef(revealAtOnce ? null : selected);
  // Only a new choice scrolls; a preselected source must not move the page when it loads.
  useEffect(() => {
    if (selected === shown.current) return;
    shown.current = selected;
    chosen.current?.scrollIntoView({ block: "nearest" });
  }, [selected]);
  return (
    <ol className="divide-y divide-line">
      {sources.map((s, i) => (
        <li key={s.id}>
          <button type="button" ref={selected === s.id ? chosen : undefined} aria-pressed={selected === s.id} onClick={() => onSelect(s.id)}
            className={clsx("grid w-full gap-2 px-5 py-4 text-start transition-colors duration-[120ms] hover:bg-raised focus-visible:-outline-offset-2", selected === s.id && "bg-accent-wash hover:bg-accent-wash")}>
            <span className="flex items-baseline justify-between gap-3 text-13"><VerdictLabel verdict={s.verdict}>{t(`verdict.${s.verdict}`)}</VerdictLabel><span className="text-accent tabular-nums">{i + 1}</span></span>
            {/* The wrapper carries the language, because quotation marks follow the parent of <q>. */}
            <span lang={s.language ?? undefined} dir={s.language ? directionOf(s.language) : "auto"} className="source-voice text-16 leading-relaxed"><q>{s.quote}</q></span>
            <span className="flex min-w-0 items-start gap-1.5 text-13 text-muted"><FileText size={14} aria-hidden className="mt-[3px] shrink-0" /><span className="min-w-0"><bdi className="block wrap-anywhere">{s.document}</bdi>{joinFacts(locale, [s.page === null ? "" : t("evidence.page", { n: s.page }), s.language ? (names.of(s.language) ?? s.language) : ""].filter(Boolean))}</span></span>
          </button>
          {s.href && selected === s.id ? <Link href={s.href} className="block bg-accent-wash px-5 pb-4 text-13 text-accent underline underline-offset-4">{t("workspace.open")}</Link> : null}
        </li>
      ))}
    </ol>
  );
}

/** `first` continues the numbering when several texts share one list of sources. */
export function EvidenceText({ answer, selected, onSelect, first = 1 }: { answer: Answer; selected: string | null; onSelect: (id: string) => void; first?: number }) {
  const t = useTranslations();
  return (
    <div lang={answer.language} dir={answer.language ? directionOf(answer.language) : undefined} className="grid gap-4 text-16 leading-[1.9]">
      {answer.paragraphs.map((segments, p) => (
        <p key={p} dir={answer.language ? undefined : "auto"}>
          {segments.map((s, i) => {
            const n = answer.sources.findIndex((x) => x.id === s.sourceId), source = answer.sources[n];
            if (!source) return <span key={i}>{s.text}</span>;
            return (
              <button key={i} type="button" className="claim inline" data-verdict={source.verdict} aria-pressed={selected === source.id} onClick={() => onSelect(source.id)}>
                {s.text}<sup aria-hidden className="ms-0.5 inline-block text-12 leading-none font-semibold text-accent">{n + first}</sup>
                <span className="sr-only"> ({t("evidence.source", { n: n + first, verdict: t(`verdict.${source.verdict}`) })})</span>
              </button>
            );
          })}
        </p>
      ))}
    </div>
  );
}

/** Answer in the main column, proof in the margin. Below 1200 px the margin becomes a sheet. */
export function AnswerWithMargin({ answer, children }: { answer: Answer; children?: React.ReactNode }) {
  const t = useTranslations();
  const wide = useMedia("(min-width: 1200px)");
  const [selected, setSelected] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const pick = (id: string) => { setSelected(id); setOpen(true); };
  return (
    <div className="grid min-h-0 flex-1 xl:grid-cols-[minmax(0,1fr)_22rem]">
      <div className="flex min-h-0 flex-col">
        <div className="flex-1 px-5 py-8 md:px-10">
          <article className="mx-auto grid max-w-[42rem] gap-5">
            <h2 lang={answer.language} dir={answer.language ? directionOf(answer.language) : "auto"} className="text-28">{answer.question}</h2>
            <EvidenceText answer={answer} selected={selected} onSelect={pick} />
            <p className="text-13 text-muted">{t("evidence.checked", { count: answer.sources.length })}</p>
          </article>
        </div>
        {children}
      </div>
      <aside aria-label={t("evidence.title")} className="hidden border-s border-line bg-surface xl:block">
        <h2 className="border-b border-line px-5 py-3 text-14">{t("evidence.title")}</h2>
        <EvidenceList sources={answer.sources} selected={selected} onSelect={setSelected} />
      </aside>
      {wide ? null : <Sheet open={open} onOpenChange={setOpen} title={t("evidence.title")}><EvidenceList revealAtOnce sources={answer.sources} selected={selected} onSelect={setSelected} /></Sheet>}
    </div>
  );
}
