"""The real application, attacked over HTTP. Only the network is replaced; database, limits and roles are real."""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from uuid import UUID, uuid4

import httpx
import psycopg
import pytest
from conftest import Server, settings_for
from fastapi import FastAPI

from app.core.settings import Settings
from app.main import create_app

ORIGIN = "http://localhost:3000"
GOOD = "violet-kettle-harbour-92"
API = "/api/v1"
Client = httpx.AsyncClient


@pytest.fixture(scope="module")
async def app(server: Server) -> AsyncIterator[FastAPI]:
    built = create_app(settings_for(server, database_pool_size=5, database_pool_wait_seconds=20))
    async with built.router.lifespan_context(built):
        yield built


def browser(app: FastAPI, address: str | None = None, **headers: str) -> Client:
    """One visitor with an own cookie jar and, so that limits do not mix tests, an own address."""
    address = address or f"10.{uuid4().int % 250}.{uuid4().int % 250}.{uuid4().int % 250}"
    transport = httpx.ASGITransport(app, client=(address, 1), raise_app_exceptions=False)
    return Client(transport=transport, base_url=f"http://localhost{API}", headers={"origin": ORIGIN} | headers)


def mail() -> str:
    return f"{uuid4().hex}@example.test"


async def register(app: FastAPI, organization: str = "Nordwind") -> tuple[Client, UUID, str]:
    c, email = browser(app), mail()
    r = await c.post(
        "/auth/sign-up", json={"name": "Olga Owner", "email": email, "password": GOOD, "organization": organization}
    )
    assert r.status_code == 201, r.text
    return c, r.json()["organization_id"], email


async def join(app: FastAPI, admin: Client, org: UUID, role: str) -> tuple[Client, str]:
    invited = await admin.post(
        f"/orgs/{org}/invitations", json={"email": mail(), "role": "viewer" if role == "owner" else role}
    )
    c = browser(app)
    r = await c.post(
        "/invitations/join", json={"token": invited.json()["token"], "name": role.title(), "password": GOOD}
    )
    assert r.status_code == 201, r.text
    me = (await c.get("/me")).json()["id"]
    if role == "owner":
        assert (await admin.patch(f"/orgs/{org}/members/{me}", json={"role": "owner"})).status_code == 204
    return c, me


# ----- Accounts and sessions -----


async def test_sign_up_sign_out_sign_in(app: FastAPI) -> None:
    c, org, email = await register(app)
    me = (await c.get("/me")).json()
    assert me["email"] == email and me["organizations"] == [{"id": org, "name": "Nordwind", "role": "owner"}]
    old = c.cookies["session"]
    assert (await c.post("/auth/sign-out")).status_code == 204
    c.cookies.set("session", old, domain="localhost.local")
    assert (await browser(app, cookie=f"session={old}").get("/me")).status_code == 401  # ended on the server too
    fresh = browser(app)
    assert (await fresh.post("/auth/sign-in", json={"email": email.upper(), "password": GOOD})).status_code == 204
    assert (await fresh.get("/me")).status_code == 200


async def test_cookie_is_out_of_reach_for_scripts(app: FastAPI, server: Server) -> None:
    c, _, email = await register(app)
    r = await c.post("/auth/sign-in", json={"email": email, "password": GOOD})
    assert "HttpOnly" in r.headers["set-cookie"] and "SameSite=lax" in r.headers["set-cookie"]
    live = Settings(
        _env_file=None,
        environment="production",
        database_url="postgresql+psycopg://x",
        allowed_hosts=["a.example"],
        public_origins=["https://a.example"],
    )
    assert live.session_cookie == "__Host-session"


async def test_a_planted_session_is_replaced(app: FastAPI) -> None:
    _, _, email = await register(app)
    victim = browser(app)
    victim.cookies.set("session", "planted-by-an-attacker-000000")
    await victim.post("/auth/sign-in", json={"email": email, "password": GOOD})
    assert (await browser(app, cookie="session=planted-by-an-attacker-000000").get("/me")).status_code == 401


