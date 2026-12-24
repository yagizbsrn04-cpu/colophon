"""Documents from upload to deletion, through the real API and the real worker, and attacks on them."""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from urllib.parse import quote
from uuid import uuid4

import files
import httpx
import psycopg
import pytest
from conftest import STORAGE, Server, settings_for
from fastapi import FastAPI
from test_identity import app, browser, join, register  # noqa: F401

from app.worker import Worker

Client = httpx.AsyncClient


@pytest.fixture(scope="module")
async def worker(server: Server) -> AsyncIterator[Worker]:
    w = Worker(settings_for(server, "app_worker", database_pool_size=6))
    yield w
    await w.db.close()


class Place:
    """An organization with one open knowledge base and people in every role."""

    def __init__(self, app: FastAPI, owner: Client, org: str) -> None:
        self.app, self.owner, self.org, self.kb = app, owner, org, ""
        self.people: dict[str, tuple[Client, str]] = {}

    async def person(self, role: str) -> Client:
        if role not in self.people:
            self.people[role] = await join(self.app, self.owner, self.org, role.split("-")[0])
        return self.people[role][0]

    async def base(self, everyone: bool = True) -> str:
        r = await self.owner.post(
            f"/orgs/{self.org}/knowledge-bases", json={"name": f"B {uuid4().hex[:6]}", "everyone": everyone}
        )
        return r.json()["id"]

    async def upload(
        self, client: Client, name: str = "note.txt", data: bytes | None = None, kb: str | None = None, **params: Any
    ) -> httpx.Response:
        data = f"A note about delivery {uuid4()}".encode() if data is None else data
        return await client.post(
            f"/orgs/{self.org}/knowledge-bases/{kb or self.kb}/documents",
            content=data,
            params=params,
            headers={"content-type": "application/octet-stream", "x-file-name": quote(name)},
        )

    def at(self, document: str, rest: str = "") -> str:
        return f"/orgs/{self.org}/documents/{document}{rest}"


@pytest.fixture
async def place(app: FastAPI) -> Place:
    owner, org, _ = await register(app)
    p = Place(app, owner, str(org))
    p.kb = await p.base()
    return p


async def drain(worker: Worker) -> None:
    while await worker.run_one():
        pass


def stored(org: str) -> list[Path]:
    return [f for f in (STORAGE / org).rglob("*") if f.is_file()] if (STORAGE / org).exists() else []


# ----- The normal way -----


@pytest.mark.parametrize(
    ("name", "data", "language", "expected"),
    [
        ("Sözleşme.docx", files.docx(), "tr", "feshedebilir"),
        ("Liste.xlsx", files.xlsx(), None, "Nordwind"),
        ("Итоги.pptx", files.pptx(), "ru", "Выручка"),
        ("a.pdf", files.pdf("The supplier may end this agreement with written notice."), "en", "written notice"),
        ("契約.txt", "契約は書面で解除できる。通知は三十日前までに行う。".encode(), "ja", "書面"),
        ("t.csv", b"name,amount\nNordwind,12\n", None, "Nordwind | 12"),
    ],
    ids=["docx", "xlsx", "pptx", "pdf", "txt", "csv"],
)
async def test_every_type_becomes_readable(
    place: Place, worker: Worker, name: str, data: bytes, language: str | None, expected: str
) -> None:
    made = (await place.upload(place.owner, name, data)).json()
    assert (made["title"], made["status"], made["can_write"]) == (name, "queued", True)
    await drain(worker)
    done = (await place.owner.get(place.at(made["id"]))).json()
    assert (done["status"], done["version"]) == ("ready", 1)
    if language:
        assert done["language"] == language
    text = (await place.owner.get(place.at(made["id"], "/text"))).json()
    assert expected in " ".join(p["content"] for p in text["passages"])
    version = (await place.owner.get(place.at(made["id"], "/versions"))).json()[0]
    file = await place.owner.get(place.at(made["id"], f"/versions/{version['id']}/file"))
    assert (
        file.content == data
        and file.headers["content-disposition"].startswith("attachment")
        and "sandbox" in file.headers["content-security-policy"]
    )


