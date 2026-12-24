"""Google Drive from consent to deletion: the real API, the real worker, and a stand-in for Google that checks what Google checks."""

import re
from collections.abc import AsyncIterator, Iterator
from typing import Any
from urllib.parse import parse_qs, urlsplit

import files
import httpx
import psycopg
import pytest
from conftest import Server, settings_for
from fake_google import CLIENT, FOLDER, SECRET, Drive, serve
from fake_google import settings as google_settings
from fastapi import FastAPI
from sqlalchemy import text
from test_documents import Place, drain
from test_identity import Client, browser, register
from test_search import Concepts, ask, brain  # noqa: F401

from app.core.secrets import SecretBox, SecretsUnavailable
from app.main import create_app
from app.worker import Worker

ROOT = "rootfolder01"


@pytest.fixture
def google() -> Iterator[tuple[Drive, dict[str, str]]]:
    drive, server = serve()
    yield drive, google_settings(server)
    server.shutdown()


@pytest.fixture
async def app(server: Server, google: tuple[Drive, dict[str, str]]) -> AsyncIterator[FastAPI]:
    built = create_app(settings_for(server, database_pool_size=5, database_pool_wait_seconds=20, **google[1]))
    async with built.router.lifespan_context(built):
        yield built


@pytest.fixture
async def worker(
    server: Server, brain: Concepts, google: tuple[Drive, dict[str, str]], admin: psycopg.Connection
) -> AsyncIterator[Worker]:
    admin.execute("DELETE FROM jobs")
    w = Worker(settings_for(server, "app_worker", database_pool_size=6, **google[1]), brain)
    w.connectors.pause = 0.01
    yield w
    await w.db.close()


@pytest.fixture
def drive(google: tuple[Drive, dict[str, str]]) -> Drive:
    return google[0]


@pytest.fixture
async def place(app: FastAPI) -> Place:
    owner, org, _ = await register(app)
    p = Place(app, owner, str(org))
    r = await owner.put(f"/orgs/{org}/connectors/google/app", json={"client_id": CLIENT, "client_secret": SECRET})
    assert r.status_code == 204, r.text
    return p


async def consent(client: Client, url: str) -> httpx.Response:
    """What the browser does: Google's page, then back to the product."""
    async with httpx.AsyncClient() as outside:
        there = await outside.get(url)
    back = there.headers["location"]
    assert back.startswith("http://localhost:3000/api/v1/connectors/google/callback?")
    return await client.get("/connectors/google/callback?" + urlsplit(back).query)


async def connect(p: Place, worker: Worker, client: Client | None = None) -> str:
    client = client or p.owner
    r = await client.post(
        f"/orgs/{p.org}/connectors", json={"folder": f"https://drive.google.com/drive/folders/{ROOT}?usp=sharing"}
    )
    assert r.status_code == 201, r.text
    done = await consent(client, r.json()["url"])
    assert (done.status_code, done.headers["location"]) == (303, "/integrations?result=connected")
    await drain(worker)
    return str(r.json()["id"])


async def shown(p: Place, client: Client | None = None) -> dict[str, Any]:
    r = await (client or p.owner).get(f"/orgs/{p.org}/connectors")
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()["connectors"][0]
    return out


async def sync(p: Place, worker: Worker, connector: str) -> dict[str, Any]:
    assert (await p.owner.post(f"/orgs/{p.org}/connectors/{connector}/sync")).status_code == 202
    await drain(worker)
    return await shown(p)


async def titles(p: Place, client: Client | None = None) -> set[str]:
    return {d["title"] for d in (await (client or p.owner).get(f"/orgs/{p.org}/documents")).json()["documents"]}


async def email(client: Client) -> str:
    return str((await client.get("/me")).json()["email"])


# ----- From consent to search -----