@pytest.mark.parametrize(
    "change", ["revoked_at = now()", "expires_at = now()", "last_seen_at = now() - interval '8 days'"]
)
async def test_ended_sessions_do_not_work(app: FastAPI, admin: psycopg.Connection, change: str) -> None:
    c, _, email = await register(app)
    admin.execute(f"UPDATE sessions SET {change} WHERE user_id = (SELECT id FROM users WHERE email = %s)", (email,))
    assert (await c.get("/me")).status_code == 401


async def test_disabled_person_is_out_at_once(app: FastAPI, admin: psycopg.Connection) -> None:
    c, _, email = await register(app)
    admin.execute("UPDATE users SET disabled_at = now() WHERE email = %s", (email,))
    assert (await c.get("/me")).status_code == 401
    assert (await browser(app).post("/auth/sign-in", json={"email": email, "password": GOOD})).status_code == 401


async def test_unknown_account_and_wrong_password_look_the_same(app: FastAPI) -> None:
    _, _, email = await register(app)
    wrong = await browser(app).post("/auth/sign-in", json={"email": email, "password": "wrong-password-1"})
    unknown = await browser(app).post("/auth/sign-in", json={"email": mail(), "password": "wrong-password-1"})
    strip = lambda r: {k: v for k, v in r.json().items() if k != "request_id"}  # noqa: E731
    assert (wrong.status_code, strip(wrong)) == (unknown.status_code, strip(unknown)) == (401, strip(wrong))


@pytest.mark.parametrize("password", ["short", "aaaaaaaaaaaaaaaa", "password123456", "olgaowner1234", "x" * 129])
async def test_weak_passwords_are_refused(app: FastAPI, password: str) -> None:
    r = await browser(app).post(
        "/auth/sign-up", json={"name": "Olga Owner", "email": mail(), "password": password, "organization": "Org"}
    )
    assert r.status_code == 422 and password not in r.text


async def test_same_email_registers_once_even_at_the_same_moment(app: FastAPI) -> None:
    body = {"name": "A", "email": mail(), "password": GOOD, "organization": "Org"}
    codes = await asyncio.gather(*(browser(app).post("/auth/sign-up", json=body) for _ in range(5)))
    assert sorted(r.status_code for r in codes) == [201, 409, 409, 409, 409]


async def test_password_change_ends_other_sessions(app: FastAPI) -> None:
    c, _, email = await register(app)
    other = browser(app)
    await other.post("/auth/sign-in", json={"email": email, "password": GOOD})
    assert len((await c.get("/me/sessions")).json()) == 2
    assert (
        await c.post("/me/password", json={"current": "not-the-password", "new": "quiet-lantern-orbit-55"})
    ).status_code == 403
    assert (await c.post("/me/password", json={"current": GOOD, "new": "quiet-lantern-orbit-55"})).status_code == 204
    assert ((await c.get("/me")).status_code, (await other.get("/me")).status_code) == (200, 401)
    assert (await browser(app).post("/auth/sign-in", json={"email": email, "password": GOOD})).status_code == 401


async def test_other_websites_cannot_act_for_a_visitor(app: FastAPI) -> None:
    c, org, _ = await register(app)
    for origin in ("https://evil.example", "null", ""):
        c.headers["origin"] = origin
        assert (await c.post(f"/orgs/{org}/teams", json={"name": "x"})).json()["code"] == "wrong_origin"
        assert (await c.post("/auth/sign-in", json={"email": mail(), "password": GOOD})).status_code == 403
    del c.headers["origin"]
    assert (await c.patch("/me", json={"name": "x"})).status_code == 403


# ----- Limits -----


async def test_guessing_one_account_is_stopped_from_many_addresses(app: FastAPI) -> None:
    _, _, email = await register(app)
    codes = [
        (await browser(app).post("/auth/sign-in", json={"email": email, "password": f"guess-number-{i}"})).status_code
        for i in range(12)
    ]
    assert codes == [401] * 10 + [429] * 2
    blocked = await browser(app).post("/auth/sign-in", json={"email": email, "password": GOOD})
    assert blocked.status_code == 429 and 0 < int(blocked.headers["retry-after"]) <= 900


