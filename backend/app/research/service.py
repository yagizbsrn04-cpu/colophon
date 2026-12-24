"""From a topic to a report whose every sentence was checked.

1. Look at what the documents say about the topic, then plan two to five questions.
2. Per question: search, write a section from the passages, check every sentence. Without an answer, search once more in other words.
3. Review: at most two further questions, asked once.
4. Write a summary from the supported findings, and check it against the passages behind them.

Every step is stored, so a run that was interrupted goes on where it stopped. The number of steps is fixed from above:
at most seven sections with two searches each.
"""

import json
import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

import numpy as np
from sqlalchemy import Row, text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.assistant import prompts
from app.assistant.service import Assistant, Citation, Passage
from app.assistant.text import is_not_found, read_answer
from app.background import NoAccess, Run, RunGone, Step, context_of
from app.core.database import Database, TenantContext
from app.embedding.client import Embedder, EmbeddingUnavailable
from app.llm.client import LanguageModel, OutputInvalid, Usage

log = logging.getLogger("app.research")
MOST_SECTIONS, SECTION_TOKENS, FINDINGS, SECONDS = 7, 700, 40, 1800
SAME_QUESTION = 0.9  # similarity from which two questions count as one; not measured yet


@dataclass(slots=True)
class Work:
    run: Run
    topic: str
    language: str
    kb: UUID | None
    usage: Usage = field(default_factory=Usage)
    stages: dict[str, int] = field(default_factory=dict)