async def test_versions_replace_and_come_back(place: Place, worker: Worker) -> None:
    d = (await place.upload(place.owner, "p.txt", b"The first text about apples and pears.")).json()["id"]
    await drain(worker)
    put = lambda data: place.owner.post(
        place.at(d, "/versions"),
        content=data,
        headers={"content-type": "application/octet-stream", "x-file-name": "p.txt"},
    )  # noqa: E731
    text = lambda: place.owner.get(place.at(d, "/text"))  # noqa: E731
    assert (await put(b"The second text about plums and cherries.")).json()["version"] == 2
    assert "apples" in (await text()).text  # the old version answers until the new one is ready
    await drain(worker)
    assert "plums" in (await text()).text and "apples" not in (await text()).text
    assert (await put(b"The second text about plums and cherries.")).json()["code"] == "duplicate_file"
    assert (await put(files.pdf("x"))).json()["code"] == "file_mismatch"
    broken = await place.owner.post(
        place.at(d, "/versions"),
        content=b"%PDF-1.7 broken",
        headers={"content-type": "application/octet-stream", "x-file-name": "p.pdf"},
    )
    assert broken.status_code == 201
    await drain(worker)
    state = (await place.owner.get(place.at(d))).json()
    assert (state["status"], state["error"]) == ("failed", "damaged") and "plums" in (
        await text()
    ).text  # still searchable
    first = (await place.owner.get(place.at(d, "/versions"))).json()[-1]["id"]
    assert (await place.owner.post(place.at(d, f"/versions/{first}/restore"))).json()["version"] == 4
    await drain(worker)
    assert "apples" in (await text()).text
    assert [v["current"] for v in (await place.owner.get(place.at(d, "/versions"))).json()] == [
        True,
        False,
        False,
        False,
    ]


async def test_versions_finishing_out_of_order(place: Place, worker: Worker) -> None:
    d = (await place.upload(place.owner, "p.txt", b"Old text about apples.")).json()["id"]
    await place.owner.post(
        place.at(d, "/versions"),
        content=b"New text about plums.",
        headers={"content-type": "application/octet-stream", "x-file-name": "p.txt"},
    )
    jobs = [await worker.queue.claim(["document.process"]) for _ in range(2)]
    for job in reversed(jobs):
        assert job
        await worker._process(job)
    assert "plums" in (await place.owner.get(place.at(d, "/text"))).text


async def test_folders_tags_filters_and_pages(place: Place) -> None:
    base = f"/orgs/{place.org}/knowledge-bases/{place.kb}/folders"
    legal = (await place.owner.post(base, json={"name": "Hukuk"})).json()["id"]
    assert (await place.owner.post(base, json={"name": "hukuk"})).status_code == 409
    inner = (await place.owner.post(base, json={"name": "2026", "parent_id": legal})).json()["id"]
    ids = [(await place.upload(place.owner, f"Dosya 100%_{i}.txt")).json()["id"] for i in range(5)]
    changed = (
        await place.owner.patch(
            place.at(ids[0]), json={"folder_id": inner, "tags": ["Önemli", "önemli2"], "title": "Yeni ad"}
        )
    ).json()
    assert (changed["folder_id"], changed["tags"], changed["title"]) == (inner, ["Önemli", "önemli2"], "Yeni ad")
    find = lambda **q: place.owner.get(f"/orgs/{place.org}/documents", params=q)  # noqa: E731
    count = lambda r: len(r.json()["documents"])  # noqa: E731
    assert count(await find(folder_id=inner)) == 1 and count(await find(kb_id=place.kb, root_only=True)) == 4
    assert (
        count(await find(tag="ÖNEMLI".replace("I", "i"))) == 1
        and count(await find(q="100%_")) == 4
        and count(await find(q="%")) == 4
    )
    assert count(await find(status="processing")) == 5 and count(await find(status="ready")) == 0
    seen, cursor = [], None
    while True:
        page = (await find(limit=2, **({"cursor": cursor} if cursor else {}))).json()
        seen += [d["id"] for d in page["documents"]]
        if not (cursor := page["next_cursor"]):
            break
    assert seen == list(reversed(ids))
    assert (await find(cursor="nonsense")).status_code == 422
    assert (await place.owner.delete(f"/orgs/{place.org}/folders/{legal}")).json()["code"] == "not_empty"
    assert (await place.owner.delete(f"/orgs/{place.org}/folders/{inner}")).json()["code"] == "not_empty"
    await place.owner.patch(place.at(ids[0]), json={"folder_id": None})
    assert (await place.owner.delete(f"/orgs/{place.org}/folders/{inner}")).status_code == 204
    await place.owner.patch(place.at(ids[1]), json={"archived": True})
    assert count(await find()) == 4 and count(await find(archived=True)) == 1