async def test_one_address_cannot_try_many_accounts(app: FastAPI) -> None:
    c = browser(app)
    codes = [(await c.post("/auth/sign-in", json={"email": mail(), "password": GOOD})).status_code for _ in range(32)]
    assert codes == [401] * 30 + [429] * 2


async def test_without_redis_sign_in_closes_and_work_continues(app: FastAPI, server: Server) -> None:
    c, _, email = await register(app)
    down = create_app(settings_for(server, redis_url="redis://127.0.0.1:1/0"))
    async with down.router.lifespan_context(down):
        assert (await browser(down).post("/auth/sign-in", json={"email": email, "password": GOOD})).status_code == 503
        assert (await browser(down, cookie=f"session={c.cookies['session']}").get("/me")).status_code == 200


# ----- Invitations -----


async def test_an_invitation_works_once(app: FastAPI) -> None:
    c, org, _ = await register(app)
    token = (await c.post(f"/orgs/{org}/invitations", json={"email": mail(), "role": "editor"})).json()["token"]
    preview = (await browser(app).post("/invitations/preview", json={"token": token})).json()
    assert (preview["organization"], preview["role"], preview["has_account"]) == ("Nordwind", "editor", False)
    body = {"token": token, "name": "Ed", "password": GOOD}
    codes = await asyncio.gather(*(browser(app).post("/invitations/join", json=body) for _ in range(4)))
    assert sorted(r.status_code for r in codes)[0] == 201 and all(
        r.status_code in (404, 409) for r in codes if r.status_code != 201
    )
    assert (await browser(app).post("/invitations/preview", json={"token": token})).status_code == 404


async def test_an_invitation_is_for_one_address(app: FastAPI) -> None:
    c, org, _ = await register(app)
    token = (await c.post(f"/orgs/{org}/invitations", json={"email": mail(), "role": "admin"})).json()["token"]
    thief, _, _ = await register(app)
    assert (await thief.post("/invitations/accept", json={"token": token})).status_code == 404
    assert (await thief.get(f"/orgs/{org}/members")).status_code == 404


async def test_existing_person_joins_a_second_organization(app: FastAPI) -> None:
    c, org, _ = await register(app)
    guest, _, email = await register(app, "Own company")
    token = (await c.post(f"/orgs/{org}/invitations", json={"email": email, "role": "viewer"})).json()["token"]
    assert (await guest.post("/invitations/accept", json={"token": token})).status_code == 200
    assert [o["role"] for o in (await guest.get("/me")).json()["organizations"]] == ["owner", "viewer"]
    assert (await c.post(f"/orgs/{org}/invitations", json={"email": email, "role": "viewer"})).json()[
        "code"
    ] == "already_member"


@pytest.mark.parametrize("ending", ["revoked", "replaced", "expired"])
async def test_ended_invitations_do_not_work(app: FastAPI, admin: psycopg.Connection, ending: str) -> None:
    c, org, _ = await register(app)
    email = mail()
    first = (await c.post(f"/orgs/{org}/invitations", json={"email": email, "role": "editor"})).json()
    if ending == "revoked":
        await c.delete(f"/orgs/{org}/invitations/{first['id']}")
    elif ending == "replaced":
        await c.post(f"/orgs/{org}/invitations", json={"email": email, "role": "viewer"})
    else:
        admin.execute("UPDATE invitations SET expires_at = now() WHERE id = %s", (first["id"],))
    assert (
        await browser(app).post("/invitations/join", json={"token": first["token"], "name": "X", "password": GOOD})
    ).status_code == 404


async def test_nobody_is_invited_as_owner(app: FastAPI) -> None:
    c, org, _ = await register(app)
    assert (await c.post(f"/orgs/{org}/invitations", json={"email": mail(), "role": "owner"})).status_code == 422


# ----- Roles -----


async def test_admin_cannot_touch_owners_or_become_one(app: FastAPI) -> None:
    owner, org, _ = await register(app)
    boss = (await owner.get("/me")).json()["id"]
    admin, me = await join(app, owner, org, "admin")
    assert (await admin.patch(f"/orgs/{org}/members/{me}", json={"role": "owner"})).status_code == 403
    assert (await admin.patch(f"/orgs/{org}/members/{boss}", json={"role": "viewer"})).status_code == 403
    assert (await admin.delete(f"/orgs/{org}/members/{boss}")).status_code == 403