async def test_a_folder_becomes_a_searchable_knowledge_base(place: Place, worker: Worker, drive: Drive) -> None:
    drive.put("file00000001", "Lease.txt", data=b"Termination needs three months of notice.")
    drive.put("subfolder001", "Old", FOLDER)
    drive.put("file00000002", "Price list", "application/vnd.google-apps.document", files.docx(), parent="subfolder001")
    drive.put("file00000003", "Film.mp4", "video/mp4", b"\x00")
    drive.put("file00000004", "Broken.pdf", "application/pdf", b"no pdf")
    drive.put("file00000005", "Elsewhere.txt", data=b"not in the folder", parent="outside00001")
    connector = await connect(place, worker)
    state = await shown(place)
    assert (state["status"], state["folder_name"], state["account"]) == ("active", "Contracts", "olga@drive.test")
    assert (state["files"], state["problems"], state["syncing"], state["error"]) == (2, 2, False, None)
    assert await titles(place) == {"Lease.txt", "Price list"}
    assert (await ask(place.owner, place.org, "termination"))["results"][0]["title"] == "Lease.txt"
    r = await place.owner.get(f"/orgs/{place.org}/connectors/{connector}/problems")
    assert {(x["name"], x["status"], x["reason"]) for x in r.json()} == {
        ("Film.mp4", "skipped", "type"), ("Broken.pdf", "failed", "file_mismatch"),
    }  # fmt: skip


async def test_changes_are_followed_without_reading_everything_again(
    place: Place, worker: Worker, drive: Drive, admin: psycopg.Connection
) -> None:
    for n in range(1, 4):
        drive.put(f"file0000000{n}", f"{n}.txt", data=f"termination number {n}".encode())
    connector = await connect(place, worker)
    drive.calls.clear()
    await sync(place, worker, connector)
    assert drive.calls == ["/changes"], "nothing changed: one question to Google"
    drive.calls.clear()
    drive.put("file00000001", "1.txt", data=b"termination in a new version")
    drive.change("file00000002", name="Second.txt")
    drive.change("file00000003", trashed=True)
    drive.put("file00000009", "New.txt", data=b"termination brand new")
    drive.put("file00000008", "Far away.txt", data=b"x", parent="outside00001")
    await sync(place, worker, connector)
    assert await titles(place) == {"1.txt", "Second.txt", "New.txt"}
    assert "/files" not in drive.calls and not any("00000002" in c for c in drive.calls), "a new name needs no download"
    found = {r["title"]: r["excerpt"] for r in (await ask(place.owner, place.org, "termination"))["results"]}
    assert "new version" in found["1.txt"] and "3.txt" not in found
    versions = admin.execute(
        "SELECT max(version) FROM document_versions v JOIN documents d ON d.id = v.document_id WHERE d.title = '1.txt' AND d.org_id = %s",
        (place.org,),
    )
    assert versions.fetchone() == (2,)


async def test_moving_and_deleting(place: Place, worker: Worker, drive: Drive, admin: psycopg.Connection) -> None:
    drive.put("subfolder001", "Old", FOLDER)
    drive.put("file00000001", "a.txt", data=b"termination a", parent="subfolder001")
    drive.put("file00000002", "b.txt", data=b"termination b")
    drive.put("file00000003", "c.txt", data=b"termination c")
    connector = await connect(place, worker)
    drive.remove("file00000002")
    drive.change("file00000003", parents=["outside00001"])
    await sync(place, worker, connector)
    assert await titles(place) == {"a.txt"}
    drive.change("subfolder001", parents=["outside00001"])  # takes its files along
    await sync(place, worker, connector)
    assert await titles(place) == set()
    left = admin.execute("SELECT count(*) FROM chunks WHERE org_id = %s", (place.org,)).fetchone()
    assert left == (0,)


async def test_an_old_place_in_the_list_and_a_day_without_a_full_reading(
    place: Place, worker: Worker, drive: Drive, admin: psycopg.Connection
) -> None:
    drive.put("file00000001", "a.txt", data=b"termination a")
    connector = await connect(place, worker)
    drive.put("file00000002", "b.txt", data=b"termination b")
    drive.oldest = 10_000
    await sync(place, worker, connector)
    assert await titles(place) == {"a.txt", "b.txt"}
    drive.oldest = 0
    admin.execute("UPDATE connectors SET listed_at = now() - interval '2 days' WHERE id = %s", (connector,))
    drive.calls.clear()
    await sync(place, worker, connector)
    assert "/files" in drive.calls


