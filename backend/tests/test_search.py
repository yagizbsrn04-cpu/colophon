"""Search through the real API, database and worker. Meaning comes from a stand-in that knows a few concepts."""

import zlib
from collections.abc import AsyncIterator, Sequence
from typing import Any, Literal
from uuid import UUID, uuid4

import files
import httpx
import psycopg
import pytest
from alembic import command
from conftest import Server, settings_for
from fastapi import FastAPI
from test_documents import Place, drain, place  # noqa: F401
from test_identity import app, browser, register  # noqa: F401

from app.embedding.client import EmbeddingUnavailable
from app.embedding.models import MODELS, Model
from app.retrieval import search as engine
from app.retrieval.routes import EXCERPT, excerpt
from app.retrieval.terms import index_terms, marks, query_groups
from app.worker import Worker

CONCEPTS = [
    {"termination", "terminate", "feshetmek", "fesih", "kündigen", "расторгнуть", "解除"},
    {"price", "fiyat", "preis", "цена", "価格"},
    {"holiday", "izin", "urlaub", "отпуск", "休暇"},
]


class Concepts:
    """Not a language model: a vector says which of the concepts above a text contains."""

    def __init__(self) -> None:
        self.on, self.calls, self.name = True, 0, "bge-m3"
        self.chat_percent: int | None = None

    @property
    def model(self) -> Model:
        return MODELS[self.name]

    async def ready(self) -> bool:
        return self.on

    async def embed(self, texts: Sequence[str], kind: Literal["query", "passage"], seconds: float) -> list[str]:
        self.calls += 1
        if not self.on:
            raise EmbeddingUnavailable("off")
        out = []
        for t in texts:
            v = [1.0 if any(w in t.lower() for w in c) else 0.01 for c in CONCEPTS]
            if "loosely" in t.lower():
                v = [0.42, 0.0, 0.0, 0.9]  # near the first concept, but not clearly
            v += [0.0] * (self.model.dimensions - len(v))
            if max(v) <= 0.01:
                v[4 + zlib.crc32(t.encode()) % 300] = 1.0  # some other subject
            size = sum(x * x for x in v) ** 0.5
            out.append("[" + ",".join(str(x / size) for x in v) + "]")
        return out

    async def close(self) -> None: ...


@pytest.fixture
def brain(app: FastAPI) -> Concepts:
    app.state.embedder = Concepts()
    return app.state.embedder


@pytest.fixture
async def worker(server: Server, brain: Concepts) -> AsyncIterator[Worker]:
    w = Worker(settings_for(server, "app_worker", database_pool_size=6), brain)
    yield w
    await w.db.close()


async def ask(client: httpx.AsyncClient, org: str, query: str, **more: Any) -> dict[str, Any]:
    r = await client.post(f"/orgs/{org}/search", json={"query": query, **more})
    assert r.status_code == 200, r.text
    return r.json()


async def add(p: Place, name: str, text: str, **more: Any) -> str:
    r = await p.upload(p.owner, name, text.encode(), **more)
    assert r.status_code == 201, r.text
    return r.json()["id"]


# ----- Words in 13 languages -----


@pytest.mark.parametrize(
    ("language", "text", "query"),
    [
        ("en", "The tenants terminated their contracts", "contract tenant"),
        ("tr", "Kira sözleşmelerinin faturası IŞIK Ltd. adına", "sözleşme fatura ışık"),
        ("tr", "Kira sözleşmesini feshedebilirsiniz", "sozlesme"),
        ("de", "Die Verträge können gekündigt werden", "Vertrag"),
        ("fr", "Les locataires ont signé les contrats", "contrat locataire"),
        ("es", "Los contratos de los inquilinos", "contrato inquilino"),
        ("pl", "Najemcy podpisali umowy", "umowa"),
        ("ru", "Арендаторы подписали договоры", "договор арендатор"),
        ("bg", "Наемателите подписаха договорите", "договор"),
        ("uk", "Орендарі підписали договори", "договорів орендар"),
        ("ar", "وقّع المستأجر على العقد", "عقد مستأجر"),
        ("hi", "किरायेदारों ने अनुबंधों पर हस्ताक्षर किए", "अनुबंध"),
        ("zh", "任何一方均可提前书面通知解除合同", "解除合同"),
        ("ja", "契約はいつでも書面で解除できます", "契約 解除"),
    ],
)
def test_word_forms(language: str, text: str, query: str) -> None:
    terms, length = index_terms(text, language)
    assert length > 2
    groups = query_groups(query, ["en", language, "tr"])
    assert groups and all(g & terms.keys() for g in groups)
    assert len(marks(text, language, frozenset().union(*groups))) >= 1


