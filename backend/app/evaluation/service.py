"""Measures the search and the answers with questions whose answers are known.

Preparing questions: passages are drawn from all readable documents, the model writes a question and its answer, and a pair is kept
only if the passage proves the answer. Some questions are written that the documents do not answer.
Measuring: every question goes through the same search and the same answer path as in the workspace.

The same model writes, answers and grades. That finds a search that misses, invented answers and changes between versions. It is not
an independent judgement, which is why numbers are compared by a rule as well and people can add questions of their own.
"""

import json
import logging
import statistics
import time
from collections.abc import Sequence
from typing import Any

from sqlalchemy import Row, text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.assistant import prompts
from app.assistant.service import Answer, Assistant, Passage
from app.assistant.text import missing_numbers, sentences
from app.background import Run, RunGone, Step, context_of
from app.core.database import Database
from app.embedding.client import Embedder
from app.llm.client import LanguageModel, ModelUnavailable, OutputInvalid, Usage

log = logging.getLogger("app.evaluation")
QUESTIONS, UNANSWERED = 12, 3  # one request prepares so many, the second number without an answer
SHORTEST = 150  # characters; a shorter passage holds too little for a question


def same_passage(kept: str, found: str) -> bool:
    """Passages get new ids when a document is processed again, and can be cut a little differently."""
    if kept == found:
        return True
    own = {kept[a:b] for a, b in sentences(kept)}
    other = {found[a:b] for a, b in sentences(found)}
    return bool(own) and len(own & other) * 2 >= len(own)