async def test_the_schedule(place: Place, worker: Worker, drive: Drive, admin: psycopg.Connection) -> None:
    await connect(place, worker)
    count = "SELECT count(*) FROM jobs WHERE kind = 'connector.sync' AND org_id = %s"
    admin.execute("UPDATE connectors SET next_sync_at = now() - interval '1 second'")
    before = admin.execute(count, (place.org,)).fetchone()[0]
    await worker.connectors.schedule()
    await worker.connectors.schedule()
    assert admin.execute(count, (place.org,)).fetchone()[0] == before + 1
    await drain(worker)


# ----- When Google says no -----


async def test_busy_google_is_asked_again(
    place: Place, worker: Worker, drive: Drive, admin: psycopg.Connection
) -> None:
    drive.put("file00000001", "a.txt", data=b"termination a")
    drive.fail = [(429, "rateLimitExceeded"), (503, "backendError"), (403, "userRateLimitExceeded")]
    connector = await connect(place, worker)
    assert await titles(place) == {"a.txt"}
    drive.fail = [(503, "backendError")] * 4
    await sync(place, worker, connector)
    job = admin.execute(
        "SELECT status, attempts FROM jobs WHERE kind = 'connector.sync' AND org_id = %s ORDER BY created_at DESC LIMIT 1",
        (place.org,),
    ).fetchone()
    assert job == ("pending", 1), "the job waits for its next try"
    assert await titles(place) == {"a.txt"}, "nothing is deleted because Google is away"


async def test_an_expired_access_token_is_renewed(place: Place, worker: Worker, drive: Drive) -> None:
    connector = await connect(place, worker)
    drive.put("file00000001", "a.txt", data=b"termination a")
    drive.access.clear()
    await sync(place, worker, connector)
    assert await titles(place) == {"a.txt"}


async def test_a_withdrawn_permission_asks_for_a_new_one(place: Place, worker: Worker, drive: Drive) -> None:
    drive.put("file00000001", "a.txt", data=b"termination a")
    connector = await connect(place, worker)
    drive.refresh.clear()
    drive.access.clear()
    state = await sync(place, worker, connector)
    assert (state["status"], state["error"]) == ("reconnect", "consent")
    assert (await place.owner.post(f"/orgs/{place.org}/connectors/{connector}/sync")).status_code == 409
    r = await place.owner.post(f"/orgs/{place.org}/connectors/{connector}/reconnect")
    await consent(place.owner, r.json()["url"])
    drive.put("file00000002", "b.txt", data=b"termination b")
    await drain(worker)
    assert (await shown(place))["status"] == "active" and await titles(place) == {"a.txt", "b.txt"}


@pytest.mark.parametrize(
    ("break_it", "status", "error"),
    [
        (lambda d: setattr(d, "scope", "openid"), "reconnect", "scope"),
        (lambda d: d.files.pop(ROOT), "failed", "folder"),
        (lambda d: d.change(ROOT, mimeType="text/plain"), "failed", "folder"),
        (lambda d: setattr(d, "fail", [(403, "accessNotConfigured")]), "failed", "api_disabled"),
    ],
)
async def test_problems_a_person_can_solve(
    place: Place, worker: Worker, drive: Drive, break_it: Any, status: str, error: str
) -> None:
    break_it(drive)
    await connect(place, worker)
    state = await shown(place)
    assert (state["status"], state["error"]) == (status, error)


async def test_a_wrong_secret_and_a_new_try(place: Place, worker: Worker, drive: Drive) -> None:
    app_path = f"/orgs/{place.org}/connectors/google/app"
    await place.owner.put(app_path, json={"client_id": CLIENT, "client_secret": "GOCSPX-wrong-one"})
    connector = await connect(place, worker)
    assert ((await shown(place))["status"], (await shown(place))["error"]) == ("failed", "app")
    await place.owner.put(app_path, json={"client_id": CLIENT, "client_secret": SECRET})
    assert (await sync(place, worker, connector))["status"] == "active", "the code of a moment ago still works"