def test_marks_point_at_the_words() -> None:
    text = "Fesih için 90 gün gerekir. Sözleşmeyi feshedin."
    found = marks(text, "tr", frozenset().union(*query_groups("sozlesme 90", ["tr"])))
    assert [text[a:b] for a, b in found] == ["90", "Sözleşmeyi"]


def test_different_words_stay_different() -> None:
    terms, _ = index_terms("The policy was signed in Berlin", "en")
    assert not any(g & terms.keys() for g in query_groups("police sign-up 2027 Bern", ["en"]) if "sign" not in g)


def test_excerpt_keeps_the_marks() -> None:
    text = "start " + "filler " * 200 + "the contract ends " + "more " * 200
    at = text.index("contract")
    short, places = excerpt(text, [(at, at + 8)])
    assert len(short) <= EXCERPT + 4 and [short[a:b] for a, b in places] == ["contract"]
    assert excerpt("short", []) == ("short", [])
    assert len(excerpt("字" * 2000, [])[0]) <= EXCERPT + 4


# ----- Finding -----


async def test_finds_words_with_page_and_marks(place: Place, worker: Worker) -> None:
    await add(place, "other.txt", "Nothing of interest is written in this small file.")
    r = await place.upload(
        place.owner, "lease.pdf", files.pdf("The supplier may terminate this agreement with written notice.")
    )
    await drain(worker)
    found = await ask(place.owner, place.org, "terminate agreements")
    first = found["results"][0]
    assert (first["document_id"], first["page_from"], first["match"]) == (r.json()["id"], 1, "both")
    assert [first["excerpt"][a:b] for a, b in first["marks"]] == ["terminate", "agreement"]
    assert (found["meaning"], found["waiting"]) == (True, 0)


async def test_finds_the_same_idea_in_another_language(place: Place, worker: Worker) -> None:
    german = await add(place, "de.txt", "Jede Partei kann den Vertrag mit einer Frist von neunzig Tagen kündigen.")
    await add(place, "ja.txt", "休暇は年に二十日です。申請は書面で行います。")
    await drain(worker)
    found = await ask(place.owner, place.org, "feshetmek")
    assert (found["results"][0]["document_id"], found["results"][0]["match"]) == (german, "meaning")


async def test_both_methods_together_beat_one(place: Place, worker: Worker) -> None:
    both = await add(place, "a.txt", "Price list for chairs: the price of model Alba is 45 euro.")
    await add(place, "b.txt", "Der Preis für Tische beträgt 120 Euro und gilt bis Juni.")
    await add(place, "c.txt", "Alba is also the name of a town in Italy, known for truffles.")
    await drain(worker)
    found = await ask(place.owner, place.org, "price Alba")
    assert found["results"][0]["document_id"] == both


async def test_without_the_model_words_still_work(place: Place, worker: Worker, brain: Concepts) -> None:
    brain.on = False
    await add(place, "a.txt", "The deposit is returned within thirty days.")
    await drain(worker)
    found = await ask(place.owner, place.org, "deposit")
    assert (found["meaning"], found["waiting"], found["results"][0]["match"]) == (False, 1, "words")
    brain.on = True  # the model arrives: the waiting job runs without anybody doing anything
    await drain(worker)
    assert (await ask(place.owner, place.org, "deposit"))["waiting"] == 0


async def test_exact_and_approximate_search_agree(
    place: Place, worker: Worker, monkeypatch: pytest.MonkeyPatch
) -> None:
    for i, word in enumerate(["price", "holiday", "termination"] * 3):
        await add(place, f"{i}.txt", f"Note {i} about {word}.")
    await drain(worker)
    exact = [r["document_id"] for r in (await ask(place.owner, place.org, "Urlaub"))["results"]][:3]
    monkeypatch.setattr(engine, "EXACT_LIMIT", 0)
    near = [r["document_id"] for r in (await ask(place.owner, place.org, "Urlaub"))["results"]][:3]
    assert len(exact) == 3 and set(exact) == set(near)


async def test_scope_and_limits(place: Place, worker: Worker) -> None:
    second = await place.base()
    here = await add(place, "a.txt", "Warranty lasts two years.")
    there = await add(place, "b.txt", "Warranty lasts five years.", kb=second)
    await drain(worker)
    all_of = {r["document_id"] for r in (await ask(place.owner, place.org, "warranty"))["results"]}
    assert all_of == {here, there}
    assert {r["document_id"] for r in (await ask(place.owner, place.org, "warranty", kb_id=second))["results"]} == {
        there
    }
    assert {r["document_id"] for r in (await ask(place.owner, place.org, "warranty", document_id=here))["results"]} == {
        here
    }
    assert len((await ask(place.owner, place.org, "warranty", limit=1))["results"]) == 1
    for bad in ({"query": " "}, {"query": "x" * 501}, {"query": "a", "limit": 51}, {"query": "a", "model": "x"}):
        assert (await place.owner.post(f"/orgs/{place.org}/search", json=bad)).status_code == 422