async def test_an_organization_keeps_an_owner(app: FastAPI) -> None:
    owner, org, _ = await register(app)
    me = (await owner.get("/me")).json()["id"]
    assert (await owner.patch(f"/orgs/{org}/members/{me}", json={"role": "viewer"})).json()["code"] == "last_owner"
    assert (await owner.delete(f"/orgs/{org}/members/{me}")).json()["code"] == "last_owner"
    second, other = await join(app, owner, org, "owner")
    results = await asyncio.gather(
        owner.patch(f"/orgs/{org}/members/{other}", json={"role": "viewer"}),
        second.patch(f"/orgs/{org}/members/{me}", json={"role": "viewer"}),
    )
    roles = [o["role"] for c in (owner, second) for o in (await c.get("/me")).json()["organizations"]]
    assert "owner" in roles, [r.status_code for r in results]


async def test_removal_ends_access_and_a_return_brings_no_old_rights(app: FastAPI, admin: psycopg.Connection) -> None:
    owner, org, _ = await register(app)
    viewer, me = await join(app, owner, org, "viewer")
    key = (await viewer.post(f"/orgs/{org}/api-keys", json={"name": "k", "access": "read"})).json()["key"]
    kb = _knowledge_base(admin, org)
    admin.execute("INSERT INTO kb_grants VALUES (%s, %s, %s, 'read')", (org, kb, me))
    assert len((await viewer.get(f"/orgs/{org}/documents")).json()["documents"]) == 1
    assert (await owner.delete(f"/orgs/{org}/members/{me}")).status_code == 204
    assert (await viewer.get(f"/orgs/{org}/documents")).status_code == 404
    assert (await browser(app, authorization=f"Bearer {key}").get(f"/orgs/{org}/documents")).status_code == 401
    admin.execute("INSERT INTO memberships (org_id, user_id, role) VALUES (%s, %s, 'viewer')", (org, me))
    assert (await viewer.get(f"/orgs/{org}/documents")).json()["documents"] == []


async def test_team_membership_gives_and_takes_access(app: FastAPI, admin: psycopg.Connection) -> None:
    owner, org, _ = await register(app)
    viewer, me = await join(app, owner, org, "viewer")
    team = (await owner.post(f"/orgs/{org}/teams", json={"name": "Legal"})).json()["id"]
    admin.execute("INSERT INTO kb_grants VALUES (%s, %s, %s, 'read')", (org, _knowledge_base(admin, org), team))
    count: Callable[[], Awaitable[httpx.Response]] = lambda: viewer.get(f"/orgs/{org}/documents")  # noqa: E731
    seen = [len((await count()).json()["documents"])]
    await owner.put(f"/orgs/{org}/teams/{team}/members/{me}")
    seen.append(len((await count()).json()["documents"]))
    await owner.delete(f"/orgs/{org}/teams/{team}/members/{me}")
    seen.append(len((await count()).json()["documents"]))
    assert seen == [0, 1, 0]


def _knowledge_base(admin: psycopg.Connection, org: UUID) -> UUID:
    kb = uuid4()
    admin.execute(
        "INSERT INTO knowledge_bases (id, org_id, workspace_id, name) SELECT %s, %s, id, 'K' FROM workspaces WHERE org_id = %s",
        (kb, org, org),
    )
    doc = uuid4()
    admin.execute("INSERT INTO documents (id, org_id, kb_id, title) VALUES (%s, %s, %s, 'D')", (doc, org, kb))
    admin.execute(
        "INSERT INTO document_versions (org_id, document_id, version, storage_key, sha256, mime_type, byte_size) VALUES (%s, %s, 1, 'k', '\\x00', 'text/plain', 1)",
        (org, doc),
    )
    return kb


# ----- Every route, every caller -----

