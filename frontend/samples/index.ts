/** Invented content. App screens load it only when DESIGN_PREVIEW=1, under a banner; the landing page labels its one example as a sample. */
import type { Locale } from "@/lib/locales";
import type { Answer, DocumentRow, Overview } from "@/lib/types";

export type SampleText = Record<"question" | "c1" | "c2" | "c3" | "c4" | "tail" | "error" | "alert1" | "detail1" | "alert2" | "detail2", string>;
const loadText = async (locale: Locale): Promise<SampleText> => (await import(`./text/${locale}.json`)).default;

export async function getSamples(locale: Locale) {
  const text = await loadText(locale);
  return { answer: answerIn(locale, text), documents: documentsIn(text), overview: overviewIn(text) };
}

/** The question and answer follow the interface language; quotes stay in the language of their document. */
const answerIn = (language: Locale, x: SampleText): Answer => ({
  question: x.question, language,
  paragraphs: [
    [{ text: x.c1, sourceId: "s1" }, { text: " " }, { text: x.c2, sourceId: "s2" }],
    [{ text: x.c3, sourceId: "s3" }, { text: " " }, { text: x.c4, sourceId: "s4" }, { text: ` ${x.tail}` }],
  ],
  sources: [
    { id: "s1", document: "Rahmenvertrag Nordwind.pdf", page: 12, language: "de", verdict: "supported", quote: "Jede Partei kann diesen Vertrag mit einer Frist von 90 Tagen schriftlich kündigen." },
    { id: "s2", document: "Aneks nr 2.docx", page: 3, language: "pl", verdict: "supported", quote: "Rozwiązanie umowy przed 30 czerwca 2027 r. wymaga opłaty w wysokości 4% wartości pozostałych zamówień." },
    { id: "s3", document: "Returns policy.pdf", page: 1, language: "en", verdict: "partial", quote: "Returns of delivered stock are considered case by case." },
    { id: "s4", document: "Service levels 2026.pdf", page: 7, language: "en", verdict: "unsupported", quote: "Two missed deliveries entitle the buyer to a written remedy plan." },
  ],
});
const documentsIn = (x: SampleText): DocumentRow[] => [
  { id: "1", name: "Rahmenvertrag Nordwind.pdf", language: "de", status: "ready", restricted: true, updated: "2026-12-21" },
  { id: "2", name: "Aneks nr 2.docx", language: "pl", status: "ready", restricted: true, updated: "2026-12-21" },
  { id: "3", name: "Service levels 2026.pdf", language: "en", status: "ready", restricted: false, updated: "2026-12-18" },
  { id: "4", name: "Informe de proveedores Q3.xlsx", language: "es", status: "processing", restricted: false, updated: "2026-12-23" },
  { id: "5", name: "سياسة المشتريات.docx", language: "ar", status: "ready", restricted: false, updated: "2026-12-12" },
  { id: "6", name: "品質管理手順書.pdf", language: "ja", status: "failed", restricted: false, updated: "2026-12-23", error: x.error },
  { id: "7", name: "Returns policy.pdf", language: "en", status: "ready", restricted: false, updated: "2026-11-30" },
  { id: "8", name: "Протокол совещания 14 декабря.docx", language: "ru", status: "ready", restricted: true, updated: "2026-12-14" },
];
const overviewIn = (x: SampleText): Overview => ({
  alerts: [
    { id: "a1", tone: "unsupported", text: x.alert1, detail: x.detail1 },
    { id: "a2", tone: "partial", text: x.alert2, detail: x.detail2 },
  ],
  questions: [42, 51, 38, 12, 9, 47, 58, 63, 55, 49, 14, 11, 61, 54].map((value, i) => ({ date: `2026-12-${String(10 + i).padStart(2, "0")}`, value })),
  medianSeconds: 3.4, supportedShare: 0.91,
  pipeline: [{ stage: "ready", count: 1284 }, { stage: "processing", count: 17 }, { stage: "failed", count: 3 }],
});
