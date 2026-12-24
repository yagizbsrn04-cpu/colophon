"use client";
import { CircleCheck, LoaderCircle, TriangleAlert } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";
import { useEffect, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { api, type Schemas } from "@/lib/api";
import { useResource } from "@/lib/use-resource";
import { isAdmin, Loaded, SettingsSection, useChange, type SettingsProps } from "../shared";

const ICONS = { good: [CircleCheck, "text-supported"], busy: [LoaderCircle, "text-accent"], bad: [TriangleAlert, "text-partial"] } as const;
function Line({ label, tone, children }: { label: string; tone: keyof typeof ICONS; children: ReactNode }) {
  const [Icon, colour] = ICONS[tone];
  return <div className="grid gap-x-6 gap-y-1 border-b border-line py-3 md:grid-cols-[14rem_minmax(0,1fr)]"><dt className="text-muted">{label}</dt><dd className="flex items-start gap-2"><Icon size={16} aria-hidden className={`mt-[3px] shrink-0 ${colour}`} /><span className="min-w-0 wrap-anywhere">{children}</span></dd></div>;
}
/** The API refuses everybody else as well. */
export const SystemView = ({ org }: SettingsProps) => (isAdmin(org) ? <Figures org={org} /> : null);
function Figures({ org }: Pick<SettingsProps, "org">) {
  const t = useTranslations(), f = useFormatter(), path = `/orgs/${org.id}/system`, all = useResource<Schemas["SystemOut"]>(path), change = useChange(all.reload), { reload } = all;
  useEffect(() => { const timer = setInterval(reload, 10_000); return () => clearInterval(timer); }, [reload]);
  const size = (n: number) => { const [value, unit] = n >= 1e9 ? [n / 1e9, "gigabyte"] : n >= 1e6 ? [n / 1e6, "megabyte"] : [n / 1e3, "kilobyte"]; return f.number(value, { style: "unit", unit, maximumFractionDigits: 1 }); };
  return (
    <Loaded from={all}>{(s) => {
      const usage: [string, string][] = [["documents", f.number(s.documents)], ["storage", size(s.bytes)], ["passages", f.number(s.passages)], ["members", f.number(s.members)], ["questions", f.number(s.questions)], ["tokens", f.number(s.tokens)]];
      return <>
        <SettingsSection title={t("system.title")}><dl className="border-t border-line">
          <Line label={t("system.search")} tone={s.search_ready ? "good" : "busy"}><bdi>{s.search_model}</bdi>, {s.search_ready ? t("knowledge.ready") : t("states.loading")}</Line>
          <Line label={t("system.answers")} tone={s.answer_ready ? "good" : "busy"}><bdi>{s.answer_model}</bdi>, {s.answer_ready ? t("knowledge.ready") : t("states.loading")}</Line>
          <Line label={t("system.worker")} tone={s.worker === "late" ? "bad" : s.worker === "working" ? "busy" : "good"}>{t(`system.${s.worker}`)}{s.waiting ? <span className="block text-muted">{t("system.waiting")}: {f.number(s.waiting)}</span> : null}</Line>
          {s.given_up.length ? <Line label="" tone="bad"><span className="block">{t("system.givenUp", { count: s.given_up.reduce((n, g) => n + g.count, 0) })}</span><Button className="mt-2" onClick={() => change(() => api("POST", `${path}/retry`))}>{t("system.retry")}</Button></Line> : null}
        </dl></SettingsSection>
        <SettingsSection title={t("system.usage")}><dl className="border-t border-line">{usage.map(([key, value]) => <div key={key} className="flex items-baseline justify-between gap-6 border-b border-line py-3"><dt>{t(`system.${key as "documents"}`)}</dt><dd className="tabular-nums">{value}</dd></div>)}</dl></SettingsSection>
        <p className="text-13 text-muted">{t("system.version")}: <bdi>{s.version}</bdi></p>
      </>;
    }}</Loaded>
  );
}