async def test_deletion_removes_rows_passages_and_files(
    place: Place, worker: Worker, admin: psycopg.Connection
) -> None:
    d = (await place.upload(place.owner)).json()["id"]
    await drain(worker)
    assert len(stored(place.org)) == 1
    assert (await place.owner.delete(place.at(d))).status_code == 204
    assert admin.execute("SELECT count(*) FROM chunks WHERE document_id = %s", (d,)).fetchone()[0] == 0
    await drain(worker)
    assert stored(place.org) == []
    await place.upload(place.owner)
    assert (await place.owner.delete(f"/orgs/{place.org}/knowledge-bases/{place.kb}")).status_code == 204
    await drain(worker)
    assert stored(place.org) == []


async def test_deleting_while_processing(place: Place, worker: Worker) -> None:
    d = (await place.upload(place.owner)).json()["id"]
    job = await worker.queue.claim(["document.process"])
    assert job
    await place.owner.delete(place.at(d))
    await worker._process(job)
    await drain(worker)
    assert (await place.owner.get(place.at(d))).status_code == 404


# ----- Files that must not get in -----


@pytest.mark.parametrize(
    ("name", "data", "code"),
    [
        ("a.exe", b"MZ\x90", "file_type"),
        ("a.pdf", b"MZ\x90\x00 program", "file_mismatch"),
        ("a.txt", b"\x7fELF\x00\x00\x00", "file_mismatch"),
        ("a.docx", files.xlsx(), "file_mismatch"),
        ("a.pdf.docx", files.pdf("x"), "file_mismatch"),
        ("a.docx", b"PK\x03\x04 not a zip", "file_damaged"),
        ("a.doc", b"\xd0\xcf\x11\xe0", "file_type"),
        ("a.docx", b"\xd0\xcf\x11\xe0" + b"\x00" * 100, "file_protected"),
        ("a.docx", files.with_entry(files.docx(), "word/vbaProject.bin", b"x"), "file_unsafe"),
        ("a.docx", files.with_entry(files.docx(), "word/bomb.xml", b"\x00" * 60_000_000), "file_unsafe"),
        ("a.txt", b"", "file_empty"),
        ("/", b"x", "file_name"),
    ],
    ids=[
        "program",
        "renamed program",
        "binary text",
        "excel as word",
        "pdf as word",
        "broken zip",
        "old word",
        "password word",
        "macros",
        "zip bomb",
        "empty",
        "no name",
    ],
)
async def test_refused_files_leave_nothing(place: Place, name: str, data: bytes, code: str) -> None:
    r = await place.upload(place.owner, name, data)
    assert (r.status_code, r.json()["code"]) == (422, code)
    assert stored(place.org) == [] and list((STORAGE / "incoming").iterdir()) == []
    assert (await place.owner.get(f"/orgs/{place.org}/documents")).json()["documents"] == []


async def test_size_limit_and_names(
    app: FastAPI, place: Place, monkeypatch: pytest.MonkeyPatch, server: Server
) -> None:
    from app.main import create_app

    small = create_app(settings_for(server, max_upload_bytes=2048))
    async with small.router.lifespan_context(small):
        c = browser(small, cookie=f"session={place.owner.cookies['session']}")
        assert (await place.upload(c, "a.txt", b"x" * 3000)).status_code == 413
    assert list((STORAGE / "incoming").iterdir()) == []
    evil = (await place.upload(place.owner, "../../../etc/cron.d/x\r\nSet-Cookie: a.txt")).json()
    assert "/" not in evil["title"] and "\n" not in evil["title"]
    version = (await place.owner.get(place.at(evil["id"], "/versions"))).json()[0]["id"]
    assert "set-cookie" not in (await place.owner.get(place.at(evil["id"], f"/versions/{version}/file"))).headers


async def test_same_file_twice(place: Place) -> None:
    data = b"The same content every time."
    assert [(await place.upload(place.owner, "a.txt", data)).status_code for _ in range(2)] == [201, 409]


# ----- A worker that dies -----


async def test_killed_worker_loses_nothing(place: Place, worker: Worker, admin: psycopg.Connection) -> None:
    d = (await place.upload(place.owner)).json()["id"]
    job = await worker.queue.claim(["document.process"])
    assert job
    admin.execute("UPDATE document_versions SET status = 'parsing' WHERE document_id = %s", (d,))  # died in the middle
    admin.execute("UPDATE jobs SET lease_until = now() - interval '1 s' WHERE id = %s", (job.id,))
    await worker.queue.recover()
    await drain(worker)
    assert (await place.owner.get(place.at(d))).json()["status"] == "ready"
    n = admin.execute("SELECT count(*), count(DISTINCT ordinal) FROM chunks WHERE document_id = %s", (d,)).fetchone()
    assert n[0] == n[1] > 0


