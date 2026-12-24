"use client";
import { ArrowUp } from "lucide-react";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { AnswerWithMargin } from "@/components/evidence/answer";
import { PageHeader } from "@/components/shell/app-shell";
import { IconButton } from "@/components/ui/button";
import { useToast } from "@/components/ui/providers";
import type { Answer } from "@/lib/types";

function Composer() {
  const t = useTranslations(), toast = useToast();
  const [text, setText] = useState("");
  const send = () => { if (text.trim()) toast(t("workspace.unavailable")); };
  return (
    <form onSubmit={(e) => { e.preventDefault(); send(); }} className="sticky bottom-0 border-t border-line bg-bg px-5 py-4 md:px-10">
      <div className="mx-auto max-w-[42rem]">
        <div className="flex items-end gap-2 rounded-float border border-line-strong bg-surface p-1.5 ps-4 focus-within:border-accent">
          <textarea value={text} rows={1} aria-label={t("workspace.ask")} placeholder={t("workspace.ask")} onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send(); } }}
            className="field-sizing-content max-h-40 min-h-8 flex-1 resize-none bg-transparent py-1 text-16 outline-none placeholder:text-muted" />
          <IconButton type="submit" label={t("workspace.send")} disabled={!text.trim()} className="bg-accent-fill text-white! hover:bg-accent-fill-hover"><ArrowUp size={16} /></IconButton>
        </div>
        <p className="mt-2 hidden text-13 text-muted md:block">{t("workspace.hint")}</p>
      </div>
    </form>
  );
}
/** The same screen with sample content, for the preview without a server. */
export function SampleWorkspace({ answer }: { answer: Answer }) {
  const t = useTranslations();
  return <><PageHeader title={t("nav.workspace")} /><AnswerWithMargin answer={answer}><Composer /></AnswerWithMargin></>;
}