async def test_files_that_cannot_be_taken_over(
    place: Place, worker: Worker, drive: Drive, monkeypatch: pytest.MonkeyPatch
) -> None:
    drive.put("file00000001", "big.txt", data=b"x" * 60)
    drive.put("file00000002", "liar.txt", data=b"x" * 60, size="1")
    drive.put("file00000003", "closed.txt", data=b"termination", capabilities={"canDownload": False})
    monkeypatch.setattr(worker.connectors.settings, "max_upload_bytes", 50)
    connector = await connect(place, worker)
    r = await place.owner.get(f"/orgs/{place.org}/connectors/{connector}/problems")
    assert {(x["name"], x["reason"]) for x in r.json()} == {
        ("big.txt", "too_large"),
        ("liar.txt", "too_large"),
        ("closed.txt", "download"),
    }
    assert await titles(place) == set()


# ----- Rights -----


async def test_documents_follow_the_rights_in_google_drive(place: Place, worker: Worker, drive: Drive) -> None:
    viewer, admin_person = await place.person("viewer"), await place.person("admin")
    drive.put("file00000001", "private.txt", data=b"termination private")
    drive.put("file00000002", "shared.txt", data=b"termination shared", people=((await email(viewer)).upper(),))
    drive.put("file00000003", "public.txt", data=b"termination public")
    drive.share("file00000003", {"type": "anyone", "allowFileDiscovery": True})
    drive.put("file00000004", "link.txt", data=b"termination link")
    drive.share("file00000004", {"type": "anyone", "allowFileDiscovery": False})
    drive.put("file00000005", "group.txt", data=b"termination group")
    drive.share("file00000005", {"type": "group", "emailAddress": "all@example.test"})
    drive.put("file00000006", "domain.txt", data=b"termination domain")
    drive.share("file00000006", {"type": "domain", "domain": "example.test", "allowFileDiscovery": True})
    connector = await connect(place, worker)
    everything = {f"{n}.txt" for n in ("private", "shared", "public", "link", "group", "domain")}
    assert await titles(place) == everything
    assert await titles(place, viewer) == {"shared.txt", "public.txt", "domain.txt"}
    assert await titles(place, admin_person) == {"public.txt", "domain.txt"}, "an administrator is no exception"
    assert {r["title"] for r in (await ask(viewer, place.org, "termination"))["results"]} == {
        "shared.txt",
        "public.txt",
        "domain.txt",
    }
    drive.share("file00000002")
    drive.share("file00000001", {"type": "user", "emailAddress": await email(viewer)})
    drive.calls.clear()
    await sync(place, worker, connector)
    assert await titles(place, viewer) == {"private.txt", "public.txt", "domain.txt"}
    assert not any(c.startswith("/files/file") for c in drive.calls), "changed rights need no download"


async def test_synced_documents_are_not_changed_here(place: Place, worker: Worker, drive: Drive) -> None:
    drive.put("file00000001", "a.txt", data=b"termination a")
    connector = await connect(place, worker)
    document = (await place.owner.get(f"/orgs/{place.org}/documents")).json()["documents"][0]
    assert not document["can_write"]
    assert (await place.owner.delete(place.at(document["id"]))).status_code == 403
    assert (
        await place.owner.put(place.at(document["id"], "/access"), json={"restricted": False, "grants": []})
    ).status_code == 403
    kb = (await shown(place))["kb_id"]
    assert (await place.upload(place.owner, kb=kb)).status_code == 403
    r = await place.owner.delete(f"/orgs/{place.org}/knowledge-bases/{kb}")
    assert (r.status_code, r.json()["code"]) == (409, "connected")
    assert (await place.owner.delete(f"/orgs/{place.org}/connectors/{connector}")).status_code == 204


