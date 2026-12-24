"use client";
import { useTranslations } from "next-intl";
import { useState, type ReactNode } from "react";
import { useChecks } from "@/components/auth/checks";
import { Button } from "@/components/ui/button";
import { Select, TextField } from "@/components/ui/field";
import { Form } from "@/components/ui/form";
import { Dialog, MenuItem, MenuLine } from "@/components/ui/overlay";
import { api, type Schemas } from "@/lib/api";
import { useResource } from "@/lib/use-resource";
import { Loaded, useChange, type SettingsProps } from "../settings/shared";
import { AccessDialog } from "./access";

export type Doc = Schemas["DocumentOut"];
export type Folder = Schemas["FolderOut"];
type Kind = "rename" | "move" | "tags" | "access" | "delete";
export const stateOf = (d: Pick<Doc, "status">) => (d.status === "ready" || d.status === "failed" ? d.status : "processing");
/** "Contracts / 2026": the way to a folder, so that two folders with one name can be told apart. */
export function folderPath(all: Folder[], id: string | null): Folder[] {
  const path: Folder[] = [];
  for (let at = all.find((f) => f.id === id); at && path.length < 20; at = all.find((f) => f.id === at?.parent_id)) path.unshift(at);
  return path;
}
/** Everything that can be done to a document, for the table and for its own page. */
export function useDocumentActions(org: SettingsProps["org"], after: () => void, onDeleted: () => void) {
  const t = useTranslations(), checks = useChecks(), change = useChange(after), [open, setOpen] = useState<{ kind: Kind; doc: Doc } | null>(null), [folder, setFolder] = useState("");
  const close = () => setOpen(null), at = (d: Doc) => `/orgs/${org.id}/documents/${d.id}`;
  const show = (kind: Kind, doc: Doc) => { setFolder(doc.folder_id ?? ""); setOpen({ kind, doc }); };
  const patch = (d: Doc, body: object) => api("PATCH", at(d), body).then(() => { after(); close(); });
  const items = (d: Doc): ReactNode => !d.can_write ? null : <>
    <MenuItem onSelect={() => show("rename", d)}>{t("doc.rename")}</MenuItem><MenuItem onSelect={() => show("move", d)}>{t("doc.move")}</MenuItem><MenuItem onSelect={() => show("tags", d)}>{t("doc.tags")}</MenuItem><MenuItem onSelect={() => show("access", d)}>{t("doc.access")}</MenuItem>
    {stateOf(d) !== "processing" ? <MenuItem onSelect={() => change(() => api("POST", `${at(d)}/reprocess`))}>{t("common.reprocess")}</MenuItem> : null}
    <MenuItem onSelect={() => change(() => api("PATCH", at(d), { archived: !d.archived }))}>{t(d.archived ? "doc.unarchive" : "common.archive")}</MenuItem><MenuLine /><MenuItem danger onSelect={() => show("delete", d)}>{t("common.delete")}</MenuItem>
  </>;
  const ask = (title: string, children: ReactNode) => <Dialog open onOpenChange={(o) => { if (!o) close(); }} title={title}>{children}</Dialog>;
  const d = open?.doc;
  const dialog = !open || !d ? null
    : open.kind === "rename" ? ask(t("doc.rename"), <Form submit={t("doc.save")} check={checks("name")} onSubmit={({ name }) => patch(d, { title: name })}>{(e) => <TextField label={t("knowledge.name")} name="name" defaultValue={d.title} error={e.name} maxLength={300} />}</Form>)
    : open.kind === "tags" ? ask(t("doc.tags"), <Form submit={t("doc.save")} onSubmit={({ tags = "" }) => patch(d, { tags: [...new Set(tags.split(/[,，、،]/).map((x) => x.trim()).filter(Boolean))] })}>{() => <TextField label={t("doc.tags")} name="tags" hint={t("doc.tagsHint")} defaultValue={d.tags.join(", ")} />}</Form>)
    : open.kind === "move" ? ask(t("doc.move"), <Form submit={t("doc.save")} onSubmit={() => patch(d, { folder_id: folder || null })}>{() => <FolderSelect org={org} kb={d.kb_id} value={folder} onChange={setFolder} />}</Form>)
    : open.kind === "access" ? <AccessDialog document org={org} title={t("doc.access")} path={`${at(d)}/access`} levels={["read", "write"]} onClose={close} onSaved={after} />
    : <Dialog open onOpenChange={(o) => { if (!o) close(); }} title={t("knowledge.deleteTitle", { name: d.title })} description={t("knowledge.deleteBody")}><div className="flex flex-wrap justify-end gap-2"><Button variant="quiet" onClick={close}>{t("common.cancel")}</Button>
        {d.archived ? null : <Button onClick={() => { change(() => api("PATCH", at(d), { archived: true })); close(); }}>{t("common.archive")}</Button>}
        <Button variant="danger" onClick={() => { change(() => api("DELETE", at(d)).then(onDeleted)); close(); }}>{t("common.delete")}</Button></div></Dialog>;
  return { items, dialog, change };
}
function FolderSelect({ org, kb, value, onChange }: { org: SettingsProps["org"]; kb: string; value: string; onChange: (v: string) => void }) {
  const t = useTranslations(), folders = useResource<Folder[]>(`/orgs/${org.id}/knowledge-bases/${kb}/folders`), top = "top";
  return <Loaded from={folders}>{(all) => <Select label={t("doc.folder")} value={value || top} onChange={(v) => onChange(v === top ? "" : v)} options={[{ value: top, label: t("kb.top") }, ...all.map((f) => ({ value: f.id, label: folderPath(all, f.id).map((x) => x.name).join(" / ") })).sort((a, b) => a.label.localeCompare(b.label))]} />}</Loaded>;
}
