"use client";
import { Ellipsis, Search } from "lucide-react";
import { useTranslations } from "next-intl";
import { useState, type ReactNode } from "react";
import { VerdictLabel } from "@/components/evidence/verdict";
import { Button, IconButton } from "@/components/ui/button";
import { BarChart, LineChart } from "@/components/ui/charts";
import { Figure, Progress, StatusLabel } from "@/components/ui/data";
import { Checkbox, Select, Switch, TextArea, TextField } from "@/components/ui/field";
import { Dialog, Menu, MenuItem, MenuLine, Sheet } from "@/components/ui/overlay";
import { useToast } from "@/components/ui/providers";
import { EmptyState, ErrorState, NoAccessState, NotConnectedState, SkeletonRows } from "@/components/ui/states";

const COLOURS = ["bg", "surface", "raised", "line", "line-strong", "muted", "ink", "accent", "accent-wash", "supported", "partial", "unsupported"];
const SCRIPTS: [string, string][] = [["en", "Notice period"], ["pl", "Okres wypowiedzenia"], ["ru", "Срок уведомления"], ["uk", "Строк повідомлення"], ["bg", "Срок на предизвестие"], ["tr", "İhbar süresi"], ["ar", "مدة الإشعار"], ["hi", "सूचना अवधि"], ["zh", "通知期限"], ["ja", "解約予告期間"]];
function Section({ title, children }: { title: string; children: ReactNode }) {
  return <section className="grid gap-6 border-t border-line py-10 md:grid-cols-[12rem_minmax(0,1fr)]"><h2 className="text-16">{title}</h2><div className="grid min-w-0 gap-6">{children}</div></section>;
}
const VERDICTS = ["supported", "partial", "unsupported", "unchecked"] as const;
/** Values on this page are examples of form, not product data. Token names are code and are not translated. */
export function Gallery({ children }: { children: ReactNode }) {
  const t = useTranslations(), toast = useToast();
  const [dialog, setDialog] = useState(false), [sheet, setSheet] = useState(false), [checked, setChecked] = useState(true), [on, setOn] = useState(true), [pick, setPick] = useState("ready");
  const example = t("gallery.example"), condensed = { fontStretch: "88%" };
  return (
    <main id="content" className="mx-auto max-w-[76rem] px-5 pt-10 pb-20 md:px-10">
      <h1 className="text-28 md:text-44">{t("gallery.title")}</h1><p className="mt-3 mb-10 max-w-[38rem] text-16 text-muted">{t("gallery.intro")}</p>
      <Section title={t("look.title")}>{children}</Section>
      <Section title={t("gallery.colour")}><ul className="grid grid-cols-2 gap-x-6 gap-y-4 md:grid-cols-4">{COLOURS.map((c) => <li key={c}><span className="block h-12 border border-line" style={{ background: `var(--${c})` }} /><code dir="ltr" className="mt-1 block font-mono text-12 text-muted">{c}</code></li>)}</ul></Section>
      <Section title={t("gallery.type")}><div className="grid gap-3"><p className="text-28 font-semibold md:text-44" style={condensed}>{t("landing.headline")}</p><p className="text-20 font-semibold" style={condensed}>{t("landing.headline")}</p><p className="text-16">{t("gallery.product")}</p><p className="source-voice text-16">{t("gallery.document")}</p></div>
        <ul className="grid grid-cols-2 gap-x-6 gap-y-3 md:grid-cols-3 xl:grid-cols-5">{SCRIPTS.map(([l, s]) => <li key={l} lang={l} dir={l === "ar" ? "rtl" : "ltr"} className="text-20 font-semibold">{s}</li>)}</ul></Section>
      <Section title={t("gallery.evidence")}><p className="flex flex-wrap gap-x-6 gap-y-3 text-16">{VERDICTS.map((v) => <span key={v} className="claim" data-verdict={v}>{t(`verdict.${v}`)}</span>)}</p>
        <div className="flex flex-wrap gap-6">{VERDICTS.map((v) => <VerdictLabel key={v} verdict={v}>{t(`verdict.${v}`)}</VerdictLabel>)}</div></Section>
      <Section title={t("gallery.buttons")}><div className="flex flex-wrap gap-3"><Button variant="primary">{t("gallery.save")}</Button><Button>{t("common.archive")}</Button><Button variant="quiet">{t("common.cancel")}</Button><Button variant="danger">{t("common.delete")}</Button><Button variant="primary" disabled>{t("gallery.save")}</Button><IconButton label={t("common.actions", { name: example })}><Ellipsis size={16} /></IconButton></div></Section>
      <Section title={t("gallery.fields")}><div className="grid gap-5 md:grid-cols-2"><TextField label={t("knowledge.name")} defaultValue={example} /><TextField label={t("auth.email")} error={t("auth.emailError")} defaultValue="name@" dir="ltr" /><TextField label={t("knowledge.filter")} type="search" icon={<Search size={14} />} placeholder={t("knowledge.filter")} /><TextArea label={t("workspace.ask")} /></div>
        <div className="flex flex-wrap items-center gap-6"><Checkbox label={t("knowledge.restricted")} checked={checked} onChange={setChecked} /><Switch label={example} checked={on} onChange={setOn} /><Select label={t("knowledge.status")} value={pick} onChange={setPick} options={(["ready", "processing", "failed"] as const).map((v) => ({ value: v, label: t(`knowledge.${v}`) }))} /></div></Section>
      <Section title={t("gallery.floating")}><div className="flex flex-wrap gap-3"><Button onClick={() => setDialog(true)}>{t("gallery.dialog")}</Button><Button onClick={() => setSheet(true)}>{t("gallery.sheet")}</Button><Menu align="start" trigger={<Button>{t("gallery.menu")}</Button>}><MenuItem onSelect={() => toast(example)}>{t("common.archive")}</MenuItem><MenuLine /><MenuItem danger onSelect={() => setDialog(true)}>{t("common.delete")}</MenuItem></Menu><Button onClick={() => toast(example)}>{t("gallery.notify")}</Button></div>
        <Dialog open={dialog} onOpenChange={setDialog} title={t("knowledge.deleteTitle", { name: example })} description={t("knowledge.deleteBody")}><div className="flex flex-wrap justify-end gap-2"><Button variant="quiet" onClick={() => setDialog(false)}>{t("common.cancel")}</Button><Button variant="danger" onClick={() => setDialog(false)}>{t("common.delete")}</Button></div></Dialog>
        <Sheet open={sheet} onOpenChange={setSheet} title={t("evidence.title")}><p className="p-5">{example}</p></Sheet></Section>
      <Section title={t("gallery.data")}><div className="flex flex-wrap gap-6">{(["ready", "processing", "failed"] as const).map((v) => <StatusLabel key={v} status={v}>{t(`knowledge.${v}`)}</StatusLabel>)}</div><Progress label={example} value={64} />
        <dl className="max-w-md divide-y divide-line border-y border-line"><Figure label={t("home.claims")} period={example} value="64%" empty="" /><Figure label={t("home.answerTime")} period={example} value={null} empty={t("common.notConnectedTitle")} /></dl></Section>
      <Section title={t("gallery.charts")}><BarChart title={example} data={[3, 5, 4, 7, 6, 8, 5].map((value, i) => ({ date: `2026-01-0${i + 1}`, value }))} />
        <LineChart title={example} labels={["1", "2", "3", "4"]} series={[{ name: `${example} A`, values: [0.62, 0.7, 0.74, 0.81] }, { name: `${example} B`, values: [0.41, 0.44, 0.52, 0.55] }]} /></Section>
      <Section title={t("gallery.states")}><SkeletonRows rows={3} label={t("states.loading")} /><div className="grid border border-line md:grid-cols-2"><EmptyState title={t("states.emptyTitle")} body={t("states.emptyBody")} action={<Button variant="primary">{t("knowledge.upload")}</Button>} /><ErrorState title={t("states.errorTitle")} body={t("states.errorBody")} action={<Button>{t("states.retry")}</Button>} /><NoAccessState title={t("states.noAccessTitle")} body={t("states.noAccessBody")} /><NotConnectedState title={t("common.notConnectedTitle")} body={t("common.needsServer")} /></div></Section>
    </main>
  );
}