@pytest.mark.parametrize("query", ["%", "'; DROP TABLE chunks; --", "\\", "\u0000x", "😀", "a & b | !c", "?" * 400])
async def test_strange_queries(place: Place, worker: Worker, query: str) -> None:
    r = await place.owner.post(f"/orgs/{place.org}/search", json={"query": query})
    assert r.status_code in (200, 422)


async def test_changes_reach_the_search(place: Place, worker: Worker) -> None:
    doc = await add(place, "a.txt", "The meeting is on Monday.")
    await drain(worker)
    r = await place.owner.post(
        place.at(doc, "/versions"),
        content=b"The meeting is on Friday.",
        headers={"content-type": "application/octet-stream", "x-file-name": "a.txt"},
    )
    assert r.status_code == 201
    assert (await ask(place.owner, place.org, "Monday"))["results"], (
        "the old version answers until the new one is ready"
    )
    await drain(worker)
    texts = [x["excerpt"] for x in (await ask(place.owner, place.org, "meeting"))["results"]]
    assert texts == ["The meeting is on Friday."]
    await place.owner.patch(place.at(doc), json={"archived": True})
    assert (await ask(place.owner, place.org, "meeting"))["results"] == []
    await place.owner.patch(place.at(doc), json={"archived": False})
    await place.owner.delete(place.at(doc))
    assert (await ask(place.owner, place.org, "meeting"))["results"] == []


async def test_reprocessing_makes_new_vectors(place: Place, worker: Worker, admin: psycopg.Connection) -> None:
    doc = await add(place, "a.txt", "The price is fixed.")
    await drain(worker)
    await place.owner.post(place.at(doc, "/reprocess"))
    await drain(worker)
    n = "SELECT (SELECT count(*) FROM chunks WHERE document_id = %s), (SELECT count(*) FROM chunk_embeddings WHERE document_id = %s)"
    assert admin.execute(n, (doc, doc)).fetchone() == (1, 1)


async def test_the_measured_formula_is_the_one_in_the_database(place: Place, worker: Worker, brain: Concepts) -> None:
    """The model comparison ranks by words in Python. It must give the order that people get."""
    from app.embedding.benchmark import bm25

    brain.on = False
    texts = [
        "The tenant pays the rent every month and the rent includes water.",
        "Rent is due.",
        "A long description of the garden, the roof, the cellar and the rent of a parking space for one car near the house.",
        "Tenants may keep a cat.",
        "Heating is paid by the tenant, not by the owner, in every month of the winter.",
    ]
    ids = [await add(place, f"{i}.txt", t) for i, t in enumerate(texts)]
    await drain(worker)
    question = "rent for tenants each month"
    scores = bm25(texts, [question], "en")[0]
    expected = [ids[i] for i in sorted(range(5), key=lambda i: -scores[i]) if scores[i] > 0]
    assert [r["document_id"] for r in (await ask(place.owner, place.org, question))["results"]] == expected
    assert len({round(s, 9) for s in scores}) == 5


async def test_an_unanswered_question_finds_nothing(place: Place, worker: Worker) -> None:
    await add(place, "a.txt", "Projects must be handed in on time. Work that is late does not count.")
    await drain(worker)
    assert (await ask(place.owner, place.org, "mustafa kemal atatürk kimdir"))["results"] == []


async def test_weak_matches_are_marked_and_come_last(place: Place, worker: Worker) -> None:
    loose = await add(place, "a.txt", "A text that is loosely related.")
    clear = await add(place, "b.txt", "Jede Partei darf kündigen.")
    common = await add(place, "c.txt", "The office is in Berlin and the kitchen is on the first floor.")
    await drain(worker)
    found = (await ask(place.owner, place.org, "terminate the zanzibar quagga project"))["results"]
    assert (found[0]["document_id"], found[0]["weak"]) == (clear, False)
    assert {(r["document_id"], r["weak"]) for r in found[1:]} == {(loose, True), (common, True)}
    found = (await ask(place.owner, place.org, "kitchen floor"))["results"]
    assert (found[0]["document_id"], found[0]["weak"]) == (common, False)


async def test_a_new_model_replaces_the_old_vectors(
    place: Place, worker: Worker, brain: Concepts, admin: psycopg.Connection
) -> None:
    """What happens on a computer that ran version 0.7.0."""
    brain.name = "e5-small"
    doc = await add(place, "a.txt", "The price is fixed.")
    await drain(worker)
    brain.name = "bge-m3"
    assert (await ask(place.owner, place.org, "price"))["waiting"] == 1
    async with worker.db.without_tenant() as c:
        await c.exec_driver_sql("SELECT app.enqueue_embeddings(3::smallint)")
    await drain(worker)
    assert (await ask(place.owner, place.org, "preis"))["results"][0]["match"] == "meaning"
    rows = admin.execute("SELECT DISTINCT model_id FROM chunk_embeddings WHERE document_id = %s", (doc,)).fetchall()
    assert rows == [(3,)]


