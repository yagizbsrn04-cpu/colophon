"use client";
import { ArrowUp, History, Plus, Square, Trash2 } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { EvidenceList, EvidenceText } from "@/components/evidence/answer";
import { PageHeader } from "@/components/shell/app-shell";
import { Button, IconButton } from "@/components/ui/button";
import { buttonClass } from "@/components/ui/button-class";
import { Select } from "@/components/ui/field";
import { Sheet } from "@/components/ui/overlay";
import { SkeletonRows } from "@/components/ui/states";
import { toAnswer } from "@/lib/answer";
import { api, type Schemas } from "@/lib/api";
import { ask, type Stage } from "@/lib/ask";
import { useAssistant } from "@/lib/use-assistant";
import { useLocalTime } from "@/lib/use-local-time";
import { useMedia } from "@/lib/use-media";
import { useProblem } from "@/lib/use-problem";
import { useResource } from "@/lib/use-resource";
import { Loaded, useChange, type SettingsProps } from "../settings/shared";

type Message = Schemas["MessageOut"];
type Live = { question: string; text: string; stage: Stage };
type Org = Pick<SettingsProps, "org">;
const ALL = "all";

export function Workspace({ org }: Org) {
  const t = useTranslations(), locale = useLocale(), explain = useProblem(), address = useSearchParams(), id = address.get("c"), wide = useMedia("(min-width: 1200px)");
  const [messages, setMessages] = useState<Message[]>([]), [live, setLive] = useState<Live | null>(null), [failure, setFailure] = useState<{ text: string; question?: string } | null>(null);
  const [selected, setSelected] = useState<string | null>(null), [sheet, setSheet] = useState(false), [history, setHistory] = useState(false), [kb, setKb] = useState(ALL);
  const opened = useRef<string | null>(null), running = useRef<AbortController | null>(null), end = useRef<HTMLDivElement>(null), assistant = useAssistant(org), bases = useResource<Schemas["BaseOut"][]>(`/orgs/${org.id}/knowledge-bases`);
  const load = useCallback(async (conversation: string) => {
    const { messages: all } = await api<Schemas["ConversationDetail"]>("GET", `/orgs/${org.id}/conversations/${conversation}`);
    if (opened.current === conversation) setMessages(all); // another one may be open by now
  }, [org.id]);
  const [loading, setLoading] = useState(false);
  // The address decides which conversation is open. One that was just started here is already on the screen.
  useEffect(() => {
    if (id === opened.current) return;
    const timer = setTimeout(() => {
      running.current?.abort(); opened.current = id; setMessages([]); setLive(null); setFailure(null); setSelected(null);
      if (!id) return;
      setLoading(true); load(id).catch((e: unknown) => setFailure({ text: explain(e) })).finally(() => setLoading(false));
    }, 0);
    return () => clearTimeout(timer);
  }, [id, load, explain]);
  useEffect(() => () => running.current?.abort(), []);
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [live?.question, messages.length]);

  const send = async (question: string) => {
    const control = new AbortController(); running.current = control;
    setFailure(null); setLive({ question, text: "", stage: "searching" });
    let conversation = opened.current;
    try {
      await ask(org.id, { question, language: locale, ...(conversation ? { conversation_id: conversation } : {}), ...(kb === ALL ? {} : { kb_id: kb }) }, control.signal, (e) => {
        if (e.name === "start") { conversation = e.data.conversation_id; opened.current = conversation; window.history.replaceState(null, "", `/workspace?c=${conversation}`); }
        else if (e.name === "stage") setLive((l) => l && { ...l, stage: e.data });
        else if (e.name === "text") setLive((l) => l && { ...l, text: e.data });
      });
      if (conversation) await load(conversation);
    } catch (e) {
      if (control.signal.aborted) { if (running.current === control && conversation) { await new Promise((r) => setTimeout(r, 400)); await load(conversation).catch(() => {}); } }
      else { setFailure({ text: explain(e), question }); assistant.reload(); if (conversation) await load(conversation).catch(() => {}); }
    }
    if (running.current === control) { running.current = null; setLive(null); }
  };
  const pick = (source: string) => { setSelected(source); if (!wide) setSheet(true); };
  const answered = messages.filter((m) => m.role === "assistant"), chosen = answered.find((m) => selected?.startsWith(m.id)) ?? answered.at(-1), sources = chosen ? toAnswer("", chosen).sources : [];
  const readable = (bases.data ?? []).filter((b) => b.level), state = assistant.data, empty = !messages.length && !live && !loading;
  const list = <EvidenceList sources={sources} selected={selected} onSelect={setSelected} />;
  return (
    <>
      <PageHeader title={t("nav.workspace")}>
        <Button variant="quiet" onClick={() => setHistory(true)}><History size={16} aria-hidden />{t("workspace.conversations")}</Button>
        <Link href="/workspace" className={buttonClass("secondary")}><Plus size={16} aria-hidden />{t("workspace.new")}</Link>
      </PageHeader>
      <div className="grid min-h-0 flex-1 xl:grid-cols-[minmax(0,1fr)_22rem]">
        <div className="flex min-h-0 min-w-0 flex-col">
          <div className="flex-1 px-5 py-8 md:px-10"><div className="mx-auto grid max-w-[42rem] gap-10">
            {empty ? <div className="py-10"><h2 className="text-28">{t("workspace.empty")}</h2><p className="mt-3 text-16 text-muted">{t("workspace.emptyBody")}</p></div> : null}
            {loading ? <SkeletonRows rows={4} label={t("states.loading")} /> : null}
            {messages.map((m, i) => (m.role === "assistant" ? <Exchange key={m.id} question={messages[i - 1]?.role === "user" ? messages[i - 1]!.content : ""} m={m} selected={selected} onPick={pick} onAgain={live ? undefined : (q) => void send(q)} /> : null))}
            {live ? <article className="grid gap-4"><Asked>{live.question}</Asked>{live.text ? <p dir="auto" className="text-16 leading-[1.9] whitespace-pre-line wrap-anywhere">{live.text}</p> : null}<p role="status" className="flex items-center gap-2 text-muted"><span aria-hidden className="size-2 animate-pulse rounded-full bg-accent motion-reduce:animate-none" />{t(`workspace.${live.stage}`)}</p></article> : null}
            {failure ? <p role="alert" className="flex flex-wrap items-center gap-3 border-s-2 border-unsupported ps-3">{failure.text}{failure.question ? <Button onClick={() => void send(failure.question!)}>{t("workspace.again")}</Button> : null}</p> : null}
            <div ref={end} />
          </div></div>
          <Composer busy={!!live} ready={state?.state === "ready"} onSend={(q) => void send(q)} onStop={() => running.current?.abort()}
            note={state && state.state !== "ready" ? (state.state === "downloading" ? t("workspace.downloading", { percent: state.percent ?? 0 }) : t("workspace.loading")) : null}>
            {readable.length > 1 ? <Select label={t("kb.label")} value={kb} onChange={setKb} options={[{ value: ALL, label: t("search.all") }, ...readable.map((b) => ({ value: b.id, label: b.name }))]} /> : null}
          </Composer>
        </div>
        <aside aria-label={t("evidence.title")} className="hidden border-s border-line bg-surface xl:block"><h2 className="border-b border-line px-5 py-3 text-14">{t("evidence.title")}</h2>{list}</aside>
      </div>
      {wide ? null : <Sheet open={sheet} onOpenChange={setSheet} title={t("evidence.title")}><EvidenceList revealAtOnce sources={sources} selected={selected} onSelect={setSelected} /></Sheet>}
      <Sheet open={history} onOpenChange={setHistory} title={t("workspace.conversations")}>{history ? <Conversations org={org} open={id} onClose={() => setHistory(false)} /> : null}</Sheet>
    </>
  );
}
const Asked = ({ children }: { children: string }) => <h2 dir="auto" className="text-20 whitespace-pre-line wrap-anywhere">{children}</h2>;