# Lowest role that gets past the access check. A new route without an entry fails the test below.
RULES = {
    ("PATCH", "/orgs/{org_id}"): "admin",
    ("GET", "/orgs/{org_id}/members"): "viewer",
    ("PATCH", "/orgs/{org_id}/members/{user_id}"): "admin",
    ("DELETE", "/orgs/{org_id}/members/{user_id}"): "admin",
    ("GET", "/orgs/{org_id}/invitations"): "admin",
    ("POST", "/orgs/{org_id}/invitations"): "admin",
    ("DELETE", "/orgs/{org_id}/invitations/{invitation_id}"): "admin",
    ("GET", "/orgs/{org_id}/teams"): "viewer",
    ("POST", "/orgs/{org_id}/teams"): "admin",
    ("DELETE", "/orgs/{org_id}/teams/{team_id}"): "admin",
    ("PUT", "/orgs/{org_id}/teams/{team_id}/members/{user_id}"): "admin",
    ("DELETE", "/orgs/{org_id}/teams/{team_id}/members/{user_id}"): "admin",
    ("GET", "/orgs/{org_id}/api-keys"): "viewer",
    ("POST", "/orgs/{org_id}/api-keys"): "viewer",
    ("DELETE", "/orgs/{org_id}/api-keys/{key_id}"): "viewer",
    ("GET", "/orgs/{org_id}/audit"): "admin",
    ("GET", "/orgs/{org_id}/documents"): "viewer",
    ("GET", "/orgs/{org_id}/documents/{document_id}"): "viewer",
    ("GET", "/orgs/{org_id}/knowledge-bases"): "viewer",
    ("POST", "/orgs/{org_id}/knowledge-bases"): "admin",
    ("PATCH", "/orgs/{org_id}/knowledge-bases/{kb_id}"): "admin",
    ("DELETE", "/orgs/{org_id}/knowledge-bases/{kb_id}"): "admin",
    ("GET", "/orgs/{org_id}/knowledge-bases/{kb_id}/access"): "viewer",
    ("PUT", "/orgs/{org_id}/knowledge-bases/{kb_id}/access"): "viewer",
    ("GET", "/orgs/{org_id}/knowledge-bases/{kb_id}/folders"): "viewer",
    ("POST", "/orgs/{org_id}/knowledge-bases/{kb_id}/folders"): "editor",
    ("DELETE", "/orgs/{org_id}/folders/{folder_id}"): "editor",
    ("POST", "/orgs/{org_id}/knowledge-bases/{kb_id}/documents"): "editor",
    ("POST", "/orgs/{org_id}/documents/{document_id}/versions"): "editor",
    ("GET", "/orgs/{org_id}/documents/{document_id}/text"): "viewer",
    ("PATCH", "/orgs/{org_id}/documents/{document_id}"): "viewer",
    ("DELETE", "/orgs/{org_id}/documents/{document_id}"): "viewer",
    ("POST", "/orgs/{org_id}/documents/{document_id}/reprocess"): "viewer",
    ("GET", "/orgs/{org_id}/documents/{document_id}/versions"): "viewer",
    ("POST", "/orgs/{org_id}/documents/{document_id}/versions/{version_id}/restore"): "viewer",
    ("GET", "/orgs/{org_id}/documents/{document_id}/versions/{version_id}/file"): "viewer",
    ("GET", "/orgs/{org_id}/documents/{document_id}/access"): "viewer",
    ("PUT", "/orgs/{org_id}/documents/{document_id}/access"): "editor",
    ("GET", "/orgs/{org_id}/tags"): "viewer",
    ("POST", "/orgs/{org_id}/search"): "viewer",
    ("GET", "/orgs/{org_id}/assistant"): "viewer",
    ("POST", "/orgs/{org_id}/ask"): "viewer",
    ("GET", "/orgs/{org_id}/research"): "viewer",
    ("POST", "/orgs/{org_id}/research"): "viewer",
    ("GET", "/orgs/{org_id}/research/{research_id}"): "viewer",
    ("DELETE", "/orgs/{org_id}/research/{research_id}"): "viewer",
    ("POST", "/orgs/{org_id}/research/{research_id}/stop"): "viewer",
    ("POST", "/orgs/{org_id}/research/{research_id}/continue"): "viewer",
    ("GET", "/orgs/{org_id}/overview"): "viewer",
    ("GET", "/orgs/{org_id}/evaluation"): "viewer",
    ("GET", "/orgs/{org_id}/evaluation/runs/{run_id}"): "viewer",
    ("POST", "/orgs/{org_id}/evaluation/cases"): "viewer",
    ("DELETE", "/orgs/{org_id}/evaluation/cases/{case_id}"): "viewer",
    ("POST", "/orgs/{org_id}/evaluation/questions"): "viewer",
    ("POST", "/orgs/{org_id}/evaluation/runs"): "viewer",
    ("POST", "/orgs/{org_id}/evaluation/runs/{run_id}/stop"): "viewer",
    ("GET", "/orgs/{org_id}/connectors"): "admin",
    ("PUT", "/orgs/{org_id}/connectors/google/app"): "admin",
    ("POST", "/orgs/{org_id}/connectors"): "admin",
    ("POST", "/orgs/{org_id}/connectors/{connector_id}/reconnect"): "admin",
    ("POST", "/orgs/{org_id}/connectors/{connector_id}/sync"): "admin",
    ("DELETE", "/orgs/{org_id}/connectors/{connector_id}"): "admin",
    ("GET", "/orgs/{org_id}/connectors/{connector_id}/problems"): "admin",
    ("GET", "/orgs/{org_id}/system"): "admin",
    ("POST", "/orgs/{org_id}/system/retry"): "admin",
    ("GET", "/orgs/{org_id}/conversations"): "viewer",
    ("GET", "/orgs/{org_id}/conversations/{conversation_id}"): "viewer",
    ("PATCH", "/orgs/{org_id}/conversations/{conversation_id}"): "viewer",
    ("DELETE", "/orgs/{org_id}/conversations/{conversation_id}"): "viewer",
}
KEYS_MAY = {
    ("GET", p)
    for p in [
        "/orgs/{org_id}/documents",
        "/orgs/{org_id}/documents/{document_id}",
        "/orgs/{org_id}/knowledge-bases",
        "/orgs/{org_id}/knowledge-bases/{kb_id}/folders",
        "/orgs/{org_id}/knowledge-bases/{kb_id}/documents",
        "/orgs/{org_id}/documents/{document_id}/versions",
        "/orgs/{org_id}/documents/{document_id}/text",
        "/orgs/{org_id}/documents/{document_id}/versions/{version_id}/file",
        "/orgs/{org_id}/tags",
    ]
} | {
    ("POST", p)
    for p in [
        "/orgs/{org_id}/knowledge-bases/{kb_id}/documents",
        "/orgs/{org_id}/documents/{document_id}/versions",
        "/orgs/{org_id}/search",
    ]
}
UPLOADS = {
    ("POST", "/orgs/{org_id}/knowledge-bases/{kb_id}/documents"),
    ("POST", "/orgs/{org_id}/documents/{document_id}/versions"),
}
PUBLIC = {"/auth/sign-up", "/auth/sign-in", "/invitations/preview", "/invitations/join"}
BODIES = {
    ("PUT", "/orgs/{org_id}/connectors/google/app"): {
        "client_id": "123-abc.apps.googleusercontent.com",
        "client_secret": "0123456789",
    },
    ("POST", "/orgs/{org_id}/connectors"): {"folder": "rootfolder01"},
    ("POST", "/orgs/{org_id}/evaluation/cases"): {"question": "Who pays?", "kind": "none"},
    ("POST", "/orgs/{org_id}/evaluation/questions"): {"language": "en"},
    ("POST", "/orgs/{org_id}/evaluation/runs"): {"language": "en"},
    ("POST", "/orgs/{org_id}/research"): {"topic": "The contract"},
    ("POST", "/orgs/{org_id}/ask"): {"question": "When does the contract end?"},
    ("PATCH", "/orgs/{org_id}/conversations/{conversation_id}"): {"title": "x"},
    ("POST", "/orgs/{org_id}/search"): {"query": "contract"},
    ("PATCH", "/orgs/{org_id}"): {"name": "N"},
    ("PATCH", "/orgs/{org_id}/members/{user_id}"): {"role": "viewer"},
    ("POST", "/orgs/{org_id}/invitations"): {"email": "a@example.test", "role": "viewer"},
    ("POST", "/orgs/{org_id}/teams"): {"name": "T"},
    ("POST", "/orgs/{org_id}/api-keys"): {"name": "K", "access": "read"},
    ("POST", "/orgs/{org_id}/knowledge-bases"): {"name": "B"},
    ("PATCH", "/orgs/{org_id}/knowledge-bases/{kb_id}"): {"name": "B"},
    ("PUT", "/orgs/{org_id}/knowledge-bases/{kb_id}/access"): {"grants": []},
    ("POST", "/orgs/{org_id}/knowledge-bases/{kb_id}/folders"): {"name": "F"},
    ("PATCH", "/orgs/{org_id}/documents/{document_id}"): {"title": "T"},
    ("PUT", "/orgs/{org_id}/documents/{document_id}/access"): {"restricted": False},
}


