"use client";
import { useTranslations } from "next-intl";
import { useState } from "react";
import type { Answer } from "@/lib/types";
import { EvidenceList, EvidenceText } from "./answer";
/** The product's central idea, working, on the landing page. The content is labelled as a sample. */
export function EvidenceDemo({ answer }: { answer: Answer }) {
  const t = useTranslations();
  const [selected, setSelected] = useState<string | null>(answer.sources[1]?.id ?? null);
  return (
    <div className="grid border-y border-line bg-surface md:grid-cols-[minmax(0,1fr)_minmax(0,24rem)]">
      <div className="px-5 py-10 md:px-10 md:py-14"><p className="mb-6 text-13 text-muted">{t("landing.try")}</p>
        <h2 className="mb-5 max-w-[36rem] text-28">{answer.question}</h2><div className="max-w-[36rem]"><EvidenceText answer={answer} selected={selected} onSelect={setSelected} /></div>
        <p className="mt-6 text-13 text-muted">{t("evidence.sample")}</p></div>
      <div className="border-t border-line md:border-s md:border-t-0"><EvidenceList sources={answer.sources} selected={selected} onSelect={setSelected} /></div>
    </div>
  );
}
