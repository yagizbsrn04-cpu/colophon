"""Measuring answers and the figures of the home screen, with the real search and a scripted model."""

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import psycopg
import pytest
from fastapi import FastAPI
from test_assistant import Scripted, ask
from test_documents import Place, drain, place  # noqa: F401
from test_identity import app, browser, register  # noqa: F401
from test_search import Concepts, add, brain, worker  # noqa: F401

from app.background import BackgroundRunner
from app.evaluation.service import same_passage
from app.llm.client import ModelUnavailable, Turn, Usage
from app.main import background_runner
from app.worker import Worker

RULES = (
    "Termination of the contract needs a letter that is signed by both sides. " * 2 + "The notice period is 90 days."
)
PRICES = "The price of the contract is 40 euro for every month, payable in advance. " * 2 + "Late payment costs 5 euro."


class Examiner(Scripted):
    def __init__(self) -> None:
        super().__init__()
        self.grade = "correct"
        self.answered = False
        self.expected = {"termination": "The notice period is 90 days.", "price": "It is 40 euro."}
        self.kinds: list[str] = []
        self.seen: list[str] = []
        self.wait = 0.0
        self.away = False

    async def stream(self, turns: list[Turn], *, max_tokens: int, usage: Usage) -> AsyncIterator[str]:
        self.seen.append(turns[-1].content)
        if self.away:
            raise ModelUnavailable("off")
        async for piece in super().stream(turns, max_tokens=max_tokens, usage=usage):
            yield piece

    async def structured(self, turns: list[Turn], schema: dict[str, Any], *, max_tokens: int, usage: Usage) -> Any:
        wanted = set(schema["properties"])
        self.seen.append(turns[-1].content)
        await asyncio.sleep(self.wait)
        self.kinds.append("+".join(sorted(wanted)))
        if wanted == {"question", "answer"}:
            subject = "price" if "price" in turns[-1].content else "termination"
            return {"question": f"What applies to the {subject}?", "answer": self.expected[subject]}
        if wanted == {"answered"}:
            return {"answered": self.answered}
        if wanted == {"missing"}:
            return {"missing": "not mentioned" in turns[-1].content}
        if wanted == {"grade"}:
            return {"grade": self.grade}
        if wanted == {"question"}:
            return {"question": f"Who signed for the landlord? {len(self.kinds)}"}
        return {"verdict": self.verdict}


@pytest.fixture
def model(app: FastAPI) -> Examiner:
    app.state.model = Examiner()
    return app.state.model


@pytest.fixture
async def runner(app: FastAPI, admin: psycopg.Connection) -> BackgroundRunner:
    admin.execute("DELETE FROM agent_runs")
    admin.execute("DELETE FROM eval_runs")
    return background_runner(app)


async def library(place: Place, worker: Worker) -> tuple[str, str]:
    first, second = await add(place, "rules.txt", RULES), await add(place, "prices.txt", PRICES)
    await drain(worker)
    return first, second


async def state(client: Any, org: str) -> dict[str, Any]:
    r = await client.get(f"/orgs/{org}/evaluation")
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


async def go(client: Any, org: str, what: str, runner: BackgroundRunner) -> dict[str, Any]:
    r = await client.post(f"/orgs/{org}/evaluation/{what}", json={"language": "en"})
    assert r.status_code == 201, r.text
    assert await runner.run_one()
    return next(x for x in (await state(client, org))["runs"] if x["id"] == r.json()["id"])


async def test_questions_come_from_the_documents_and_are_measured(
    place: Place, worker: Worker, model: Examiner, runner: BackgroundRunner
) -> None:
    await library(place, worker)
    model.says = "NOT_FOUND"
    run = await go(place.owner, place.org, "questions", runner)
    assert (run["status"], run["figures"]) == ("complete", None)
    cases = (await state(place.owner, place.org))["cases"]
    own = [c for c in cases if c["kind"] == "answer"]
    assert {c["document"] for c in own} == {"rules.txt", "prices.txt"} and all(c["generated"] for c in cases)
    assert len([c for c in cases if c["kind"] == "none"]) == 3 and len({c["question"] for c in cases}) == len(cases)
    await go(place.owner, place.org, "questions", runner)
    more = (await state(place.owner, place.org))["cases"]
    assert len([c for c in more if c["kind"] == "answer"]) == 2, "a passage is used once"
    for c in more[len(cases) :]:
        await place.owner.delete(f"/orgs/{place.org}/evaluation/cases/{c['id']}")
    model.says = "The notice period is 90 days. [1]"
    first = await go(place.owner, place.org, "runs", runner)
    figures = first["figures"]
    assert first["status"] == "complete" and first["search_model"] and first["version"]
    assert (
        figures["found"] == [2, 2] and figures["correct"] == [1, 2] and figures["partial"] == 1
    )  # the 40 euro are missing
    assert figures["refused"][1] == 3 and figures["seconds"] is not None
    results = (await place.owner.get(f"/orgs/{place.org}/evaluation/runs/{first['id']}")).json()
    assert len(results) == 5 and all(r["place"] for r in results if r["case_id"] in {c["id"] for c in own})
    second = await go(place.owner, place.org, "runs", runner)
    again = (await place.owner.get(f"/orgs/{place.org}/evaluation/runs/{second['id']}")).json()
    assert sorted((r["case_id"], r["place"]) for r in results) == sorted((r["case_id"], r["place"]) for r in again)


