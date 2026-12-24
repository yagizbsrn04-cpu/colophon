"use client";
import { CircleAlert, CircleCheck, TriangleAlert } from "lucide-react";
import Link from "next/link";
import { useFormatter, useTranslations } from "next-intl";
import { useState } from "react";
import { PageHeader } from "@/components/shell/app-shell";
import { BarChart } from "@/components/ui/charts";
import { buttonClass } from "@/components/ui/button-class";
import { Figure, StatusLabel } from "@/components/ui/data";
import { EmptyState } from "@/components/ui/states";
import type { Schemas } from "@/lib/api";
import type { Overview } from "@/lib/types";
import { useAssistant } from "@/lib/use-assistant";
import { useFileProblem } from "@/lib/use-problem";
import { useResource } from "@/lib/use-resource";
import { Loaded, type SettingsProps } from "../settings/shared";

type Org = Pick<SettingsProps, "org">;
/** Figures of the real product. A figure without data says so and is never shown as zero. */
export function LiveOverview({ org }: Org) {
  const t = useTranslations(), problem = useFileProblem(), [zone] = useState(() => Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC");
  const all = useResource<Schemas["OverviewOut"]>(`/orgs/${org.id}/overview?timezone=${encodeURIComponent(zone)}`), assistant = useAssistant(org).data;
  return (
    <Loaded from={all} header={<PageHeader title={t("nav.home")} />}>{(o) => {
      if (!o.ready && !o.processing && !o.failed) return <><PageHeader title={t("nav.home")} /><EmptyState title={t("states.emptyTitle")} body={t("states.emptyBody")} action={<Link href="/knowledge" className={buttonClass("primary")}>{t("nav.knowledge")}</Link>} /></>;
      const alerts: Overview["alerts"] = [
        ...o.failures.map((f) => ({ id: f.id, tone: "unsupported" as const, text: f.title, detail: problem(f.error ?? "internal") ?? t("knowledge.failed"), href: `/knowledge/${f.id}` })),
        ...(assistant && assistant.state !== "ready" ? [{ id: "model", tone: "partial" as const, text: assistant.state === "downloading" ? t("workspace.downloading", { percent: assistant.percent ?? 0 }) : t("workspace.loading"), detail: "" }] : []),
        ...(o.waiting_for_meaning ? [{ id: "meaning", tone: "partial" as const, text: t("search.waiting", { count: o.waiting_for_meaning }), detail: "" }] : []),
        ...(o.unanswered ? [{ id: "unanswered", tone: "partial" as const, text: t("home.unanswered", { count: o.unanswered }), detail: t("home.unansweredDetail"), href: "/knowledge" }] : []),
      ];
      return <OverviewScreen note={o.scope === "own" ? t("home.own") : undefined} overview={{ alerts, questions: o.questions, medianSeconds: o.seconds, supportedShare: o.claims ? o.supported / o.claims : null, pipeline: [{ stage: "ready", count: o.ready }, { stage: "processing", count: o.processing }, { stage: "failed", count: o.failed }] }} />;
    }}</Loaded>
  );
}
export function OverviewScreen({ overview: o, note }: { overview: Overview; note?: string }) {
  const t = useTranslations(), f = useFormatter();
  const period = t("home.period"), empty = t("home.noData"), total = o.pipeline.reduce((n, p) => n + p.count, 0);
  return (
    <>
      <PageHeader title={t("nav.home")} note={note} />
      <div className="grid flex-1 xl:grid-cols-[minmax(0,1fr)_22rem]">
        <div className="min-w-0 divide-y divide-line">
          <section className="px-5 py-6 md:px-10"><h2 className="mb-1 text-16">{t("home.attention")}</h2>
            {o.alerts.length ? null : <p className="flex items-center gap-2 py-3 text-muted"><CircleCheck size={16} aria-hidden className="shrink-0 text-supported" />{t("home.quiet")}</p>}
            <ul className="divide-y divide-line">{o.alerts.map((a) => { const Icon = a.tone === "unsupported" ? CircleAlert : TriangleAlert; return (
              <li key={a.id} className="flex gap-3 py-3"><Icon size={16} aria-hidden className={`mt-[3px] shrink-0 ${a.tone === "unsupported" ? "text-unsupported" : "text-partial"}`} /><p className="min-w-0">{a.href ? <Link href={a.href} className="font-medium underline-offset-4 hover:underline"><bdi className="wrap-anywhere">{a.text}</bdi></Link> : <span className="font-medium">{a.text}</span>}{a.detail ? <span className="block text-muted">{a.detail}</span> : null}</p></li>); })}</ul>
          </section>
          <section className="px-5 py-6 md:px-10"><h2 className="text-16">{t("home.questions")}</h2><p className="mb-5 text-13 text-muted">{period}</p>{o.questions.some((d) => d.value) ? <BarChart title={t("home.questions")} data={o.questions} /> : <p className="flex flex-wrap items-center gap-4 text-muted">{t("home.noQuestions")}<Link href="/workspace" className={buttonClass("secondary")}>{t("nav.workspace")}</Link></p>}</section>
        </div>
        <aside className="border-t border-line bg-surface px-5 py-3 md:px-10 xl:border-s xl:border-t-0 xl:px-6">
          <dl className="divide-y divide-line">
            <Figure label={t("home.claims")} value={o.supportedShare === null ? null : f.number(o.supportedShare, { style: "percent" })} period={period} empty={empty} />
            <Figure label={t("home.answerTime")} value={o.medianSeconds === null ? null : f.number(o.medianSeconds, { style: "unit", unit: "second", unitDisplay: "narrow" })} period={period} empty={empty} />
          </dl>
          <h2 className="mt-6 text-14">{t("home.processing")}</h2>
          <div aria-hidden className="mt-3 mb-2 flex h-2 gap-0.5">{o.pipeline.map((p) => <span key={p.stage} className={`min-w-1 rounded-[1px] ${p.stage === "ready" ? "bg-supported" : p.stage === "failed" ? "bg-unsupported" : "bg-accent"}`} hidden={!p.count} style={{ flexGrow: total ? p.count / total : 0 }} />)}</div>
          <ul>{o.pipeline.map((p) => <li key={p.stage} className="flex justify-between py-1.5"><StatusLabel status={p.stage}>{t(`knowledge.${p.stage}`)}</StatusLabel><span className="tabular-nums">{f.number(p.count)}</span></li>)}</ul>
        </aside>
      </div>
    </>
  );
}