def routes(app: FastAPI) -> set[tuple[str, str]]:
    return {
        (m.upper(), p.removeprefix(API)) for p, ops in app.openapi()["paths"].items() if p.startswith(API) for m in ops
    }


def test_every_organization_route_has_a_rule(app: FastAPI) -> None:
    assert {r for r in routes(app) if r[1].startswith("/orgs/{org_id}")} == set(RULES)


async def test_everything_else_needs_a_session(app: FastAPI) -> None:
    others = [r for r in routes(app) if not r[1].startswith("/orgs/{org_id}") and r[1] not in PUBLIC]
    assert len(others) >= 8
    for method, path in others:
        bodies = {"/me/password": {"current": "x", "new": GOOD}, "/invitations/accept": {"token": "t" * 30}}
        r = await browser(app).request(method, path, json=bodies.get(path, {"name": "x"}))
        assert r.status_code == 401, (method, path)


async def test_every_route_against_every_caller(app: FastAPI) -> None:
    owner, org, _ = await register(app)
    callers = {"owner": owner}
    for role in ("viewer", "editor", "admin"):
        callers[role], _ = await join(app, owner, org, role)
    outsider, foreign_org, _ = await register(app, "Other company")
    key = (await owner.post(f"/orgs/{org}/api-keys", json={"name": "k", "access": "write"})).json()["key"]
    foreign_key = (await outsider.post(f"/orgs/{foreign_org}/api-keys", json={"name": "k", "access": "write"})).json()[
        "key"
    ]
    order, checked = ["viewer", "editor", "admin", "owner"], 0
    for (method, path), lowest in RULES.items():
        real = path.replace("{org_id}", str(org))
        for part in (
            "kb_id",
            "folder_id",
            "version_id",
            "user_id",
            "invitation_id",
            "team_id",
            "key_id",
            "document_id",
            "conversation_id",
            "research_id",
            "case_id",
            "connector_id",
            "run_id",
        ):
            real = real.replace("{" + part + "}", str(uuid4()))
        body = BODIES.get((method, path))
        expected: list[tuple[str, Client, set[int]]] = [
            ("nobody", browser(app), {401}),
            ("forged session", browser(app, cookie="session=" + "f" * 43), {401}),
            (
                "forged key",
                browser(app, authorization="Bearer clp_" + "f" * 43),
                {401} if (method, path) in KEYS_MAY else {403},
            ),
            ("other tenant", outsider, {404}),
            (
                "other tenant's key",
                browser(app, authorization=f"Bearer {foreign_key}"),
                {404} if (method, path) in KEYS_MAY else {403},
            ),
            (
                "own key",
                browser(app, authorization=f"Bearer {key}"),
                {200, 404} if (method, path) in KEYS_MAY else {403},
            ),
        ]
        for role in order:
            allowed = order.index(role) >= order.index(lowest)
            expected.append(
                (
                    role,
                    callers[role],
                    {200, 201, 204, 404, 409, *([503] if path.endswith("/ask") else [])} if allowed else {403},
                )
            )
        for who, client, codes in expected:
            extra = {"x-file-name": "a.txt"} if (method, path) in UPLOADS else {}
            r = await client.request(method, real, json=body, headers=extra)
            assert r.status_code in codes, (who, method, path, r.status_code, r.text)
            checked += 1
    assert checked == len(RULES) * 10