async def test_disconnecting_withdraws_and_deletes(
    place: Place, worker: Worker, drive: Drive, admin: psycopg.Connection
) -> None:
    drive.put("file00000001", "a.txt", data=b"termination a")
    connector = await connect(place, worker)
    await place.owner.delete(f"/orgs/{place.org}/connectors/{connector}")
    await drain(worker)
    assert "revoke" in drive.calls and not drive.refresh
    for table in ("connectors", "connector_items", "documents", "chunks", "document_versions"):
        assert admin.execute(f"SELECT count(*) FROM {table} WHERE org_id = %s", (place.org,)).fetchone() == (0,), table
    actions = admin.execute("SELECT action FROM audit_log WHERE org_id = %s", (place.org,)).fetchall()
    assert {"connector.app_changed", "connector.connected", "connector.removed"} <= {a[0] for a in actions}


# ----- Attacks -----


async def test_the_way_back_works_once_and_only_for_the_person_who_started(
    app: FastAPI, place: Place, worker: Worker, drive: Drive
) -> None:
    r = await place.owner.post(f"/orgs/{place.org}/connectors", json={"folder": ROOT})
    async with httpx.AsyncClient() as outside:
        query = urlsplit((await outside.get(r.json()["url"])).headers["location"]).query
    other = await place.person("admin")
    outsider, _, _ = await register(app, "Other")
    for client in (other, outsider):
        assert (await client.get(f"/connectors/google/callback?{query}")).headers["location"].endswith("=invalid")
    assert (await browser(app).get(f"/connectors/google/callback?{query}")).status_code == 401
    state = parse_qs(query)["state"][0]
    for bad in (state[:-1], "x", f"{state.split('.')[0]}.guess"):
        r = await place.owner.get("/connectors/google/callback", params={"state": bad, "code": "stolen"})
        assert r.headers["location"].endswith("=invalid")
    r = await place.owner.get("/connectors/google/callback", params={"state": state, "error": "access_denied"})
    assert r.headers["location"].endswith("=declined")
    assert (await place.owner.get(f"/connectors/google/callback?{query}")).headers["location"].endswith("=connected")
    assert (await place.owner.get(f"/connectors/google/callback?{query}")).headers["location"].endswith("=invalid")


async def test_a_late_answer_is_refused(place: Place, admin: psycopg.Connection, drive: Drive) -> None:
    r = await place.owner.post(f"/orgs/{place.org}/connectors", json={"folder": ROOT})
    admin.execute("UPDATE connectors SET state_until = now() - interval '1 second' WHERE id = %s", (r.json()["id"],))
    assert (await consent(place.owner, r.json()["url"])).headers["location"].endswith("=invalid")


async def test_secrets_never_come_back(
    place: Place, worker: Worker, drive: Drive, admin: psycopg.Connection, app: FastAPI
) -> None:
    await connect(place, worker)
    answer = (await place.owner.get(f"/orgs/{place.org}/connectors")).text
    token = next(iter(drive.refresh))
    assert SECRET not in answer and token not in answer
    stored = admin.execute(
        "SELECT a.secret_ciphertext, c.token_ciphertext, c.code_ciphertext, c.verifier_ciphertext FROM connector_apps a JOIN connectors c USING (org_id) WHERE a.org_id = %s",
        (place.org,),
    ).fetchone()
    assert SECRET.encode() not in stored[0] and token.encode() not in stored[1] and stored[2:] == (None, None)
    async with app.state.database.without_tenant() as c:
        for column, table in (
            ("secret_ciphertext", "connector_apps"),
            ("token_ciphertext", "connectors"),
            ("state_hash", "connectors"),
        ):
            allowed = await c.execute(
                text("SELECT has_column_privilege('app_api', :t, :c, 'SELECT')"), {"t": table, "c": column}
            )
            assert not allowed.scalar(), "the process that faces the internet cannot read them"


def test_a_sealed_value_opens_only_where_it_belongs(server: Server) -> None:
    from uuid import uuid4

    box, org = SecretBox(settings_for(server, secrets_key="ab" * 32)), uuid4()
    sealed = box.seal("value", org, "token")
    assert box.open(sealed, org, "token") == "value" and box.seal("value", org, "token") != sealed
    for wrong in (lambda: box.open(sealed, uuid4(), "token"), lambda: box.open(sealed, org, "client"),
                  lambda: SecretBox(settings_for(server, secrets_key="cd" * 32)).open(sealed, org, "token"),
                  lambda: SecretBox(settings_for(server, secrets_key=None)).seal("x", org, "token")):  # fmt: skip
        with pytest.raises(SecretsUnavailable):
            wrong()
    with pytest.raises(ValueError, match="64 hexadecimal"):
        settings_for(server, secrets_key="short")


