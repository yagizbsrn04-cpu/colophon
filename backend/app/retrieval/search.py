"""Hybrid search. Word search and meaning search each rank passages; the two rankings are then merged.

Both start from the documents this person can read, so neither the results nor the word statistics
say anything about other documents.
"""

import logging
import time
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import Row, text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.database import Database, TenantContext
from app.embedding.client import Embedder, EmbeddingUnavailable
from app.embedding.models import Model

from .terms import marks, query_groups

log = logging.getLogger("app.search")
HALF = 0.5  # a passage with this share of the question, by weight of the words, is a clear match
POOL = 50  # passages each method hands to the merge
RRF = 60  # the usual constant of reciprocal rank fusion
EXACT_LIMIT = (
    5_000  # up to here every readable passage is compared (about 60 ms); above, the approximate index is faster
)
_SCOPE = """scope AS MATERIALIZED (
  SELECT d.id, d.kb_id FROM documents d WHERE d.archived_at IS NULL
    AND (CAST(:kb AS uuid) IS NULL OR d.kb_id = :kb) AND (CAST(:doc AS uuid) IS NULL OR d.id = :doc))"""
_WORDS = f"""
WITH {_SCOPE},
q AS (SELECT * FROM unnest(CAST(:groups AS int[]), CAST(:terms AS text[])) x (g, term)),
hits AS (
  SELECT q.g, t.chunk_id, max(t.tf)::float8 AS tf, min(t.length)::float8 AS length
  FROM q JOIN chunk_terms t ON t.term = q.term AND t.kb_id IN (SELECT kb_id FROM scope)
  WHERE t.document_id IN (SELECT id FROM scope) GROUP BY 1, 2),
stats AS (
  SELECT greatest(sum(v.passages), 1)::float8 AS n, greatest(sum(v.words)::float8 / greatest(sum(v.passages), 1), 1) AS average
  FROM documents d JOIN document_versions v ON v.id = d.current_version_id WHERE d.id IN (SELECT id FROM scope) AND v.words IS NOT NULL),
weights AS (SELECT g, ln(1 + greatest(s.n - count(*) + 0.5, 0.5) / (count(*) + 0.5)) AS weight FROM hits CROSS JOIN stats s GROUP BY g, s.n),
whole AS (  -- the weight of the complete question; a word that stands nowhere counts most
  SELECT coalesce(sum(w.weight), 0) + (:asked - count(w.g)) * ln(1 + (s.n + 0.5) / 0.5) AS weight FROM stats s LEFT JOIN weights w ON true GROUP BY s.n)
SELECT h.chunk_id, sum(w.weight * h.tf * 2.2 / (h.tf + 1.2 * (0.25 + 0.75 * h.length / s.average))) AS score,
  sum(w.weight) / max(o.weight) AS share
FROM hits h JOIN weights w USING (g) CROSS JOIN stats s CROSS JOIN whole o
GROUP BY h.chunk_id ORDER BY score DESC, h.chunk_id LIMIT :n"""
# The right plan depends on how much a person can read, so it is chosen again each time
_PLANNER = text(
    "SELECT set_config('plan_cache_mode', 'force_custom_plan', true), set_config('jit', 'off', true), set_config('work_mem', '32MB', true)"
)


@dataclass(slots=True)
class Hit:
    chunk_id: UUID
    by_words: bool = False
    by_meaning: bool = False
    score: float = 0
    weak: bool = False


@dataclass(slots=True)
class Found:
    hits: list[Hit]
    passages: dict[UUID, Row[tuple[object, ...]]]
    marks: dict[UUID, list[tuple[int, int]]]
    meaning: bool
    waiting: int
    stages: dict[str, int] = field(default_factory=dict)


async def _by_words(c: AsyncConnection, scope: dict[str, object], groups: list[frozenset[str]]) -> dict[UUID, float]:
    pairs = [(i, term) for i, group in enumerate(groups) for term in sorted(group)]
    if not pairs:
        return {}
    values = scope | {"groups": [g for g, _ in pairs], "terms": [t for _, t in pairs], "asked": len(groups), "n": POOL}
    return {r.chunk_id: r.share for r in await c.execute(text(_WORDS), values)}


