"""From a question to a checked answer.

1. A follow-up question is completed from the conversation.
2. The search finds passages this person can read. Without any, the model is not asked.
3. The model writes an answer from these passages and names the passage behind each sentence.
4. Every sentence is compared with its passage: numbers by a rule, meaning by a separate question to the model.
   The quote shown is always copied from the document, never written by the model.
"""

import json
import logging
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Literal
from uuid import UUID

import numpy as np
from sqlalchemy import text

from app.core.database import Database, TenantContext
from app.embedding.client import Embedder, EmbeddingUnavailable
from app.ingestion.language import detect_language
from app.llm.client import LanguageModel, ModelUnavailable, OutputInvalid, Usage
from app.retrieval.search import search

from . import prompts
from .text import Claim, is_not_found, missing_numbers, numbers, read_answer, sentences, tokens_about

log = logging.getLogger("app.assistant")
PASSAGES, SOURCE_TOKENS, ANSWER_TOKENS, HISTORY = 8, 4500, 700, 4
Verdict = Literal["supported", "partial", "unsupported", "unchecked"]


@dataclass(slots=True)
class Passage:
    chunk_id: UUID
    document_id: UUID
    title: str
    language: str | None
    ordinal: int
    page_from: int | None
    page_to: int | None
    content: str


@dataclass(slots=True)
class Citation:
    claim: Claim
    passage: Passage
    quote: str
    verdict: Verdict
    score: float | None


@dataclass(slots=True)
class Answer:
    content: str = ""
    citations: list[Citation] = field(default_factory=list)
    found: bool = True
    status: Literal["complete", "stopped", "failed"] = "complete"
    error: str | None = None
    usage: Usage = field(default_factory=Usage)
    stages: dict[str, int] = field(default_factory=dict)


@dataclass(slots=True)
class Event:
    name: Literal["stage", "text", "done"]
    data: Any


class Assistant:
    def __init__(self, db: Database, embedder: Embedder, model: LanguageModel) -> None:
        self.db, self.embedder, self.model = db, embedder, model

    async def answer(
        self,
        context: TenantContext,
        question: str,
        history: list[tuple[str, str]],
        locale: str,
        kb: UUID | None,
        answer: Answer,
    ) -> AsyncIterator[Event]:
        """Yields what a reader can see on the way. `answer` always holds what has been reached so far."""
        clock = time.perf_counter()

        def lap(name: str) -> None:
            nonlocal clock
            now = time.perf_counter()
            answer.stages[name], clock = round((now - clock) * 1000), now

        try:
            yield Event("stage", "searching")
            complete = await self._complete_question(question, history, answer.usage) if history else question
            lap("rewrite")
            passages = await self.passages(context, complete, kb)
            lap("search")
            if not passages:
                answer.found = False
                return
            yield Event("stage", "writing")
            language = detect_language(question) or locale
            turns = prompts.answer(complete, [(p.title, p.content) for p in passages], language)
            raw = shown = ""
            async for piece in self.model.stream(turns, max_tokens=ANSWER_TOKENS, usage=answer.usage):
                raw += piece
                if len(raw.strip()) < 14 and "NOT_FOUND".startswith(raw.strip()[:9].upper()):
                    continue  # do not show the code word while it is being written
                if is_not_found(raw):
                    break
                answer.content = read_answer(_whole_markers(raw), len(passages))[0]
                if answer.content != shown:
                    shown = answer.content
                    yield Event("text", shown)
            lap("write")
            if is_not_found(raw) or not raw.strip():
                answer.found, answer.content = False, ""
                return
            answer.content, claims = read_answer(raw, len(passages))
            yield Event("text", answer.content)
            yield Event("stage", "checking")
            answer.citations = await self.sources(claims, passages)
            for c in answer.citations:
                c.verdict = await self.judge(c.claim.text, c.passage.content, answer.usage)
            if await self.refuses(complete, answer.content, answer.citations, answer.usage):
                answer.found, answer.content, answer.citations = False, "", []
            lap("check")
        except ModelUnavailable as exc:
            log.warning("model unavailable", extra={"error": str(exc)})
            if answer.citations:  # the answer is complete, only the check is missing
                return
            answer.status, answer.error = "failed", "model_unavailable"

    async def _complete_question(self, question: str, history: list[tuple[str, str]], usage: Usage) -> str:
        try:
            found = await self.model.structured(
                prompts.rewrite(history[-HISTORY:], question), prompts.QUESTION, max_tokens=250, usage=usage
            )
        except OutputInvalid:
            return question
        return str(found.get("question") or "").strip() or question

    async def passages(self, context: TenantContext, question: str, kb: UUID | None) -> list[Passage]:
        found = await search(self.db, self.embedder, context, question[:500], kb=kb, document=None, limit=PASSAGES)
        out: list[Passage] = []
        room = SOURCE_TOKENS
        for hit in found.hits:
            r: Any = found.passages[hit.chunk_id]
            content = "\n".join([*r.heading_path, r.content])
            room -= tokens_about(content)
            if room < 0 and out:
                break
            out.append(Passage(r.id, r.document_id, r.title, r.language, r.ordinal, r.page_from, r.page_to, content))
        return out

    async def sources(self, claims: list[Claim], passages: list[Passage]) -> list[Citation]:
        """The sentence of the named passages that is closest to the claim. A claim without a named passage is compared with all."""
        wanted = set().union(*({s - 1 for s in c.sources} or range(len(passages)) for c in claims))
        cut = {
            i: [passages[i].content[a:b] for a, b in sentences(passages[i].content)] or [passages[i].content]
            for i in sorted(wanted)
        }
        quotes = [(i, s) for i, group in cut.items() for s in group]
        vectors = await self._vectors([c.text for c in claims], [s for _, s in quotes])
        out = []
        for n, claim in enumerate(claims):
            allowed = {s - 1 for s in claim.sources} or set(range(len(passages)))
            candidates = [k for k, (i, _) in enumerate(quotes) if i in allowed]
            if vectors is None:
                best, score = candidates[0], None
            else:
                near = vectors[0][n] @ vectors[1][candidates].T
                best, score = candidates[int(near.argmax())], round(float(near.max()), 4)
            passage, quote = passages[quotes[best][0]], quotes[best][1]
            group = cut[quotes[best][0]]
            out.append(Citation(claim, passage, _with_numbers(claim.text, quote, group)[:900], "unchecked", score))
        return out

    async def _vectors(self, claims: list[str], quotes: list[str]) -> tuple[Any, Any] | None:
        async def read(texts: list[str]) -> Any:
            parts: list[str] = []
            for i in range(0, len(texts), 64):
                parts += await self.embedder.embed(texts[i : i + 64], "passage", 60)
            return np.array([[float(x) for x in v[1:-1].split(",")] for v in parts], dtype=np.float32)

        try:
            return await read(claims), await read(quotes)
        except EmbeddingUnavailable:
            return None

    async def refuses(self, question: str, content: str, citations: list[Citation], usage: Usage) -> bool:
        """Small models say "the documents do not mention this" in a sentence instead of the agreed word. Asked only if it can be one."""
        proven = [c for c in citations if c.verdict == "supported" and c.claim.sources]
        if len(citations) > 2 or (len(citations) == 2 and proven):
            return False
        try:
            found = await self.model.structured(
                prompts.refuses(question, content), prompts.REFUSED, max_tokens=30, usage=usage
            )
        except OutputInvalid:
            return False
        return found.get("missing") is True

    async def judge(self, claim: str, evidence: str, usage: Usage) -> Verdict:
        try:
            found = await self.model.structured(
                prompts.judge(claim, evidence), prompts.VERDICT, max_tokens=60, usage=usage
            )
        except OutputInvalid:
            return "unchecked"  # and the others are still checked
        verdict = found.get("verdict")
        if verdict not in ("supported", "partial", "unsupported"):
            return "unchecked"
        if verdict == "supported" and missing_numbers(claim, evidence):
            return "partial"  # a wrong number is the most expensive mistake, so a rule checks it as well
        checked: Verdict = verdict
        return checked