async def test_known_ids_of_another_tenant_are_useless(app: FastAPI, admin: psycopg.Connection) -> None:
    """The attacker is owner of an own organization and knows every id of the victim."""
    victim, theirs, _ = await register(app)
    member = (await victim.get("/me")).json()["id"]
    team = (await victim.post(f"/orgs/{theirs}/teams", json={"name": "T"})).json()["id"]
    invitation = (await victim.post(f"/orgs/{theirs}/invitations", json={"email": mail(), "role": "viewer"})).json()[
        "id"
    ]
    key = (await victim.post(f"/orgs/{theirs}/api-keys", json={"name": "k", "access": "read"})).json()["id"]
    _knowledge_base(admin, theirs)
    document = admin.execute("SELECT id FROM documents WHERE org_id = %s", (theirs,)).fetchone()[0]
    attacker, mine, _ = await register(app)
    me = (await attacker.get("/me")).json()["id"]
    for method, path, body in (
        ("PATCH", f"members/{member}", {"role": "viewer"}),
        ("DELETE", f"members/{member}", None),
        ("DELETE", f"invitations/{invitation}", None),
        ("DELETE", f"teams/{team}", None),
        ("PUT", f"teams/{team}/members/{me}", None),
        ("DELETE", f"api-keys/{key}", None),
        ("GET", f"documents/{document}", None),
    ):
        assert (await attacker.request(method, f"/orgs/{mine}/{path}", json=body)).status_code == 404, path
    assert (await attacker.get(f"/orgs/{mine}/documents")).json()["documents"] == []
    assert len((await victim.get(f"/orgs/{theirs}/teams")).json()) == 1


