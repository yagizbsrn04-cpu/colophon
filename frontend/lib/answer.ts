import type { Schemas } from "./api";
import type { Answer, Segment } from "./types";
/** Turns a stored message into text pieces and sources. The API counts characters, JavaScript counts UTF-16 units, hence the array. */
export function toAnswer(question: string, m: Pick<Schemas["MessageOut"], "id" | "content" | "citations">): Answer {
  const letters = [...m.content], segments: Segment[] = []; let at = 0;
  const add = (to: number, sourceId?: string) => { if (to > at) segments.push({ text: letters.slice(at, to).join(""), sourceId }); at = Math.max(at, to); };
  for (const c of m.citations) { add(c.claim_start); add(c.claim_end, `${m.id}-${c.marker}`); }
  add(letters.length);
  const paragraphs: Segment[][] = [[]];
  for (const s of segments) s.text.split(/\n+/).forEach((text, i) => { if (i) paragraphs.push([]); if (text) paragraphs.at(-1)!.push({ ...s, text }); });
  return {
    question, paragraphs: paragraphs.filter((p) => p.some((s) => s.text.trim())),
    sources: m.citations.map((c) => ({ id: `${m.id}-${c.marker}`, document: c.title, page: c.page_from, language: c.language, quote: c.quote, verdict: c.verdict, href: `/knowledge/${c.document_id}${c.ordinal === null ? "" : `?p=${c.ordinal}`}` })),
  };
}
