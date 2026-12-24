import { describe, expect, test } from "vitest";
import { toAnswer } from "@/lib/answer";
import { readEvents } from "@/lib/ask";
const cite = (marker: number, claim_start: number, claim_end: number) => ({ marker, claim_start, claim_end, document_id: "d", title: "a.pdf", language: null, ordinal: 4, page_from: 2, page_to: 2, quote: "q", verdict: "supported" as const });
describe("answers", () => {
  test("claims keep their place next to emoji and across lines", () => {
    const content = "👍 It ends in June.\n\n- It costs 40.", a = toAnswer("Q", { id: "m", content, citations: [cite(1, 2, 18), cite(2, 22, 34)] });
    expect(a.paragraphs).toEqual([[{ text: "👍 ", sourceId: undefined }, { text: "It ends in June.", sourceId: "m-1" }], [{ text: "- ", sourceId: undefined }, { text: "It costs 40.", sourceId: "m-2" }]]);
    expect(a.sources[0]).toMatchObject({ page: 2, href: "/knowledge/d?p=4" });
  });
  test("events survive any cut of the stream", () => {
    const whole = 'event: stage\ndata: "writing"\n\nevent: text\ndata: "a\\n\\nb 🙂"\n\n';
    for (let cut = 0; cut <= whole.length; cut++) { const one = readEvents(whole.slice(0, cut)), two = readEvents(one.rest + whole.slice(cut)); expect([...one.events, ...two.events]).toEqual([{ name: "stage", data: "writing" }, { name: "text", data: "a\n\nb 🙂" }]); }
  });
});