# ----- API keys and history -----


async def test_key_rights(app: FastAPI) -> None:
    owner, org, _ = await register(app)
    viewer, _ = await join(app, owner, org, "viewer")
    made = (await viewer.post(f"/orgs/{org}/api-keys", json={"name": "script", "access": "read"})).json()
    assert made["key"].startswith("clp_") and made["key"][:10] == made["prefix"]
    listed = (await owner.get(f"/orgs/{org}/api-keys")).json()
    assert len(listed) == 1 and "key" not in listed[0]
    await owner.post(f"/orgs/{org}/api-keys", json={"name": "owner's", "access": "write"})
    assert len((await viewer.get(f"/orgs/{org}/api-keys")).json()) == 1  # not the owner's
    script = browser(app, authorization=f"Bearer {made['key']}")
    assert (await script.get(f"/orgs/{org}/documents")).status_code == 200
    assert (await owner.delete(f"/orgs/{org}/api-keys/{made['id']}")).status_code == 204
    assert (await script.get(f"/orgs/{org}/documents")).status_code == 401


async def test_changes_are_recorded_and_paged(app: FastAPI) -> None:
    owner, org, _ = await register(app)
    for i in range(5):
        await owner.post(f"/orgs/{org}/teams", json={"name": f"Team {i}"})
    await owner.post(f"/orgs/{org}/teams", json={"name": "Team 0"})  # refused, so it leaves no record
    first = (await owner.get(f"/orgs/{org}/audit?limit=4")).json()
    rest = (await owner.get(f"/orgs/{org}/audit?limit=4&before={first['next_before']}")).json()
    actions = [e["action"] for e in first["entries"] + rest["entries"]]
    assert actions == ["team.created"] * 5 + ["organization.created"] and rest["next_before"] is None
    assert first["entries"][0]["actor"] == "Olga Owner"


async def test_unknown_fields_are_refused(app: FastAPI) -> None:
    owner, _org, _ = await register(app)
    assert (await owner.patch("/me", json={"name": "x", "email_verified_at": "2026-01-01"})).status_code == 422
