"use client";
import { Ellipsis, Lock, Search, Upload } from "lucide-react";
import { useFormatter, useLocale, useTranslations } from "next-intl";
import { useMemo, useState } from "react";
import { PageHeader } from "@/components/shell/app-shell";
import { Button, IconButton } from "@/components/ui/button";
import { StatusLabel } from "@/components/ui/data";
import { Select, TextField } from "@/components/ui/field";
import { Dialog, Menu, MenuItem, MenuLine } from "@/components/ui/overlay";
import { useToast } from "@/components/ui/providers";
import { EmptyState } from "@/components/ui/states";
import type { DocumentRow } from "@/lib/types";

const STATUSES = ["ready", "processing", "failed"] as const;
/** The same screen with sample content, for the preview without a server. */
export function SampleDocuments({ documents }: { documents: DocumentRow[] }) {
  const t = useTranslations(), f = useFormatter(), toast = useToast(), locale = useLocale();
  const names = useMemo(() => new Intl.DisplayNames([locale], { type: "language" }), [locale]);
  const [query, setQuery] = useState(""), [status, setStatus] = useState("all");
  const [removing, setRemoving] = useState<DocumentRow | null>(null), [uploading, setUploading] = useState(false);
  const rows = documents.filter((d) => d.name.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()) && (status === "all" || d.status === status));
  const preview = () => { setRemoving(null); setUploading(false); toast(t("common.previewAction")); };
  const cell = "border-b border-line py-3 pe-4 align-top", head = `${cell} text-13 font-medium text-muted`;
  return (
    <>
      <PageHeader title={t("nav.knowledge")} note={t("knowledge.count", { count: rows.length })}><Button variant="primary" onClick={() => setUploading(true)}><Upload size={14} />{t("knowledge.upload")}</Button></PageHeader>
      <div className="px-5 py-5 md:px-10">
        <div className="mb-3 flex flex-wrap gap-2">
          <div className="min-w-48 flex-1 md:max-w-80"><TextField label={t("knowledge.filter")} hideLabel placeholder={t("knowledge.filter")} type="search" icon={<Search size={14} />} value={query} onChange={(e) => setQuery(e.target.value)} /></div>
          <Select label={t("knowledge.status")} value={status} onChange={setStatus} options={[{ value: "all", label: t("knowledge.allStatuses") }, ...STATUSES.map((s) => ({ value: s, label: t(`knowledge.${s}`) }))]} />
        </div>
        {rows.length === 0 ? <EmptyState title={t("common.noResultsTitle")} body={t("common.noResultsBody")} action={<Button onClick={() => { setQuery(""); setStatus("all"); }}>{t("common.clearFilters")}</Button>} /> : (
          <table className="w-full border-separate border-spacing-0 text-start">
            <thead><tr className="text-start">
              <th scope="col" className={`${head} text-start`}>{t("knowledge.name")}</th><th scope="col" className={`${head} hidden text-start xl:table-cell`}>{t("knowledge.language")}</th>
              <th scope="col" className={`${head} hidden text-start md:table-cell`}>{t("knowledge.status")}</th><th scope="col" className={`${head} hidden text-start xl:table-cell`}>{t("knowledge.access")}</th>
              <th scope="col" className={`${head} hidden text-start md:table-cell`}>{t("knowledge.updated")}</th><td className={`${cell} w-8`} />
            </tr></thead>
            <tbody>{rows.map((d) => {
              const state = <StatusLabel status={d.status}>{t(`knowledge.${d.status}`)}</StatusLabel>;
              return (
                <tr key={d.id} className="hover:bg-surface">
                  <th scope="row" className={`${cell} text-start font-medium`}><bdi className="wrap-anywhere">{d.name}</bdi>
                    {d.error ? <span className="mt-0.5 block font-normal text-muted">{d.error}</span> : null}<span className="mt-1 block text-13 font-normal md:hidden">{state}</span></th>
                  <td className={`${cell} hidden xl:table-cell`}>{names.of(d.language)}</td><td className={`${cell} hidden md:table-cell`}>{state}</td>
                  <td className={`${cell} hidden xl:table-cell`}><span className="inline-flex items-center gap-1.5">{d.restricted ? <Lock size={13} aria-hidden className="text-muted" /> : null}{t(d.restricted ? "knowledge.restricted" : "knowledge.everyone")}</span></td>
                  <td className={`${cell} hidden whitespace-nowrap tabular-nums md:table-cell`}>{f.dateTime(new Date(d.updated), { dateStyle: "medium" })}</td>
                  <td className="border-b border-line py-1.5 align-top"><Menu trigger={<IconButton label={t("common.actions", { name: d.name })}><Ellipsis size={16} /></IconButton>}>
                    <MenuItem onSelect={preview}>{t("common.reprocess")}</MenuItem><MenuItem onSelect={preview}>{t("common.archive")}</MenuItem><MenuLine /><MenuItem danger onSelect={() => setRemoving(d)}>{t("common.delete")}</MenuItem></Menu></td>
                </tr>
              );
            })}</tbody>
          </table>
        )}
      </div>
      <Dialog open={!!removing} onOpenChange={(o) => { if (!o) setRemoving(null); }} title={t("knowledge.deleteTitle", { name: removing?.name ?? "" })} description={t("knowledge.deleteBody")}>
        <div className="flex flex-wrap justify-end gap-2"><Button variant="quiet" onClick={() => setRemoving(null)}>{t("common.cancel")}</Button><Button onClick={preview}>{t("common.archive")}</Button><Button variant="danger" onClick={preview}>{t("common.delete")}</Button></div>
      </Dialog>
      <Dialog open={uploading} onOpenChange={setUploading} title={t("knowledge.upload")}>
        <div onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); preview(); }} className="grid justify-items-start gap-1 rounded-control border border-dashed border-line-strong px-5 py-8"><p className="font-medium">{t("knowledge.dropTitle")}</p><p dir="ltr" className="text-muted">PDF, DOCX, TXT, CSV, XLSX, PPTX</p></div>
      </Dialog>
    </>
  );
}