class Researcher:
    def __init__(self, db: Database, embedder: Embedder, model: LanguageModel) -> None:
        self.db, self.embedder, self.model = db, embedder, model
        self.assistant = Assistant(db, embedder, model)

    async def context(self, run: Run) -> TenantContext:
        return await context_of(self.db, run)

    async def run(self, run: Run) -> None:
        started = time.perf_counter()
        async with self.db.tenant(await self.context(run)) as c:
            row = (
                await c.execute(
                    text("SELECT question, language, kb_id, reviewed FROM agent_runs WHERE id = :r"), {"r": run.id}
                )
            ).first()
        if row is None:
            raise RunGone
        work = Work(run, row.question, row.language, row.kb_id)
        reviewed, late = row.reviewed, False
        try:
            if not await self._sections(run):
                await self._plan(work)
            while not late:
                sections = await self._sections(run)
                waiting = [s for s in sections if s.status == "pending" and s.ordinal]
                if waiting:
                    late = time.perf_counter() - started > SECONDS
                    if not late:
                        await self._section(work, waiting[0])
                elif not reviewed and any(s.status == "done" for s in sections):
                    await self._review(work, sections)
                    reviewed = True
                else:
                    break
            await self._summary(work)
            async with self._step(work, None, None) as c:
                await c.execute(
                    text(
                        "UPDATE agent_runs SET status = :s, stop_reason = :w, lease_until = NULL, finished_at = now() WHERE id = :r"
                    ),
                    {
                        "s": "incomplete" if late else "complete",
                        "w": "time" if late else None,
                        "r": run.id,
                    },
                )
        finally:
            await self._record(work, round((time.perf_counter() - started) * 1000))

    # ----- Storage -----

    def _step(self, work: Work, stage: str | None, current: int | None) -> Step:
        return Step(self.db, "agent_runs", work.run, stage, current)

    async def _sections(self, run: Run) -> Sequence[Row[Any]]:
        async with self.db.tenant(await self.context(run)) as c:
            return (
                await c.execute(
                    text(
                        "SELECT id, ordinal, question, status, content FROM agent_sections WHERE run_id = :r ORDER BY ordinal"
                    ),
                    {"r": run.id},
                )
            ).all()

    async def _add(self, c: AsyncConnection, run: Run, questions: list[str], first: int, follow_up: bool) -> None:
        for i, question in enumerate(questions):
            await c.execute(
                text(
                    "INSERT INTO agent_sections (org_id, run_id, ordinal, question, follow_up) VALUES (:o, :r, :n, :q, :f)"
                ),
                {"o": run.org_id, "r": run.id, "n": first + i, "q": question, "f": follow_up},
            )

    async def _cite(self, c: AsyncConnection, run: Run, section: UUID, citations: list[Citation]) -> None:
        for marker, x in enumerate(citations, 1):
            await c.execute(
                text(
                    "INSERT INTO agent_citations (org_id, section_id, marker, document_id, chunk_id, quote, verdict, score, claim_start, claim_end, ordinal, page_from, page_to)"
                    # The document may have been deleted or closed to this person in the meantime
                    " SELECT :o, :s, :n, d.id, :chunk, :q, :v, :score, :a, :b, :ord, :pf, :pt FROM documents d WHERE d.id = :d"
                ),
                {
                    "o": run.org_id, "s": section, "n": marker, "d": x.passage.document_id, "chunk": x.passage.chunk_id, "q": x.quote,
                    "v": x.verdict, "score": x.score, "a": x.claim.start, "b": x.claim.end, "ord": x.passage.ordinal,
                    "pf": x.passage.page_from, "pt": x.passage.page_to,
                },
            )  # fmt: skip

    async def _record(self, work: Work, total: int) -> None:
        try:
            async with self.db.tenant(await self.context(work.run)) as c:
                own = {"o": work.run.org_id, "u": work.run.user_id}
                await c.execute(
                    text(
                        "INSERT INTO query_events (org_id, user_id, kind, stage_ms) VALUES (:o, :u, 'research', CAST(:s AS jsonb))"
                    ),
                    own | {"s": json.dumps(work.stages | {"total": total})},
                )
                await c.execute(
                    text(
                        "INSERT INTO llm_calls (org_id, user_id, purpose, provider, model, input_tokens, output_tokens, cost_usd, latency_ms)"
                        " VALUES (:o, :u, 'research', :p, :m, :i, :out, 0, :ms)"
                    ),
                    own
                    | {
                        "p": self.model.provider, "m": self.model.name, "i": work.usage.input_tokens,
                        "out": work.usage.output_tokens, "ms": total,
                    },
                )  # fmt: skip
        except NoAccess:
            pass

    # ----- Steps -----

    async def _plan(self, work: Work) -> None:
        async with self._step(work, "planning", None):
            pass
        passages = await self.assistant.passages(await self.context(work.run), work.topic, work.kb)
        if not passages:
            return  # nothing about the topic: the report stays empty and the model is not asked
        title, questions = work.topic, [work.topic]
        try:
            found = await self.model.structured(
                prompts.plan(work.topic, [(p.title, p.content[:350]) for p in passages], work.language),
                prompts.QUESTIONS,
                max_tokens=900,
                usage=work.usage,
            )
            title = str(found["title"]).strip() or title
            questions = await self._new([str(q) for q in found["questions"]], []) or questions
        except (OutputInvalid, KeyError, TypeError):
            log.warning("no usable plan, the topic itself becomes the question")
        async with self._step(work, "planning", None) as c:
            await c.execute(
                text("UPDATE agent_runs SET title = :t WHERE id = :r"), {"t": title[:200], "r": work.run.id}
            )
            await self._add(c, work.run, questions[:5], 1, False)

    async def _new(self, questions: list[str], asked: list[str]) -> list[str]:
        """Without questions that were asked before, also in slightly different words."""
        questions = [q.strip()[:300] for q in questions if q.strip()]
        try:
            vectors = await self.embedder.embed([*asked, *questions], "query", 20) if questions else []
        except EmbeddingUnavailable:
            vectors = []
        read = [np.array(v[1:-1].split(","), dtype=np.float32) for v in vectors]
        kept: list[int] = list(range(len(asked)))
        out: list[str] = []
        for i, question in enumerate(questions, len(asked)):
            if question.casefold() in {q.casefold() for q in [*asked, *out]}:
                continue
            if read and any(float(read[i] @ read[k]) > SAME_QUESTION for k in kept):
                continue
            kept.append(i)
            out.append(question)
        return out

    async def _section(self, work: Work, section: Row[Any]) -> None:
        question, searches, read = section.question, [], set[UUID]()
        content, citations = "", list[Citation]()
        for second in (False, True):
            if second:
                question = await self._rephrase(work, section.question)
                if not question:
                    break
            async with self._step(work, "searching", section.ordinal):
                pass
            searches.append(question)
            passages = await self.assistant.passages(await self.context(work.run), question, work.kb)
            read |= {p.chunk_id for p in passages}
            if not passages:
                continue
            async with self._step(work, "writing", section.ordinal):
                pass
            raw = await self._write(
                work,
                prompts.section(work.topic, section.question, [(p.title, p.content) for p in passages], work.language),
            )
            if not raw.strip() or is_not_found(raw):
                continue
            async with self._step(work, "checking", section.ordinal):
                pass
            content, claims = read_answer(raw, len(passages))
            citations = await self.assistant.sources(claims, passages)
            for c in citations:
                c.verdict = await self.assistant.judge(c.claim.text, c.passage.content, work.usage)
            if not await self.assistant.refuses(section.question, content, citations, work.usage):
                break
            content, citations = "", []
        async with self._step(work, "checking", section.ordinal) as connection:
            await connection.execute(
                text(
                    "UPDATE agent_sections SET status = :s, content = :c, searches = CAST(:q AS text[]), passages = :p WHERE id = :i"
                ),
                {
                    "s": "done" if content else "missing",
                    "c": content,
                    "q": searches,
                    "p": len(read),
                    "i": section.id,
                },
            )
            await self._cite(connection, work.run, section.id, citations)

    async def _rephrase(self, work: Work, question: str) -> str:
        try:
            found = await self.model.structured(
                prompts.rephrase(question), prompts.QUESTION, max_tokens=250, usage=work.usage
            )
        except OutputInvalid:
            return ""
        other = str(found.get("question") or "").strip()
        return "" if other.casefold() == question.casefold() else other

    async def _write(self, work: Work, turns: list[Any]) -> str:
        out = ""
        async for piece in self.model.stream(turns, max_tokens=SECTION_TOKENS, usage=work.usage):
            out += piece
        return out

    async def _review(self, work: Work, sections: Sequence[Row[Any]]) -> None:
        async with self._step(work, "reviewing", None):
            pass
        asked = [s for s in sections if s.ordinal]
        more: list[str] = []
        if room := MOST_SECTIONS - len(asked):
            try:
                found = await self.model.structured(
                    prompts.review(work.topic, [(s.question, s.content) for s in asked], work.language),
                    prompts.MORE_QUESTIONS,
                    max_tokens=300,
                    usage=work.usage,
                )
                more = await self._new([str(q) for q in found["questions"]], [s.question for s in asked])
                more = more[: min(room, 2)]
            except (OutputInvalid, KeyError, TypeError):
                pass  # the report is complete without further questions
        async with self._step(work, "reviewing", None) as c:
            await self._add(c, work.run, more, max(s.ordinal for s in asked) + 1, True)
            await c.execute(text("UPDATE agent_runs SET reviewed = true WHERE id = :r"), {"r": work.run.id})

    async def _summary(self, work: Work) -> None:
        async with self._step(work, "summarizing", 0) as c:
            await c.execute(  # written again after a run was continued, because there are new findings
                text("DELETE FROM agent_sections WHERE run_id = :r AND ordinal = 0"), {"r": work.run.id}
            )
            rows = (
                await c.execute(
                    text(
                        "SELECT s.content, x.claim_start, x.claim_end, x.document_id, d.title, x.chunk_id, x.ordinal, x.page_from, x.page_to, k.content AS passage, v.language"
                        " FROM agent_sections s JOIN agent_citations x ON x.section_id = s.id JOIN documents d ON d.id = x.document_id"
                        " JOIN chunks k ON k.id = x.chunk_id LEFT JOIN document_versions v ON v.id = k.version_id"
                        " WHERE s.run_id = :r AND x.verdict IN ('supported', 'partial') ORDER BY s.ordinal, x.marker LIMIT :n"
                    ),
                    {"r": work.run.id, "n": FINDINGS},
                )
            ).all()
        if len(rows) < 3:
            return  # shorter than a summary would be
        findings = [r.content[r.claim_start : r.claim_end] for r in rows]
        passages = [
            Passage(r.chunk_id, r.document_id, r.title, r.language, r.ordinal, r.page_from, r.page_to, r.passage)
            for r in rows
        ]
        content, claims = read_answer(
            await self._write(work, prompts.summary(work.topic, findings, work.language)), len(findings)
        )
        claims = [c for c in claims if c.sources]
        if not claims or is_not_found(content):
            return
        citations = await self.assistant.sources(claims, passages)
        for x in citations:
            # A sentence of the summary may join several findings, so it is held against all passages behind them
            behind = {passages[n - 1].chunk_id: passages[n - 1].content for n in x.claim.sources[:4]}
            x.verdict = await self.assistant.judge(x.claim.text, "\n\n".join(behind.values()), work.usage)
        async with self._step(work, "summarizing", 0) as connection:
            section = (
                await connection.execute(
                    text(
                        "INSERT INTO agent_sections (org_id, run_id, ordinal, question, status, content) VALUES (:o, :r, 0, :q, 'done', :c) RETURNING id"
                    ),
                    {"o": work.run.org_id, "r": work.run.id, "q": work.topic, "c": content},
                )
            ).scalar_one()
            await self._cite(connection, work.run, section, citations)