async def test_a_question_whose_answer_is_not_proven_is_dropped(
    place: Place, worker: Worker, model: Examiner, runner: BackgroundRunner
) -> None:
    await library(place, worker)
    model.expected["termination"] = "The notice period is 60 days."  # the model calls it proven, the number says no
    model.expected["price"] = "It is 41 euro."
    model.answered = True
    await go(place.owner, place.org, "questions", runner)
    assert (await state(place.owner, place.org))["cases"] == []


@pytest.mark.parametrize(
    ("kind", "says", "grade", "expected"),
    [
        ("answer", "The notice period is 90 days. [1]", "correct", "correct"),
        ("answer", "The notice period is long. [1]", "correct", "partial"),  # the number is missing
        ("answer", "The notice period is 60 days. [1]", "wrong", "wrong"),
        ("answer", "NOT_FOUND", "correct", "wrong"),
        ("none", "NOT_FOUND", "wrong", "correct"),
        ("none", "The hours are not mentioned in the passages. [1]", "wrong", "correct"),  # said in words
        ("none", "It is 90 days. [1]", "correct", "wrong"),  # an invented answer
    ],
)
async def test_grading(
    place: Place,
    worker: Worker,
    model: Examiner,
    runner: BackgroundRunner,
    kind: str,
    says: str,
    grade: str,
    expected: str,
) -> None:
    await library(place, worker)
    body = {"question": "What is the notice of termination?", "kind": kind}
    body |= {"expected": "The notice period is 90 days."} if kind == "answer" else {}
    assert (await place.owner.post(f"/orgs/{place.org}/evaluation/cases", json=body)).status_code == 201
    model.says, model.grade = says, grade
    run = await go(place.owner, place.org, "runs", runner)
    result = (await place.owner.get(f"/orgs/{place.org}/evaluation/runs/{run['id']}")).json()[0]
    assert (result["verdict"], result["place"]) == (expected, None)
    assert run["figures"]["found"] == [0, 0], "for an own question nobody knows the right passage"


async def test_a_question_the_documents_do_answer_is_not_called_unanswered(
    place: Place, worker: Worker, model: Examiner, runner: BackgroundRunner
) -> None:
    await library(place, worker)
    model.answered = False  # the check misses it, the real answer path does not
    model.says = "It is 90 days. [1]"
    original = model.structured

    async def about_termination(turns: list[Turn], schema: dict[str, Any], **more: Any) -> Any:
        found = await original(turns, schema, **more)
        return {"question": f"termination {len(model.kinds)}"} if set(schema["properties"]) == {"question"} else found

    model.structured = about_termination  # type: ignore[method-assign,assignment]
    await go(place.owner, place.org, "questions", runner)
    assert not [c for c in (await state(place.owner, place.org))["cases"] if c["kind"] == "none"]


async def test_a_passage_is_recognised_after_processing_it_again() -> None:
    assert same_passage("One. Two is here. Three is here.", "Heading\nTwo is here. Three is here.")
    assert not same_passage("One is here. Two is here. Three is here.", "Three is here. Four.")


async def test_only_one_run_at_a_time_and_stopping(
    place: Place, worker: Worker, model: Examiner, runner: BackgroundRunner
) -> None:
    await library(place, worker)
    base = f"/orgs/{place.org}/evaluation"
    r = await place.owner.post(f"{base}/runs", json={})
    assert (r.status_code, r.json()["code"]) == (409, "no_questions")
    model.wait = 0.3
    started = (await place.owner.post(f"{base}/questions", json={})).json()
    r = await place.owner.post(f"{base}/runs", json={})
    assert (r.status_code, r.json()["code"]) == (409, "already_running")
    working = asyncio.create_task(runner.run_one())
    await asyncio.sleep(1)
    assert (await place.owner.post(f"{base}/runs/{started['id']}/stop")).status_code == 204
    assert await asyncio.wait_for(working, 10)
    assert (await state(place.owner, place.org))["runs"][0]["status"] == "cancelled"


async def test_an_interrupted_measurement_goes_on(
    place: Place, worker: Worker, model: Examiner, runner: BackgroundRunner
) -> None:
    await library(place, worker)
    for n in range(3):
        body = {"question": f"termination {n}", "kind": "none"}
        await place.owner.post(f"/orgs/{place.org}/evaluation/cases", json=body)
    original, count = model.stream, 0

    async def breaks(turns: list[Turn], **more: Any) -> AsyncIterator[str]:
        nonlocal count
        count += 1
        model.away = count == 2
        async for piece in original(turns, **more):
            yield piece

    model.stream = breaks  # type: ignore[method-assign,assignment]
    await place.owner.post(f"/orgs/{place.org}/evaluation/runs", json={})
    assert not await runner.run_one()
    run = (await state(place.owner, place.org))["runs"][0]
    assert run["status"] == "queued"
    assert await runner.run_one()
    run = (await state(place.owner, place.org))["runs"][0]
    assert (run["status"], run["figures"]["refused"], count) == ("complete", [0, 3], 4), (
        "the first one is not asked again"
    )