async def test_a_worker_that_always_dies_ends_as_failed(
    place: Place, worker: Worker, admin: psycopg.Connection
) -> None:
    d = (await place.upload(place.owner)).json()["id"]
    for _ in range(5):
        job = await worker.queue.claim(["document.process"])
        assert job
        admin.execute("UPDATE jobs SET lease_until = now() - interval '1 s' WHERE id = %s", (job.id,))
        await worker.queue.recover()
    state = (await place.owner.get(place.at(d))).json()
    assert (state["status"], state["error"]) == ("failed", "internal")
    assert (await place.owner.post(place.at(d, "/reprocess"))).status_code == 202
    await drain(worker)
    assert (await place.owner.get(place.at(d))).json()["status"] == "ready"


async def test_lost_file_is_retried_then_reported(place: Place, worker: Worker, admin: psycopg.Connection) -> None:
    d = (await place.upload(place.owner)).json()["id"]
    stored(place.org)[0].unlink()
    for _ in range(5):
        await worker.run_one()
        admin.execute("UPDATE jobs SET run_after = now() WHERE org_id = %s AND status = 'pending'", (place.org,))
    assert (await place.owner.get(place.at(d))).json()["status"] == "failed"


# ----- Who may do what -----


async def test_restricted_document_is_gone_for_others(place: Place, worker: Worker) -> None:
    editor, admin_person = await place.person("editor"), await place.person("admin")
    d = (await place.upload(editor, "Gizli.txt", b"Secret salary list for the board.")).json()["id"]
    await drain(worker)
    await editor.patch(place.at(d), json={"tags": ["maaş"]})
    version = (await editor.get(place.at(d, "/versions"))).json()[0]["id"]
    assert (await editor.put(place.at(d, "/access"), json={"restricted": True})).status_code == 204
    assert (await editor.get(place.at(d))).status_code == 200
    for other in (admin_person, place.owner, await place.person("viewer")):
        for path in ("", "/text", "/versions", f"/versions/{version}/file", "/access"):
            assert (await other.get(place.at(d, path))).status_code == 404, path
        assert "Gizli" not in (await other.get(f"/orgs/{place.org}/documents")).text
        assert (await other.get(f"/orgs/{place.org}/tags")).json() == []
        for method, path, body in (
            ("PATCH", "", {"title": "x"}),
            ("DELETE", "", None),
            ("POST", "/reprocess", None),
            ("POST", f"/versions/{version}/restore", None),
        ):
            assert (await other.request(method, place.at(d, path), json=body)).status_code == 404, path
    assert (
        await place.upload(place.owner, "copy.txt", b"Secret salary list for the board.")
    ).status_code == 201  # does not reveal the twin
    viewer_id = place.people["viewer"][1]
    await editor.put(
        place.at(d, "/access"), json={"restricted": True, "grants": [{"principal_id": viewer_id, "level": "read"}]}
    )
    viewer = await place.person("viewer")
    assert (await viewer.get(place.at(d))).json()["can_write"] is False
    assert (await viewer.delete(place.at(d))).status_code == 403


async def test_viewer_reads_and_changes_nothing(place: Place) -> None:
    d = (await place.upload(place.owner)).json()["id"]
    viewer = await place.person("viewer")
    assert (await viewer.get(place.at(d))).status_code == 200
    results = [await place.upload(viewer), await viewer.patch(place.at(d), json={"title": "x"}), await viewer.delete(place.at(d)), await viewer.post(place.at(d, "/reprocess")),
               await viewer.put(place.at(d, "/access"), json={"restricted": False}), await viewer.post(f"/orgs/{place.org}/knowledge-bases/{place.kb}/folders", json={"name": "x"})]  # fmt: skip
    assert [r.status_code for r in results] == [403] * 6


