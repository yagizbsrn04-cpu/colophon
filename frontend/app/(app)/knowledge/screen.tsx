"use client";
import { ChevronRight, Ellipsis, Folder as FolderIcon, Lock, Search, Upload, X } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useChecks } from "@/components/auth/checks";
import { PageHeader } from "@/components/shell/app-shell";
import { Button, IconButton } from "@/components/ui/button";
import { Progress, StatusLabel } from "@/components/ui/data";
import { Checkbox, Select, TextField } from "@/components/ui/field";
import { Form } from "@/components/ui/form";
import { Dialog, Menu, MenuItem, MenuLine } from "@/components/ui/overlay";
import { EmptyState, NoAccessState } from "@/components/ui/states";
import { api, type Schemas } from "@/lib/api";
import { joinFacts } from "@/lib/locales";
import { FILE_TYPES } from "@/lib/product";
import { upload } from "@/lib/upload";
import { useLocalTime } from "@/lib/use-local-time";
import { useFileProblem, useProblem } from "@/lib/use-problem";
import { useResource, type Resource } from "@/lib/use-resource";
import { Confirm, isAdmin, Loaded, useChange, type SettingsProps } from "../settings/shared";
import { AccessDialog } from "./access";
import { folderPath, stateOf, useDocumentActions, type Doc, type Folder } from "./actions";

type Base = Schemas["BaseOut"];
type Sending = { id: string; name: string; percent: number; error?: string };
const STATUSES = ["ready", "processing", "failed"] as const;
/** Keeps the open knowledge base and folder in the address, so that back, reload and links work. */
const go = (kb: string, folder?: string) => window.history.pushState(null, "", `/knowledge?${new URLSearchParams({ kb, ...(folder ? { folder } : {}) }).toString()}`);

const cell = "border-b border-line py-3 pe-4 align-top";
/** Asks again every two seconds while a document is being processed. */
function useWatch({ data, reload }: Resource<Schemas["DocumentPage"]>) {
  const working = !!data?.documents.some((d) => stateOf(d) === "processing");
  useEffect(() => { if (!working) return; const timer = setInterval(reload, 2000); return () => clearInterval(timer); }, [working, reload]);
}