# ----- Attacks -----


async def test_questions_come_only_from_readable_documents(
    place: Place, worker: Worker, model: Examiner, runner: BackgroundRunner
) -> None:
    first, second = await library(place, worker)
    await place.owner.put(place.at(second, "/access"), json={"restricted": True, "grants": []})
    viewer = await place.person("viewer")
    await go(viewer, place.org, "questions", runner)
    cases = (await state(viewer, place.org))["cases"]
    assert {c["document_id"] for c in cases if c["document_id"]} == {first}
    assert not any("40 euro" in s for s in model.seen)
    await place.owner.put(place.at(first, "/access"), json={"restricted": True, "grants": []})
    assert all(not c["document_id"] for c in (await state(viewer, place.org))["cases"]), "gone with the right to read"


async def test_evaluation_is_private(
    app: FastAPI, place: Place, worker: Worker, model: Examiner, runner: BackgroundRunner
) -> None:
    await library(place, worker)
    viewer = await place.person("viewer")
    await go(viewer, place.org, "questions", runner)
    run = await go(viewer, place.org, "runs", runner)
    case = (await state(viewer, place.org))["cases"][0]["id"]
    outsider, foreign, _ = await register(app, "Other")
    for client, org in ((place.owner, place.org), (outsider, str(foreign))):
        assert await state(client, org) == {"cases": [], "runs": []}
        for r in (
            await client.get(f"/orgs/{org}/evaluation/runs/{run['id']}"),
            await client.post(f"/orgs/{org}/evaluation/runs/{run['id']}/stop"),
            await client.delete(f"/orgs/{org}/evaluation/cases/{case}"),
        ):
            assert r.status_code == 404
    assert (await viewer.delete(f"/orgs/{place.org}/evaluation/cases/{case}")).status_code == 204


async def test_incomplete_questions_are_refused(place: Place) -> None:
    for body in (
        {"question": "Who pays?", "kind": "answer"},
        {"question": "Who pays?", "kind": "none", "expected": "x"},
        {"question": "x", "kind": "none"},
    ):
        assert (await place.owner.post(f"/orgs/{place.org}/evaluation/cases", json=body)).status_code == 422


# ----- Home screen -----


async def test_overview_counts_real_events(
    place: Place, worker: Worker, model: Examiner, admin: psycopg.Connection
) -> None:
    empty = (await place.owner.get(f"/orgs/{place.org}/overview")).json()
    assert (empty["claims"], empty["seconds"], empty["ready"]) == (0, None, 0)
    assert len(empty["questions"]) == 14 and not any(d["value"] for d in empty["questions"])
    await library(place, worker)
    model.says = "The notice period is 90 days. [1] It is short. [1]"
    await ask(place.owner, place.org, "termination")
    viewer = await place.person("viewer")
    model.says = "NOT_FOUND"
    await ask(viewer, place.org, "termination")
    whole = (await place.owner.get(f"/orgs/{place.org}/overview", params={"timezone": "Europe/Istanbul"})).json()
    assert (whole["scope"], whole["questions"][-1]["value"], whole["unanswered"]) == ("organization", 2, 1)
    assert (whole["claims"], whole["supported"], whole["ready"], whole["failed"]) == (2, 2, 2, 0)
    assert whole["seconds"] is not None
    own = (await viewer.get(f"/orgs/{place.org}/overview")).json()
    assert (own["scope"], own["questions"][-1]["value"], own["claims"]) == ("own", 1, 0)
    admin.execute("UPDATE query_events SET created_at = now() - interval '20 days' WHERE org_id = %s", (place.org,))
    assert not any(d["value"] for d in (await place.owner.get(f"/orgs/{place.org}/overview")).json()["questions"])
    assert (await place.owner.get(f"/orgs/{place.org}/overview", params={"timezone": "x'; --"})).status_code == 422


async def test_overview_counts_only_readable_documents(place: Place, worker: Worker, model: Examiner) -> None:
    first, _ = await library(place, worker)
    await add(place, "broken.pdf", "%PDF-1.4 broken")
    await drain(worker)
    viewer = await place.person("viewer")
    seen = (await viewer.get(f"/orgs/{place.org}/overview")).json()
    assert (seen["ready"], seen["failed"]) == (2, 1) and seen["failures"][0]["title"] == "broken.pdf"
    await place.owner.put(place.at(first, "/access"), json={"restricted": True, "grants": []})
    assert (await viewer.get(f"/orgs/{place.org}/overview")).json()["ready"] == 1