# ----- Permissions -----


@pytest.mark.parametrize("approximate", [False, True])
async def test_nobody_finds_what_they_may_not_read(
    app: FastAPI, place: Place, worker: Worker, monkeypatch: pytest.MonkeyPatch, approximate: bool
) -> None:
    if approximate:
        monkeypatch.setattr(engine, "EXACT_LIMIT", 0)
    secret = await add(place, "salaries.txt", "Termination payment of the director: 90000 zanzibar.")
    closed = await place.base(everyone=False)
    hidden = await add(place, "plan.txt", "Termination of the project zanzibar.", kb=closed)
    openly = await add(place, "open.txt", "Termination needs a letter.")
    await drain(worker)
    r = await place.owner.put(place.at(secret, "/access"), json={"restricted": True, "grants": []})
    assert r.status_code == 204
    assert {x["document_id"] for x in (await ask(place.owner, place.org, "termination"))["results"]} == {
        secret,
        hidden,
        openly,
    }
    for role in ("viewer", "editor", "admin"):
        person = await place.person(role)
        found = await ask(person, place.org, "termination zanzibar")
        assert {x["document_id"] for x in found["results"]} == {openly}, role
        assert (await ask(person, place.org, "zanzibar", document_id=secret))["results"] == []
        assert (await ask(person, place.org, "zanzibar", kb_id=closed))["results"] == []
        assert found["waiting"] == 0
    outsider, foreign, _ = await register(app, "Other")
    assert (await outsider.post(f"/orgs/{place.org}/search", json={"query": "zanzibar"})).status_code == 404
    mine = await ask(outsider, str(foreign), "termination zanzibar", document_id=secret)
    assert mine["results"] == []
    viewer = (await (await place.person("viewer")).get("/me")).json()["id"]
    await place.owner.put(
        place.at(secret, "/access"), json={"restricted": True, "grants": [{"principal_id": viewer, "level": "read"}]}
    )
    found = await ask(await place.person("viewer"), place.org, "zanzibar")
    assert secret in {x["document_id"] for x in found["results"]}


async def test_ranking_does_not_reveal_hidden_documents(place: Place, worker: Worker) -> None:
    """The weight of a word comes from readable documents only, so adding hidden ones changes nothing."""
    for text in ("alpha beta beta", "alpha gamma", "beta gamma gamma"):
        await add(place, f"{uuid4()}.txt", text)
    await drain(worker)
    viewer = await place.person("viewer")
    before = await ask(viewer, place.org, "alpha beta gamma")
    closed = await place.base(everyone=False)
    for i in range(5):
        await add(place, f"{i}.txt", f"alpha alpha hidden {i}", kb=closed)
    await drain(worker)
    assert await ask(viewer, place.org, "alpha beta gamma") == before


async def test_a_read_only_key_may_search_but_not_change(app: FastAPI, place: Place, worker: Worker) -> None:
    doc = await add(place, "a.txt", "Parking costs ten euro.")
    await drain(worker)
    key = (await place.owner.post(f"/orgs/{place.org}/api-keys", json={"name": "k", "access": "read"})).json()["key"]
    client = browser(app, authorization=f"Bearer {key}")
    assert (await ask(client, place.org, "parking"))["results"][0]["document_id"] == doc
    assert (await place.upload(client)).status_code == 403


async def test_the_question_is_not_stored(place: Place, worker: Worker, admin: psycopg.Connection) -> None:
    await ask(place.owner, place.org, "my private question")
    row = admin.execute("SELECT * FROM query_events WHERE org_id = %s", (place.org,)).fetchall()
    assert len(row) == 1 and "private" not in str(row)


# ----- Documents from before this version -----


async def test_old_documents_become_searchable_after_the_update(
    server: Server, admin: psycopg.Connection, place: Place, worker: Worker
) -> None:
    doc = await add(place, "old.txt", "The guarantee covers the price.")
    await drain(worker)
    config = server.alembic()
    command.downgrade(config, "0004")
    command.upgrade(config, "head")
    assert (await ask(place.owner, place.org, "guarantee"))["results"] == []
    await drain(worker)
    async with worker.db.without_tenant() as c:
        await c.exec_driver_sql("SELECT app.enqueue_embeddings(3::smallint)")
        again = (await c.exec_driver_sql("SELECT app.enqueue_embeddings(3::smallint)")).scalar()
    assert again == 0, "documents that already wait are not added twice"
    await drain(worker)
    found = await ask(place.owner, place.org, "guarantee price")
    assert (found["results"][0]["document_id"], found["results"][0]["match"], found["waiting"]) == (doc, "both", 0)
    assert UUID(doc)