async def _by_meaning(c: AsyncConnection, scope: dict[str, object], model: Model, vector: str) -> dict[UUID, float]:
    # The model id and its size come from the table in models.py, never from a request
    kind = f"vector({model.dimensions})"
    readable = f"FROM chunk_embeddings WHERE model_id = {model.id} AND document_id IN (SELECT id FROM scope)"
    count = (
        await c.execute(
            text(f"WITH {_SCOPE} SELECT count(*) FROM (SELECT 1 {readable} LIMIT {EXACT_LIMIT + 1}) x"), scope
        )
    ).scalar_one()
    if count <= EXACT_LIMIT:
        query = (
            f"WITH {_SCOPE}, own AS MATERIALIZED (SELECT chunk_id, embedding::{kind} <=> CAST(:v AS {kind}) AS distance {readable})"
            " SELECT chunk_id, 1 - distance AS similarity FROM own ORDER BY distance, chunk_id LIMIT :n"
        )
    else:
        await c.execute(
            text(
                "SELECT set_config('hnsw.iterative_scan', 'relaxed_order', true), set_config('hnsw.ef_search', '100', true)"
            )
        )
        query = (
            f"WITH {_SCOPE}, near AS MATERIALIZED (SELECT chunk_id, embedding::{kind} <=> CAST(:v AS {kind}) AS distance {readable}"
            f" ORDER BY embedding::{kind} <=> CAST(:v AS {kind}) LIMIT :n) SELECT chunk_id, 1 - distance AS similarity FROM near ORDER BY distance, chunk_id"
        )
    return {r.chunk_id: r.similarity for r in await c.execute(text(query), scope | {"v": vector, "n": POOL})}


def merge(words: dict[UUID, float], meaning: dict[UUID, float], model: Model) -> list[Hit]:
    """Reciprocal rank fusion: positions count, because the scores of the two methods cannot be compared.

    There is always a nearest passage, also for a question the documents do not answer. Below the floor of the model a
    passage without a common word is left out. Between the floor and a clear match it is marked as weak and comes last.
    """
    meaning = {c: s for c, s in meaning.items() if s >= model.floor or c in words}
    hits: dict[UUID, Hit] = {}
    for ranking, name in ((words, "by_words"), (meaning, "by_meaning")):
        for position, chunk in enumerate(ranking):
            hit = hits.setdefault(chunk, Hit(chunk))
            setattr(hit, name, True)
            hit.score += 1 / (RRF + position + 1)
    for chunk, hit in hits.items():
        hit.weak = words.get(chunk, 0) < HALF and meaning.get(chunk, 0) < model.clear
        hit.by_meaning = meaning.get(chunk, 0) >= model.floor and hit.by_meaning
    return sorted(hits.values(), key=lambda h: (h.weak, -h.score, str(h.chunk_id)))


async def search(
    db: Database,
    embedder: Embedder,
    context: TenantContext,
    query: str,
    *,
    kb: UUID | None,
    document: UUID | None,
    limit: int,
) -> Found:
    started, stages = time.perf_counter(), {}
    vector = None
    if await embedder.ready():
        try:
            vector = (await embedder.embed([query], "query", 5))[0]
        except EmbeddingUnavailable as exc:
            log.warning("searching by words only", extra={"error": str(exc)})
    stages["embed"] = round((time.perf_counter() - started) * 1000)
    scope: dict[str, object] = {"kb": kb, "doc": document}
    async with db.tenant(context) as c:
        await c.execute(_PLANNER)
        at = time.perf_counter()
        languages = [
            r.language
            for r in await c.execute(
                text(
                    f"WITH {_SCOPE} SELECT DISTINCT v.language FROM document_versions v JOIN documents d ON d.current_version_id = v.id WHERE d.id IN (SELECT id FROM scope)"
                ),
                scope,
            )
        ]
        groups = query_groups(query, languages)
        words = await _by_words(c, scope, groups)
        stages["words"] = round((time.perf_counter() - at) * 1000)
        at = time.perf_counter()
        meaning = await _by_meaning(c, scope, embedder.model, vector) if vector else {}
        waiting = (
            await c.execute(
                text(
                    f"WITH {_SCOPE} SELECT count(*) FROM documents d JOIN document_versions v ON v.id = d.current_version_id"
                    " WHERE d.id IN (SELECT id FROM scope) AND v.passages > 0 AND v.embedded_by IS DISTINCT FROM :m"
                ),
                scope | {"m": embedder.model.id},
            )
        ).scalar_one()
        stages["meaning"] = round((time.perf_counter() - at) * 1000)
        hits = merge(words, meaning, embedder.model)[:limit]
        rows = await c.execute(
            text(
                "SELECT c.id, c.document_id, d.title, d.kb_id, c.ordinal, c.heading_path, c.page_from, c.page_to, c.content, v.language"
                " FROM chunks c JOIN documents d ON d.id = c.document_id JOIN document_versions v ON v.id = c.version_id"
                " WHERE c.id = ANY (CAST(:ids AS uuid[]))"
            ),
            {"ids": [h.chunk_id for h in hits]},
        )
        passages = {r.id: r for r in rows}
    wanted = frozenset().union(*groups) if groups else frozenset()
    found = {i: marks(p.content, p.language, wanted) for i, p in passages.items()}
    stages["total"] = round((time.perf_counter() - started) * 1000)
    return Found([h for h in hits if h.chunk_id in passages], passages, found, vector is not None, waiting, stages)