async def test_knowledge_base_with_selected_people(place: Place) -> None:
    kb = await place.base(everyone=False)
    d = (await place.upload(place.owner, kb=kb)).json()["id"]
    editor, second = await place.person("editor"), await place.person("editor-2")
    names = lambda c: c.get(f"/orgs/{place.org}/knowledge-bases")  # noqa: E731
    assert kb not in (await names(editor)).text and (await editor.get(place.at(d))).status_code == 404
    assert (await place.upload(editor, kb=kb)).status_code == 404
    grants = f"/orgs/{place.org}/knowledge-bases/{kb}/access"
    everyone = (await place.owner.get(grants)).json()
    assert (
        await place.owner.put(
            grants, json={"grants": [*everyone, {"principal_id": place.people["editor"][1], "level": "read"}]}
        )
    ).status_code == 204
    assert (await editor.get(place.at(d))).status_code == 200 and (await place.upload(editor, kb=kb)).status_code == 403
    assert (await editor.delete(place.at(d))).status_code == 403 and (await editor.get(grants)).status_code == 403
    assert (await second.get(place.at(d))).status_code == 404
    assert (await place.owner.put(grants, json={"grants": [{"principal_id": str(uuid4()), "level": "read"}]})).json()[
        "code"
    ] == "unknown_principal"
    boss = await place.person("admin")
    entry = next(b for b in (await names(boss)).json() if b["id"] == kb)
    assert entry["level"] is None and (await boss.get(place.at(d))).status_code == 404  # manages, does not read


async def test_manager_without_admin_role_cannot_lock_himself_out(place: Place) -> None:
    editor = await place.person("editor")
    me, grants = place.people["editor"][1], f"/orgs/{place.org}/knowledge-bases/{place.kb}/access"
    before = (await place.owner.get(grants)).json()
    await place.owner.put(grants, json={"grants": [*before, {"principal_id": me, "level": "manage"}]})
    assert (await editor.put(grants, json={"grants": [{"principal_id": place.org, "level": "read"}]})).json()[
        "code"
    ] == "would_lock_out"
    assert (await editor.put(grants, json={"grants": [{"principal_id": me, "level": "manage"}]})).status_code == 204
    assert len((await editor.get(grants)).json()) == 1


async def test_another_tenant_with_known_ids(app: FastAPI, place: Place) -> None:
    d = (await place.upload(place.owner)).json()["id"]
    version = (await place.owner.get(place.at(d, "/versions"))).json()[0]["id"]
    folder = (
        await place.owner.post(f"/orgs/{place.org}/knowledge-bases/{place.kb}/folders", json={"name": "F"})
    ).json()["id"]
    thief, mine, _ = await register(app)
    own = Place(app, thief, str(mine))
    own.kb = await own.base()
    mine_doc = (await own.upload(thief)).json()["id"]
    for method, path, body in (
        ("GET", f"documents/{d}", None), ("GET", f"documents/{d}/text", None), ("GET", f"documents/{d}/versions/{version}/file", None), ("GET", f"documents/{mine_doc}/versions/{version}/file", None),
        ("PATCH", f"documents/{d}", {"title": "x"}), ("PATCH", f"documents/{mine_doc}", {"folder_id": folder}), ("DELETE", f"documents/{d}", None), ("POST", f"documents/{mine_doc}/versions/{version}/restore", None),
        ("DELETE", f"knowledge-bases/{place.kb}", None), ("DELETE", f"folders/{folder}", None), ("GET", f"knowledge-bases/{place.kb}/access", None), ("POST", f"knowledge-bases/{place.kb}/folders", {"name": "x"}),
    ):  # fmt: skip
        assert (await thief.request(method, f"/orgs/{mine}/{path}", json=body)).status_code == 404, path
    assert (await own.upload(thief, kb=place.kb)).status_code == 404 and (
        await own.upload(thief, folder_id=folder)
    ).status_code == 404
    assert (await thief.get(f"/orgs/{mine}/knowledge-bases/{place.kb}/folders")).json() == []


async def test_worker_deletes_only_inside_its_tenant(place: Place, worker: Worker, admin: psycopg.Connection) -> None:
    await place.upload(place.owner)
    other = uuid4()
    admin.execute("INSERT INTO organizations (id, name, slug) VALUES (%s, 'x', %s)", (other, other.hex))
    admin.execute(
        "INSERT INTO jobs (org_id, kind, idempotency_key, payload) VALUES (%s, 'storage.delete', 'k', jsonb_build_object('prefix', %s::text))",
        (other, f"{place.org}/{place.kb}"),
    )
    await drain(worker)
    assert len(stored(place.org)) == 1


async def test_many_uploads_with_two_workers(place: Place, worker: Worker) -> None:
    ids = [r.json()["id"] for r in await asyncio.gather(*(place.upload(place.owner, f"{i}.txt") for i in range(12)))]
    await asyncio.gather(drain(worker), drain(worker))
    states = [(await place.owner.get(place.at(d))).json()["status"] for d in ids]
    assert states == ["ready"] * 12
