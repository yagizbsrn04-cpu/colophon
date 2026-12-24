export type Verdict = "supported" | "partial" | "unsupported" | "unchecked";
export type Source = { id: string; document: string; page: number | null; language: string | null; quote: string; verdict: Verdict; href?: string };
/** An answer is a list of paragraphs; a segment with a sourceId is a claim that was checked. */
export type Segment = { text: string; sourceId?: string };
export type Answer = { question: string; language?: string; paragraphs: Segment[][]; sources: Source[] };
export type DocumentStatus = "ready" | "processing" | "failed";
export type DocumentRow = { id: string; name: string; language: string; status: DocumentStatus; restricted: boolean; updated: string; error?: string };
export type Point = { date: string; value: number };
export type Overview = {
  alerts: { id: string; tone: "partial" | "unsupported"; text: string; detail: string; href?: string }[];
  questions: Point[]; medianSeconds: number | null; supportedShare: number | null;
  pipeline: { stage: DocumentStatus; count: number }[];
};
