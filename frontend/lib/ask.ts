import { ApiError, type Schemas } from "./api";
export type Stage = "searching" | "writing" | "checking";
export type AskEvent = { name: "start"; data: { conversation_id: string; message_id: string } } | { name: "stage"; data: Stage } | { name: "text"; data: string } | { name: "done"; data: Schemas["MessageOut"] };

/** Splits the text of a stream into whole events; what is left over belongs to the next piece. */
export function readEvents(buffer: string): { events: AskEvent[]; rest: string } {
  const blocks = buffer.split("\n\n"), rest = blocks.pop() ?? "";
  const events = blocks.flatMap((block) => {
    const lines = block.split("\n"), name = lines.find((l) => l.startsWith("event: "))?.slice(7), data = lines.find((l) => l.startsWith("data: "))?.slice(6);
    return name && data ? [{ name, data: JSON.parse(data) as unknown } as AskEvent] : [];
  });
  return { events, rest };
}
/** Asks a question and reports every step. Aborting the signal stops the model too. */
export async function ask(org: string, body: Partial<Schemas["Question"]> & { question: string }, signal: AbortSignal, onEvent: (e: AskEvent) => void) {
  let r: Response;
  try { r = await fetch(`/api/v1/orgs/${org}/ask`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body), signal }); }
  catch (e) { if (signal.aborted) throw e; throw new ApiError(0, "unavailable", 0); }
  if (!r.ok || !r.body) throw new ApiError(r.status, await r.json().then((j: { code?: string }) => j.code ?? "failed", () => "failed"), Number(r.headers.get("retry-after")) || 0);
  const reader = r.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "", done = false;
  for (;;) {
    const piece = await reader.read().catch((e: unknown) => { if (signal.aborted) throw e; throw new ApiError(0, "unavailable", 0); });
    if (piece.done) break;
    const { events, rest } = readEvents(buffer + piece.value); buffer = rest;
    for (const e of events) { done ||= e.name === "done"; onEvent(e); }
  }
  if (!done) throw new ApiError(0, "unavailable", 0);
}