function Exchange({ question, m, selected, onPick, onAgain }: { question: string; m: Message; selected: string | null; onPick: (id: string) => void; onAgain?: (q: string) => void }) {
  const t = useTranslations(), again = question && onAgain ? <Button onClick={() => onAgain(question)}>{t("workspace.again")}</Button> : null;
  return (
    <article className="grid gap-4">
      <Asked>{question}</Asked>
      {!m.found ? <div className="grid justify-items-start gap-2 border-s-2 border-line-strong ps-4"><p className="text-16 font-medium">{t("workspace.notFound")}</p><p className="text-muted">{t("workspace.notFoundBody")}</p><Link href={`/search?q=${encodeURIComponent(question.slice(0, 500))}`} className="text-accent underline underline-offset-4">{t("workspace.search")}</Link></div> : null}
      {m.content ? <EvidenceText answer={toAnswer(question, m)} selected={selected} onSelect={onPick} /> : null}
      {m.status === "stopped" || m.status === "streaming" ? <p className="flex flex-wrap items-center gap-3 text-muted">{t("workspace.stopped")}{again}</p> : null}
      {m.status === "failed" ? <p className="flex flex-wrap items-center gap-3 border-s-2 border-unsupported ps-3">{t("workspace.failed")}{again}</p> : null}
      {m.citations.some((c) => c.verdict !== "unchecked") ? <p className="text-13 text-muted">{t("evidence.checked", { count: m.citations.filter((c) => c.verdict !== "unchecked").length })}{m.model ? <> <bdi>({m.model})</bdi></> : null}</p> : null}
    </article>
  );
}
function Composer({ busy, ready, note, onSend, onStop, children }: { busy: boolean; ready: boolean; note: string | null; onSend: (q: string) => void; onStop: () => void; children?: ReactNode }) {
  const t = useTranslations(), [text, setText] = useState("");
  const send = () => { const q = text.trim(); if (!q || busy || !ready) return; setText(""); onSend(q); };
  return (
    <form onSubmit={(e) => { e.preventDefault(); send(); }} className="sticky bottom-0 border-t border-line bg-bg px-5 py-4 md:px-10">
      <div className="mx-auto max-w-[42rem]">
        {note ? <p role="status" className="mb-3 border-s-2 border-partial ps-3">{note}</p> : null}
        <div className="flex items-end gap-2 rounded-float border border-line-strong bg-surface p-1.5 ps-4 focus-within:border-accent">
          <textarea value={text} rows={1} maxLength={2000} aria-label={t("workspace.ask")} placeholder={t("workspace.ask")} onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send(); } }}
            className="field-sizing-content max-h-40 min-h-8 min-w-0 flex-1 resize-none bg-transparent py-1 text-16 outline-none placeholder:text-muted" />
          {busy ? <IconButton label={t("workspace.stop")} onClick={onStop} className="bg-accent-fill text-white! hover:bg-accent-fill-hover"><Square size={14} fill="currentColor" /></IconButton>
            : <IconButton type="submit" label={t("workspace.send")} disabled={!text.trim() || !ready} className="bg-accent-fill text-white! hover:bg-accent-fill-hover"><ArrowUp size={16} /></IconButton>}
        </div>
        <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-2"><p className="text-13 text-muted">{t("workspace.caution")}</p><div className="ms-auto">{children}</div></div>
      </div>
    </form>
  );
}
function Conversations({ org, open, onClose }: Org & { open: string | null; onClose: () => void }) {
  const t = useTranslations(), when = useLocalTime(), all = useResource<Schemas["ConversationOut"][]>(`/orgs/${org.id}/conversations`), change = useChange(all.reload);
  return (
    <Loaded from={all}>{(rows) => (rows.length ? <ul className="divide-y divide-line">{rows.map((c) => (
      <li key={c.id} className="flex items-start gap-1 py-1 ps-5 pe-3"><Link href={`/workspace?c=${c.id}`} onClick={onClose} aria-current={c.id === open ? "page" : undefined} className="min-w-0 flex-1 py-2 hover:underline"><bdi className="line-clamp-2 wrap-anywhere">{c.title}</bdi><span className="block text-13 text-muted">{when(c.updated_at)}</span></Link>
        <IconButton label={`${t("common.delete")}: ${c.title}`} onClick={() => change(() => api("DELETE", `/orgs/${org.id}/conversations/${c.id}`).then(() => { if (c.id === open) window.history.replaceState(null, "", "/workspace"); }))}><Trash2 size={14} /></IconButton></li>))}</ul>
      : <p className="px-5 py-6 text-muted">{t("workspace.none")}</p>)}</Loaded>
  );
}