class Evaluator:
    def __init__(self, db: Database, embedder: Embedder, model: LanguageModel) -> None:
        self.db, self.embedder, self.model = db, embedder, model
        self.assistant = Assistant(db, embedder, model)

    def _step(self, run: Run, stage: str, done: int) -> Step:
        return Step(self.db, "eval_runs", run, stage, done)

    async def run(self, run: Run) -> None:
        async with self.db.tenant(await context_of(self.db, run)) as c:
            row = (
                await c.execute(text("SELECT kind, total, language FROM eval_runs WHERE id = :r"), {"r": run.id})
            ).first()
        if row is None:
            raise RunGone
        figures = await (self._prepare(run, row) if row.kind == "questions" else self._measure(run))
        async with self._step(run, "done", 0) as c:
            await c.execute(
                text(
                    "UPDATE eval_runs SET status = 'complete', stage = NULL, current = total, figures = CAST(:f AS jsonb), lease_until = NULL, finished_at = now() WHERE id = :r"
                ),
                {"f": json.dumps(figures), "r": run.id},
            )

    # ----- Preparing questions -----

    async def _prepare(self, run: Run, row: Row[Any]) -> dict[str, Any]:
        async with self._step(run, "preparing", 0) as c:
            made = (
                await c.execute(
                    text("SELECT kind, count(*) AS n FROM eval_cases WHERE generated_by = :r GROUP BY kind"),
                    {"r": run.id},
                )
            ).all()
            passages = (
                await c.execute(
                    text(
                        # One passage of every document first, then a second one: a long document must not take all the places
                        "SELECT * FROM (SELECT k.document_id, d.title, k.heading_path, k.content, k.page_from,"
                        " row_number() OVER (PARTITION BY k.document_id ORDER BY md5(k.id::text || :seed)) AS turn"
                        " FROM chunks k JOIN documents d ON d.id = k.document_id AND d.current_version_id = k.version_id"
                        " WHERE d.archived_at IS NULL AND length(k.content) >= :short) x"
                        " WHERE NOT EXISTS (SELECT 1 FROM eval_cases e WHERE e.document_id = x.document_id AND e.passage = x.content)"
                        " ORDER BY turn, md5(x.content || :seed) LIMIT :n"
                    ),
                    {"seed": str(run.id), "short": SHORTEST, "n": row.total * 2 + 8},
                )
            ).all()
            known = {r.question.casefold() for r in await c.execute(text("SELECT question FROM eval_cases"))}
        count = {r.kind: r.n for r in made}
        written, beside = count.get("answer", 0), count.get("none", 0)
        wanted = row.total - UNANSWERED
        for p in passages:
            if written >= wanted:
                break
            case = await self._question(p, row.language)
            if case and case[0].casefold() not in known:
                known.add(case[0].casefold())
                async with self._step(run, "preparing", written + 1) as c:
                    await self._add(c, run, "answer", *case, p)
                written += 1
        for i in range(UNANSWERED * 2):
            if beside >= UNANSWERED or not passages:
                break
            question = await self._without_answer(run, passages, i, row.language)
            if question and question.casefold() not in known:
                known.add(question.casefold())
                async with self._step(run, "preparing", written + beside + 1) as c:
                    await self._add(c, run, "none", question, "", None)
                beside += 1
        return {"written": written + beside}

    async def _add(
        self, c: AsyncConnection, run: Run, kind: str, question: str, expected: str, source: Row[Any] | None
    ) -> None:
        await c.execute(
            text(
                "INSERT INTO eval_cases (org_id, user_id, kind, question, expected, generated_by, document_id, passage, page_from)"
                " VALUES (:o, :u, :k, :q, :e, :r, :d, :p, :pf)"
            ),
            {
                "o": run.org_id, "u": run.user_id, "k": kind, "q": question, "e": expected, "r": run.id,
                "d": source.document_id if source else None, "p": source.content if source else None,
                "pf": source.page_from if source else None,
            },
        )  # fmt: skip

    async def _question(self, p: Row[Any], language: str) -> tuple[str, str] | None:
        shown = "\n".join([*p.heading_path, p.content])
        try:
            found = await self.model.structured(
                prompts.ask_from(shown, language), prompts.TEST_QUESTION, max_tokens=400, usage=Usage()
            )
        except OutputInvalid:
            return None
        question, expected = str(found.get("question") or "").strip(), str(found.get("answer") or "").strip()
        if not question or not expected:
            return None
        proven = await self.assistant.judge(f"{question} {expected}", shown, Usage())
        return (question, expected) if proven == "supported" else None

    async def _without_answer(self, run: Run, passages: Sequence[Row[Any]], i: int, language: str) -> str | None:
        some = [passages[(i * 3 + k) % len(passages)] for k in range(min(3, len(passages)))]
        try:
            found = await self.model.structured(
                prompts.ask_beside([(p.title, p.content) for p in some], language),
                prompts.QUESTION,
                max_tokens=250,
                usage=Usage(),
            )
            question = str(found.get("question") or "").strip()[:500]
            if not question:
                return None
            near = await self.assistant.passages(await context_of(self.db, run), question, None)
            if near:
                check = await self.model.structured(
                    prompts.answers(question, [(p.title, p.content) for p in near]),
                    prompts.ANSWERED,
                    max_tokens=30,
                    usage=Usage(),
                )
                if check.get("answered") is not False:
                    return None
                # A question that was called unanswered by mistake would count good answers as invented ones
                answer = Answer()
                async for _ in self.assistant.answer(
                    await context_of(self.db, run), question, [], language, None, answer
                ):
                    pass
                if answer.status == "failed":
                    raise ModelUnavailable(answer.error or "failed")
                if any(x.verdict == "supported" for x in answer.citations):
                    return None
        except OutputInvalid:
            return None
        return question

    # ----- Measuring -----

    async def _measure(self, run: Run) -> dict[str, Any]:
        async with self._step(run, "measuring", 0) as c:
            started = (
                await c.execute(text("SELECT created_at, language FROM eval_runs WHERE id = :r"), {"r": run.id})
            ).one()
            cases = (
                await c.execute(
                    text("SELECT * FROM eval_cases WHERE created_at <= :t ORDER BY created_at, id"),
                    {"t": started.created_at},
                )
            ).all()
            done = {
                r.case_id
                for r in await c.execute(text("SELECT case_id FROM eval_results WHERE run_id = :r"), {"r": run.id})
            }
        for case in cases:
            if case.id not in done:
                result = await self._try(run, case, started.language)
                done.add(case.id)
                async with self._step(run, "measuring", len(done)) as c:
                    await c.execute(
                        text(
                            "INSERT INTO eval_results (org_id, run_id, case_id, place, answer, found, verdict, claims, supported, latency_ms)"
                            # The question may have been deleted while it was being answered
                            " SELECT :o, :r, id, :place, :answer, :found, :verdict, :claims, :supported, :ms FROM eval_cases WHERE id = :c"
                        ),
                        {"o": run.org_id, "r": run.id, "c": case.id, **result},
                    )
        async with self._step(run, "measuring", len(done)) as c:
            rows = (
                await c.execute(
                    text(
                        "SELECT e.kind, e.document_id, r.* FROM eval_results r JOIN eval_cases e ON e.id = r.case_id WHERE r.run_id = :r"
                    ),
                    {"r": run.id},
                )
            ).all()
        return figures(rows)

    async def _try(self, run: Run, case: Row[Any], language: str) -> dict[str, Any]:
        context = await context_of(self.db, run)
        place = None
        if case.document_id:
            found = await self.assistant.passages(context, case.question, None)
            place = next((n for n, p in enumerate(found, 1) if _is(case, p)), None)
        answer, started = Answer(), time.perf_counter()
        async for _ in self.assistant.answer(context, case.question, [], language, None, answer):
            pass
        ms = round((time.perf_counter() - started) * 1000)
        if answer.status == "failed":
            raise ModelUnavailable(answer.error or "failed")
        return {
            "place": place, "answer": answer.content, "found": answer.found, "ms": ms,
            "verdict": await self._grade(case, answer), "claims": sum(x.verdict != "unchecked" for x in answer.citations),
            "supported": sum(x.verdict == "supported" for x in answer.citations),
        }  # fmt: skip

    async def _grade(self, case: Row[Any], answer: Answer) -> str | None:
        if case.kind == "none":
            return "wrong" if answer.found else "correct"
        if not answer.found:
            return "wrong"
        try:
            found = await self.model.structured(
                prompts.compare(case.question, case.expected, answer.content),
                prompts.GRADE,
                max_tokens=30,
                usage=Usage(),
            )
        except OutputInvalid:
            return None  # counted as not graded, never as right
        grade = found.get("grade")
        if grade == "correct" and missing_numbers(case.expected, answer.content):
            return "partial"
        return grade if grade in ("correct", "partial", "wrong") else None


def _is(case: Row[Any], p: Passage) -> bool:
    # The heading stands in front of the text the search returns
    return p.document_id == case.document_id and (
        p.content.endswith(case.passage) or same_passage(case.passage, p.content)
    )


def figures(rows: Sequence[Any]) -> dict[str, Any]:
    """Counts, not percentages: 9 of 12 says how much there is behind it."""
    answerable = [r for r in rows if r.kind == "answer"]
    known = [r for r in answerable if r.document_id]
    none = [r for r in rows if r.kind == "none"]
    graded = [r for r in answerable if r.verdict]
    return {
        "found": [sum(r.place is not None for r in known), len(known)],
        "first": [sum(r.place == 1 for r in known), len(known)],
        "correct": [sum(r.verdict == "correct" for r in graded), len(graded)],
        "partial": sum(r.verdict == "partial" for r in graded),
        "refused": [sum(not r.found for r in none), len(none)],
        "supported": [sum(r.supported for r in rows), sum(r.claims for r in rows)],
        "seconds": round(statistics.median(r.latency_ms for r in rows) / 1000, 1) if rows else None,
    }