def _with_numbers(claim: str, quote: str, group: list[str]) -> str:
    """A claim with three dates needs the sentences of all three. Those are added, in the order of the document."""
    chosen = {quote}
    for sentence in group:
        missing = missing_numbers(claim, "\n".join(chosen))
        if missing and missing & numbers(sentence):
            chosen.add(sentence)
    return " … ".join(dict.fromkeys(s for s in group if s in chosen))


def _whole_markers(raw: str) -> str:
    """Hides a marker that is still being written: "… notice [1"."""
    at = raw.rfind("[")
    return raw[:at] if at >= 0 and "]" not in raw[at:] and len(raw) - at < 12 else raw


async def store_answer(
    db: Database, context: TenantContext, message_id: UUID, answer: Answer, model: LanguageModel, started: float
) -> None:
    async with db.tenant(context) as c:
        await c.execute(
            text("UPDATE messages SET content = :c, status = :s, found = :f, error = :e WHERE id = :m"),
            {"c": answer.content, "s": answer.status, "f": answer.found, "e": answer.error, "m": message_id},
        )
        for marker, x in enumerate(answer.citations, 1):
            await c.execute(
                text(
                    "INSERT INTO message_citations (org_id, message_id, marker, document_id, chunk_id, quote, verdict, score, claim_start, claim_end, ordinal, page_from, page_to)"
                    " SELECT :o, :m, :n, d.id, :chunk, :q, :v, :score, :a, :b, :ord, :pf, :pt FROM documents d WHERE d.id = :d"
                ),
                {
                    "o": context.org_id, "m": message_id, "n": marker, "d": x.passage.document_id, "chunk": x.passage.chunk_id, "q": x.quote,
                    "v": x.verdict, "score": x.score, "a": x.claim.start, "b": x.claim.end, "ord": x.passage.ordinal,
                    "pf": x.passage.page_from, "pt": x.passage.page_to,
                },
            )  # fmt: skip
        total = round((time.perf_counter() - started) * 1000)
        await c.execute(
            text(
                "INSERT INTO query_events (org_id, user_id, kind, stage_ms, result_count, error, found, claims, supported)"
                " VALUES (:o, :u, 'answer', CAST(:s AS jsonb), :n, :e, :found, :claims, :supported)"
            ),
            {
                "o": context.org_id,
                "u": context.user_id,
                "s": json.dumps(answer.stages | {"total": total}),
                "n": len(answer.citations),
                "e": answer.error,
                "found": answer.found if answer.status == "complete" else None,
                "claims": sum(x.verdict != "unchecked" for x in answer.citations),
                "supported": sum(x.verdict == "supported" for x in answer.citations),
            },
        )
        await c.execute(
            text(
                "INSERT INTO llm_calls (org_id, user_id, purpose, provider, model, input_tokens, output_tokens, cost_usd, latency_ms, error)"
                " VALUES (:o, :u, 'answer', :p, :name, :i, :out, 0, :ms, :e)"
            ),
            {
                "o": context.org_id, "u": context.user_id, "p": model.provider, "name": model.name, "i": answer.usage.input_tokens,
                "out": answer.usage.output_tokens, "ms": total, "e": answer.error,
            },
        )  # fmt: skip