export function Knowledge({ org }: SettingsProps) {
  const search = useSearchParams(), bases = useResource<Base[]>(`/orgs/${org.id}/knowledge-bases`);
  return (
    <Loaded from={bases}>{(all) => {
      const base = all.find((b) => b.id === search.get("kb")) ?? all.find((b) => b.level) ?? all[0];
      return base ? <BaseScreen key={base.id} org={org} base={base} all={all} reload={bases.reload} /> : <NoBase org={org} reload={bases.reload} />;
    }}</Loaded>
  );
}
function NoBase({ org, reload }: Pick<SettingsProps, "org"> & { reload: () => void }) {
  const t = useTranslations(), [creating, setCreating] = useState(false), admin = isAdmin(org);
  return <><PageHeader title={t("nav.knowledge")} /><EmptyState title={t("kb.empty")} body={t(admin ? "kb.emptyBody" : "kb.emptyMember")} action={admin ? <Button variant="primary" onClick={() => setCreating(true)}>{t("kb.create")}</Button> : undefined} />{creating ? <CreateBase org={org} onClose={() => setCreating(false)} onCreated={reload} /> : null}</>;
}
function CreateBase({ org, onClose, onCreated }: Pick<SettingsProps, "org"> & { onClose: () => void; onCreated: () => void }) {
  const t = useTranslations(), checks = useChecks(), [everyone, setEveryone] = useState(true);
  return (
    <Dialog open onOpenChange={(o) => { if (!o) onClose(); }} title={t("kb.create")}>
      <Form submit={t("kb.create")} check={checks("name")} onSubmit={async ({ name }) => { const made = await api<Base>("POST", `/orgs/${org.id}/knowledge-bases`, { name, everyone }); go(made.id); onCreated(); onClose(); }}>
        {(e) => <><TextField label={t("knowledge.name")} name="name" error={e.name} maxLength={100} /><Checkbox label={t("kb.everyone")} checked={everyone} onChange={setEveryone} /></>}
      </Form>
    </Dialog>
  );
}
function BaseScreen({ org, base, all, reload }: Pick<SettingsProps, "org"> & { base: Base; all: Base[]; reload: () => void }) {
  const t = useTranslations(), admin = isAdmin(org), change = useChange(reload), checks = useChecks(), picker = useRef<HTMLInputElement>(null), search = useSearchParams(), folder = search.get("folder");
  const [open, setOpen] = useState<"create" | "rename" | "access" | "delete" | "folder" | null>(null), [sending, setSending] = useState<Sending[]>([]), [round, setRound] = useState(0), [over, setOver] = useState(false);
  const explain = useProblem(), close = () => setOpen(null), at = `/orgs/${org.id}/knowledge-bases/${base.id}`, refresh = () => { setRound((n) => n + 1); reload(); };
  const send = async (files: File[]) => {
    const queue = files.map((file) => ({ file, id: crypto.randomUUID() })), set = (id: string, change: Partial<Sending>) => setSending((s) => s.map((x) => (x.id === id ? { ...x, ...change } : x)));
    setSending((s) => [...s.filter((x) => !x.error), ...queue.map(({ file, id }) => ({ id, name: file.name, percent: 0 }))]);
    for (const { file, id } of queue) {
      try { await upload(`${at}/documents${folder ? `?folder_id=${encodeURIComponent(folder)}` : ""}`, file, (percent) => set(id, { percent })); setSending((s) => s.filter((x) => x.id !== id)); refresh(); }
      catch (e) { set(id, { error: explain(e) }); }
    }
  };
  const drop = base.can_write ? {
    onDragOver: (e: React.DragEvent) => { if (e.dataTransfer.types.includes("Files")) { e.preventDefault(); setOver(true); } },
    onDragLeave: (e: React.DragEvent) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setOver(false); },
    onDrop: (e: React.DragEvent) => { if (e.dataTransfer.files.length) { e.preventDefault(); setOver(false); void send([...e.dataTransfer.files]); } },
  } : {};
  return (
    <div {...drop} className="relative flex flex-1 flex-col">
      <PageHeader title={t("nav.knowledge")} note={t("knowledge.count", { count: base.documents })}>
        {base.can_write ? <><input ref={picker} type="file" multiple hidden accept={FILE_TYPES.join(",")} data-testid="files" onChange={(e) => { const files = [...(e.target.files ?? [])]; e.target.value = ""; void send(files); }} /><Button variant="primary" onClick={() => picker.current?.click()}><Upload size={14} />{t("knowledge.upload")}</Button></> : null}
      </PageHeader>
      <div className="flex flex-wrap items-center gap-2 border-b border-line px-5 py-2.5 md:px-10">
        <Select label={t("kb.label")} value={base.id} onChange={(id) => go(id)} options={all.map((b) => ({ value: b.id, label: b.name }))} />
        {admin || base.can_write || base.level === "manage" ? <Menu align="start" trigger={<IconButton label={t("kb.actions")}><Ellipsis size={16} /></IconButton>}>
          {base.can_write ? <MenuItem onSelect={() => setOpen("folder")}>{t("kb.folder")}</MenuItem> : null}
          {admin || base.level === "manage" ? <MenuItem onSelect={() => setOpen("access")}>{t("doc.access")}</MenuItem> : null}
          {admin ? <><MenuItem onSelect={() => setOpen("rename")}>{t("doc.rename")}</MenuItem><MenuItem onSelect={() => setOpen("create")}>{t("kb.create")}</MenuItem><MenuLine /><MenuItem danger onSelect={() => setOpen("delete")}>{t("common.delete")}</MenuItem></> : null}</Menu> : null}
      </div>
      {sending.length ? <ul aria-label={t("doc.uploading")} className="border-b border-line px-5 py-2 md:px-10">{sending.map((s) => (
        <li key={s.id} className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-1 py-1.5"><p className="min-w-0"><bdi className="font-medium wrap-anywhere">{s.name}</bdi>{s.error ? <span role="alert" className="block text-unsupported">{s.error}</span> : null}</p>
          {s.error ? <IconButton label={`${t("common.close")}: ${s.name}`} onClick={() => setSending((all) => all.filter((x) => x.id !== s.id))}><X size={14} /></IconButton> : <span className="text-13 text-muted">{t("doc.uploading")}</span>}
          {s.error ? null : <div className="col-span-2"><Progress label={s.name} value={s.percent} /></div>}</li>))}</ul> : null}
      {base.level ? <Contents key={folder ?? ""} org={org} base={base} folder={folder} round={round} refresh={refresh} /> : <NoAccessState title={t("states.noAccessTitle")} body={t("kb.manageOnly")} />}
      {over ? <div aria-hidden className="pointer-events-none absolute inset-2 z-30 grid place-items-center rounded-float border-2 border-dashed border-accent bg-surface/90"><p className="text-20 font-medium">{t("knowledge.dropTitle")}</p></div> : null}
      {open === "create" ? <CreateBase org={org} onClose={close} onCreated={reload} /> : null}
      {open === "rename" ? <Dialog open onOpenChange={(o) => { if (!o) close(); }} title={t("doc.rename")}><Form submit={t("doc.save")} check={checks("name")} onSubmit={async ({ name }) => { await api("PATCH", at, { name }); reload(); close(); }}>{(e) => <TextField label={t("knowledge.name")} name="name" defaultValue={base.name} error={e.name} maxLength={100} />}</Form></Dialog> : null}
      {open === "folder" ? <Dialog open onOpenChange={(o) => { if (!o) close(); }} title={t("kb.folder")}><Form submit={t("doc.save")} check={checks("name")} onSubmit={async ({ name }) => { await api("POST", `${at}/folders`, { name, parent_id: folder }); refresh(); close(); }}>{(e) => <TextField label={t("knowledge.name")} name="name" error={e.name} maxLength={100} />}</Form></Dialog> : null}
      {open === "access" ? <AccessDialog org={org} title={t("doc.access")} path={`${at}/access`} levels={["read", "write", "manage"]} onClose={close} onSaved={refresh} /> : null}
      {open === "delete" ? <Confirm title={t("knowledge.deleteTitle", { name: base.name })} body={t("kb.deleteBody")} action={t("common.delete")} onClose={close} onConfirm={() => change(() => api("DELETE", at).then(() => window.history.replaceState(null, "", "/knowledge")))} /> : null}
    </div>
  );
}
function Contents({ org, base, folder, round, refresh }: Pick<SettingsProps, "org"> & { base: Base; folder: string | null; round: number; refresh: () => void }) {
  const t = useTranslations();
  const [query, setQuery] = useState(""), [asked, setAsked] = useState(""), [status, setStatus] = useState("all"), [tag, setTag] = useState(""), [archived, setArchived] = useState(false);
  useEffect(() => { const timer = setTimeout(() => setAsked(query.trim()), 250); return () => clearTimeout(timer); }, [query]);
  const filtered = !!asked || status !== "all" || !!tag || archived;
  const address = `/orgs/${org.id}/documents?${new URLSearchParams({ kb_id: base.id, limit: "50", ...(asked ? { q: asked } : {}), ...(status !== "all" ? { status } : {}), ...(tag ? { tag } : {}), ...(archived ? { archived: "true" } : {}), ...(filtered ? {} : folder ? { folder_id: folder } : { root_only: "true" }) }).toString()}`;
  const list = useResource<Schemas["DocumentPage"]>(address), folders = useResource<Folder[]>(`/orgs/${org.id}/knowledge-bases/${base.id}/folders`), tags = useResource<string[]>(`/orgs/${org.id}/tags`), change = useChange(refresh);
  const reload = () => { list.reload(); folders.reload(); tags.reload(); };
  useEffect(() => { if (round) reload(); }, [round]); // eslint-disable-line react-hooks/exhaustive-deps -- only a new round asks again
  const actions = useDocumentActions(org, refresh, () => {});
  useWatch(list);
  const head = `${cell} text-13 font-medium text-muted`, way = folderPath(folders.data ?? [], folder), clear = () => { setQuery(""); setAsked(""); setStatus("all"); setTag(""); setArchived(false); };
  return (
    <div className="px-5 py-5 md:px-10">
      {way.length && !filtered ? <nav aria-label={t("doc.folder")} className="mb-3 flex flex-wrap items-center gap-1"><Button variant="quiet" className="-ms-2 px-2" onClick={() => go(base.id)}>{t("kb.top")}</Button>{way.map((f, i) => <span key={f.id} className="flex items-center gap-1"><ChevronRight size={14} aria-hidden className="text-muted rtl:rotate-180" />{i === way.length - 1 ? <span aria-current="page" className="px-2 font-medium wrap-anywhere"><bdi>{f.name}</bdi></span> : <Button variant="quiet" className="px-2" onClick={() => go(base.id, f.id)}><bdi>{f.name}</bdi></Button>}</span>)}</nav> : null}
      <div className="mb-3 flex flex-wrap items-center gap-x-3 gap-y-2">
        <div className="min-w-48 flex-1 md:max-w-80"><TextField label={t("knowledge.filter")} hideLabel placeholder={t("knowledge.filter")} type="search" icon={<Search size={14} />} value={query} maxLength={200} onChange={(e) => setQuery(e.target.value)} /></div>
        <Select label={t("knowledge.status")} value={status} onChange={setStatus} options={[{ value: "all", label: t("knowledge.allStatuses") }, ...STATUSES.map((s) => ({ value: s, label: t(`knowledge.${s}`) }))]} />
        {tags.data?.length ? <Select label={t("doc.tags")} value={tag || ","} onChange={(v) => setTag(v === "," ? "" : v)} options={[{ value: ",", label: t("doc.allTags") }, ...tags.data.map((x) => ({ value: x, label: x }))]} /> : null}
        <Checkbox label={t("doc.archive")} checked={archived} onChange={setArchived} />
      </div>
      <Loaded from={list}>{(page) => {
        const inside = filtered ? [] : (folders.data ?? []).filter((f) => f.parent_id === folder), docs = page.documents;
        if (!docs.length && !inside.length) return filtered ? <EmptyState title={t("common.noResultsTitle")} body={t("common.noResultsBody")} action={<Button onClick={clear}>{t("common.clearFilters")}</Button>} /> : <EmptyState title={t("doc.none")} body={base.can_write ? `${t("knowledge.dropTitle")}: PDF, DOCX, XLSX, PPTX, TXT, CSV` : t("doc.noneReader")} />;
        return <table className="w-full border-separate border-spacing-0 text-start">
          <thead><tr><th scope="col" className={`${head} text-start`}>{t("knowledge.name")}</th><th scope="col" className={`${head} hidden text-start xl:table-cell`}>{t("knowledge.language")}</th><th scope="col" className={`${head} hidden text-start md:table-cell`}>{t("knowledge.status")}</th><th scope="col" className={`${head} hidden text-start xl:table-cell`}>{t("knowledge.access")}</th><th scope="col" className={`${head} hidden text-start md:table-cell`}>{t("doc.added")}</th><td className={`${cell} w-8`} /></tr></thead>
          <tbody>
            {inside.map((f) => <tr key={f.id} className="hover:bg-surface"><th scope="row" className={`${cell} text-start font-medium`}><button type="button" onClick={() => go(base.id, f.id)} className="flex items-start gap-2 text-start hover:underline"><FolderIcon size={16} aria-hidden className="mt-0.5 shrink-0 text-muted" /><bdi className="wrap-anywhere">{f.name}</bdi></button></th>{["xl", "md", "xl", "md"].map((from, i) => <td key={i} className={`${cell} hidden ${from === "md" ? "md:table-cell" : "xl:table-cell"}`} />)}
              <td className="border-b border-line py-1.5 align-top">{base.can_write ? <Menu trigger={<IconButton label={t("common.actions", { name: f.name })}><Ellipsis size={16} /></IconButton>}><MenuItem danger onSelect={() => change(() => api("DELETE", `/orgs/${org.id}/folders/${f.id}`))}>{t("common.delete")}</MenuItem></Menu> : null}</td></tr>)}
            <Rows documents={docs} menu={actions.items} />{page.next_cursor ? <MoreRows key={address} address={address} cursor={page.next_cursor} round={round} menu={actions.items} /> : null}
          </tbody></table>;
      }}</Loaded>
      {actions.dialog}
    </div>
  );
}
type RowProps = { menu: (d: Doc) => ReactNode };
function Rows({ documents, menu }: RowProps & { documents: Doc[] }) {
  const t = useTranslations(), locale = useLocale(), when = useLocalTime(), explain = useFileProblem(), languages = useMemo(() => new Intl.DisplayNames([locale], { type: "language" }), [locale]);
  return documents.map((d) => {
    const state = <StatusLabel status={stateOf(d)}>{t(`knowledge.${stateOf(d)}`)}</StatusLabel>;
    return (
      <tr key={d.id} className="hover:bg-surface">
        <th scope="row" className={`${cell} text-start font-medium`}><Link href={`/knowledge/${d.id}`} className="hover:underline"><bdi className="wrap-anywhere">{d.title}</bdi></Link>
          {d.tags.length ? <span className="block text-13 font-normal text-muted"><bdi>{joinFacts(locale, d.tags)}</bdi></span> : null}{d.error ? <span className="mt-0.5 block font-normal text-muted">{explain(d.error) ?? t("file.internal")}</span> : null}<span className="mt-1 block text-13 font-normal md:hidden">{state}</span></th>
        <td className={`${cell} hidden xl:table-cell`}>{d.language ? languages.of(d.language) : null}</td><td className={`${cell} hidden md:table-cell`}>{state}</td>
        <td className={`${cell} hidden xl:table-cell`}>{d.restricted ? <span className="inline-flex items-center gap-1.5"><Lock size={13} aria-hidden className="text-muted" />{t("knowledge.restricted")}</span> : null}</td>
        <td className={`${cell} hidden whitespace-nowrap tabular-nums md:table-cell`}>{when(d.created_at, false)}</td>
        <td className="border-b border-line py-1.5 align-top">{d.can_write ? <Menu trigger={<IconButton label={t("common.actions", { name: d.title })}><Ellipsis size={16} /></IconButton>}>{menu(d)}</Menu> : null}</td>
      </tr>);
  });
}
/** Each further page loads and refreshes on its own, so the rows above it stay where they are. */
function MoreRows({ address, cursor, round, menu }: RowProps & { address: string; cursor: string; round: number }) {
  const t = useTranslations(), [open, setOpen] = useState(false);
  return open ? <NextPage {...{ address, cursor, round, menu }} /> : <tr><td colSpan={6} className="py-4"><Button onClick={() => setOpen(true)}>{t("audit.more")}</Button></td></tr>;
}
function NextPage({ address, cursor, round, menu }: RowProps & { address: string; cursor: string; round: number }) {
  const list = useResource<Schemas["DocumentPage"]>(`${address}&cursor=${encodeURIComponent(cursor)}`), { reload, data } = list;
  useWatch(list); useEffect(() => { if (round) reload(); }, [round, reload]);
  return data ? <><Rows documents={data.documents} menu={menu} />{data.next_cursor ? <MoreRows address={address} cursor={data.next_cursor} round={round} menu={menu} /> : null}</> : <tr><td colSpan={6} className="py-4"><Loaded from={list}>{() => null}</Loaded></td></tr>;
}