@pytest.mark.parametrize(
    "folder",
    [
        "",
        "https://evil.test/drive/folders/abcdefghijkl",
        "../../etc/passwd",
        "abc' or 'x' in parents",
        "https://drive.google.com/file/d/abcdefghijkl/view",
    ],
)
async def test_only_folder_addresses_are_accepted(place: Place, folder: str) -> None:
    r = await place.owner.post(f"/orgs/{place.org}/connectors", json={"folder": folder})
    assert (r.status_code, r.json()["code"]) == (422, "folder_address")


@pytest.mark.parametrize(
    "address",
    [ROOT, f"https://drive.google.com/drive/u/1/folders/{ROOT}", f"https://drive.google.com/open?id={ROOT}&usp=x"],
)
async def test_the_address_of_a_folder(place: Place, address: str) -> None:
    r = await place.owner.post(f"/orgs/{place.org}/connectors", json={"folder": address})
    assert r.status_code == 201
    asked = parse_qs(urlsplit(r.json()["url"]).query)
    assert asked["scope"] == ["https://www.googleapis.com/auth/drive.readonly"] and asked["code_challenge_method"] == [
        "S256"
    ]
    assert re.fullmatch(r"[A-Za-z0-9_-]{43}", asked["code_challenge"][0])


async def test_names_of_files_are_for_the_person_who_connected(place: Place, worker: Worker, drive: Drive) -> None:
    drive.put("file00000003", "Secret plan.mp4", "video/mp4", b"\x00")
    connector = await connect(place, worker)
    other = await place.person("admin")
    path = f"/orgs/{place.org}/connectors/{connector}"
    assert (await other.get(f"{path}/problems")).json() == [] and len(
        (await place.owner.get(f"{path}/problems")).json()
    ) == 1
    assert (await other.post(f"{path}/reconnect")).status_code == 404, "another account would change everybody's rights"


async def test_without_a_key_nothing_is_stored(server: Server) -> None:
    built = create_app(settings_for(server, secrets_key=None))
    async with built.router.lifespan_context(built):
        owner, org, _ = await register(built)
        assert not (await owner.get(f"/orgs/{org}/connectors")).json()["available"]
        r = await owner.put(f"/orgs/{org}/connectors/google/app", json={"client_id": CLIENT, "client_secret": SECRET})
        assert (r.status_code, r.json()["code"]) == (503, "secrets_unavailable")


# ----- Administration -----


async def test_system_page_and_new_tries(place: Place, worker: Worker, admin: psycopg.Connection) -> None:
    place.kb = await place.base()
    await place.upload(place.owner, "a.txt", b"termination")
    path = f"/orgs/{place.org}/system"
    first = (await place.owner.get(path)).json()
    assert (first["documents"], first["bytes"], first["members"], first["worker"]) == (1, 11, 1, "working")
    admin.execute(
        "UPDATE jobs SET created_at = now() - interval '9 minutes', run_after = now() - interval '9 minutes' WHERE org_id = %s",
        (place.org,),
    )
    assert (await place.owner.get(path)).json()["worker"] == "late"
    admin.execute("UPDATE jobs SET status = 'dead', attempts = 5 WHERE org_id = %s", (place.org,))
    admin.execute("UPDATE document_versions SET status = 'failed', error = 'internal' WHERE org_id = %s", (place.org,))
    assert (await place.owner.get(path)).json()["given_up"] == [{"kind": "document.process", "count": 1}]
    viewer = await place.person("viewer")
    assert (await viewer.get(path)).status_code == 403 and (await viewer.post(f"{path}/retry")).status_code == 403
    assert (await place.owner.post(f"{path}/retry")).status_code == 204
    await drain(worker)
    last = (await place.owner.get(path)).json()
    assert (last["worker"], last["given_up"], last["passages"]) == ("idle", [], 1)
