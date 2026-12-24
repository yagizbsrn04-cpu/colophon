"""Setting up a connection. This process can store secrets but never read them back; the worker does the rest."""

import base64
import hashlib
import re
import secrets
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Query
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import text

from app.core.database import Database, TenantContext
from app.core.errors import AppError
from app.core.ratelimit import CONNECT as CONNECT_LIMIT
from app.core.secrets import SecretBox
from app.core.settings import Settings
from app.identity.access import Access, Admin, Config, Db, Limiter, SignedIn
from app.identity.audit import record
from app.identity.schemas import Input
from app.jobs.queue import enqueue

from .google import consent_url
from .sync import CONNECT, REMOVE, SYNC, redirect_uri

router = APIRouter(tags=["connectors"])
_FOLDER = re.compile(
    r"^(?:https://drive\.google\.com/(?:drive/(?:u/\d+/)?folders/|open\?id=))?([A-Za-z0-9_-]{10,100})(?:[/?&#].*)?$"
)
MOST = 10


class AppIn(Input):
    client_id: Annotated[
        str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9.-]{5,200}\.apps\.googleusercontent\.com$")
    ]
    client_secret: Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=200)]


class ConnectIn(Input):
    folder: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = Field(
        description="Address of a folder in Google Drive"
    )


class ConsentOut(BaseModel):
    id: UUID
    url: str = Field(description="Google's page, where the person agrees")


class ConnectorOut(BaseModel):
    id: UUID
    provider: Literal["google_drive"]
    status: Literal["waiting", "connecting", "active", "reconnect", "failed", "removing"]
    error: str | None
    folder_name: str | None
    account: str | None
    kb_id: UUID | None
    syncing: bool
    files: int
    problems: int
    last_synced_at: datetime | None
    mine: bool = Field(description="Connected by the person who asks")


class ConnectorsOut(BaseModel):
    available: bool = Field(description="False if the server has no key to protect secrets")
    client_id: str | None = Field(description="Set once the access data of the organization's Google project is stored")
    redirect_uri: str
    connectors: list[ConnectorOut]


class ProblemOut(BaseModel):
    name: str
    status: Literal["skipped", "failed"]
    reason: str


def _missing() -> AppError:
    return AppError(404, "not_found", "This connection does not exist.")


@router.get("/orgs/{org_id}/connectors")
async def list_connectors(access: Admin, db: Db, settings: Config) -> ConnectorsOut:
    async with db.tenant(access.context) as c:
        client = (
            await c.execute(text("SELECT client_id FROM connector_apps WHERE provider = 'google_drive'"))
        ).scalar_one_or_none()
        rows = await c.execute(
            text(
                "SELECT id, provider, status, error, folder_name, account, kb_id, files, problems, last_synced_at, user_id = :u AS mine,"
                " EXISTS (SELECT 1 FROM jobs j WHERE j.kind = 'connector.sync' AND j.status IN ('pending', 'running') AND j.payload ->> 'connector_id' = k.id::text) AS syncing"
                " FROM connectors k ORDER BY created_at, id"
            ),
            {"u": access.user_id},
        )
        return ConnectorsOut(
            available=SecretBox(settings).ready,
            client_id=client,
            redirect_uri=redirect_uri(settings),
            connectors=[ConnectorOut(**r._mapping) for r in rows],
        )


@router.put("/orgs/{org_id}/connectors/google/app", status_code=204)
async def set_app(body: AppIn, access: Admin, db: Db, settings: Config) -> None:
    """The access data of the organization's own Google project. The secret can be replaced but never read."""
    box = _box(settings)
    async with db.tenant(access.context) as c:
        await c.execute(
            text(
                "INSERT INTO connector_apps (org_id, provider, client_id, secret_ciphertext) VALUES (:o, 'google_drive', :c, :s)"
                " ON CONFLICT (org_id, provider) DO UPDATE SET client_id = :c, secret_ciphertext = :s, updated_at = now()"
            ),
            {
                "o": access.context.org_id,
                "c": body.client_id,
                "s": box.seal(body.client_secret, access.context.org_id, "client"),
            },
        )
        await record(c, access, "connector.app_changed", "organization", access.context.org_id)


def _box(settings: Settings) -> SecretBox:
    box = SecretBox(settings)
    if not box.ready:
        raise AppError(503, "secrets_unavailable", "The server has no key to protect secrets.")
    return box


async def _consent(db: Database, access: Access, settings: Settings, connector: UUID, folder: str | None) -> ConsentOut:
    """A fresh one-time value and proof key for every attempt."""
    org, box = access.context.org_id, _box(settings)
    state, verifier = f"{org.hex}.{secrets.token_urlsafe(32)}", secrets.token_urlsafe(64)
    values: dict[str, Any] = {
        "i": connector, "o": org, "u": access.user_id, "h": hashlib.sha256(state.encode()).digest(),
        "v": box.seal(verifier, org, "verifier"),
    }  # fmt: skip
    async with db.tenant(access.context) as c:
        client = (
            await c.execute(text("SELECT client_id FROM connector_apps WHERE provider = 'google_drive'"))
        ).scalar_one_or_none()
        if client is None:
            raise AppError(409, "app_missing", "Store the access data of your Google project first.")
        if folder:
            await c.execute(
                text(
                    "DELETE FROM connectors WHERE status = 'waiting' AND kb_id IS NULL AND user_id = :u"
                ),  # attempts that were not finished
                {"u": access.user_id},
            )
            if (await c.execute(text("SELECT count(*) FROM connectors"))).scalar_one() >= MOST:
                raise AppError(409, "too_many_connections", f"At most {MOST} connections.")
            await c.execute(
                text(
                    "INSERT INTO connectors (id, org_id, user_id, provider, folder_id, status, state_hash, state_until, verifier_ciphertext)"
                    " VALUES (:i, :o, :u, 'google_drive', :f, 'waiting', :h, now() + interval '15 minutes', :v)"
                ),
                values | {"f": folder},
            )
        else:
            done = await c.execute(
                text(
                    "UPDATE connectors SET state_hash = :h, state_until = now() + interval '15 minutes', verifier_ciphertext = :v WHERE id = :i AND user_id = :u AND status <> 'removing'"
                ),
                values,
            )
            if not done.rowcount:
                raise _missing()
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return ConsentOut(id=connector, url=consent_url(settings, client, redirect_uri(settings), state, challenge))


@router.post("/orgs/{org_id}/connectors", status_code=201)
async def connect(body: ConnectIn, access: Admin, db: Db, settings: Config, limiter: Limiter) -> ConsentOut:
    await limiter.check(CONNECT_LIMIT, str(access.user_id))
    if not (match := _FOLDER.match(body.folder)):
        raise AppError(422, "folder_address", "This is not the address of a Google Drive folder.")
    return await _consent(db, access, settings, uuid4(), match[1])


@router.post("/orgs/{org_id}/connectors/{connector_id}/reconnect", status_code=201)
async def reconnect(connector_id: UUID, access: Admin, db: Db, settings: Config, limiter: Limiter) -> ConsentOut:
    """Only the person who connected it: the documents follow the rights of that account."""
    await limiter.check(CONNECT_LIMIT, str(access.user_id))
    return await _consent(db, access, settings, connector_id, None)


@router.get("/connectors/google/callback", include_in_schema=False)
async def callback(
    person: SignedIn,
    db: Db,
    settings: Config,
    state: Annotated[str, Query(max_length=200)] = "",
    code: Annotated[str, Query(max_length=2000)] = "",
    error: Annotated[str, Query(max_length=200)] = "",
) -> RedirectResponse:
    """Google sends the browser here. The value `state` proves that this person started it a moment ago."""

    def back(result: str) -> RedirectResponse:
        return RedirectResponse(
            f"/integrations?result={result}", 303, {"cache-control": "no-store", "referrer-policy": "no-referrer"}
        )

    try:
        org = UUID(state.partition(".")[0])
    except ValueError:
        return back("invalid")
    if error or not code:
        return back("declined")
    async with db.without_tenant() as c:
        member = (
            await c.execute(text("SELECT * FROM app.membership(:u, :o)"), {"u": person.user_id, "o": org})
        ).first()
    if member is None:
        return back("invalid")
    async with db.tenant(TenantContext(org, person.user_id, tuple(member.team_ids))) as c:
        connector = (
            await c.execute(
                text("SELECT app.finish_connection(:s, :c)"),
                {"s": hashlib.sha256(state.encode()).digest(), "c": _box(settings).seal(code, org, "code")},
            )
        ).scalar()
        if connector is None:
            return back("invalid")
        await enqueue(c, org, CONNECT, f"{connector}:{uuid4()}", {"connector_id": str(connector)})
    return back("connected")


@router.post("/orgs/{org_id}/connectors/{connector_id}/sync", status_code=202)
async def sync_now(connector_id: UUID, access: Admin, db: Db, limiter: Limiter) -> None:
    await limiter.check(CONNECT_LIMIT, str(access.user_id))
    async with db.tenant(access.context) as c:
        row = (await c.execute(text("SELECT status FROM connectors WHERE id = :i"), {"i": connector_id})).first()
        if row is None:
            raise _missing()
        if row.status == "failed":  # a new try after the reason was removed
            await c.execute(
                text("UPDATE connectors SET status = 'connecting', error = NULL WHERE id = :i"), {"i": connector_id}
            )
            await enqueue(
                c, access.context.org_id, CONNECT, f"{connector_id}:{uuid4()}", {"connector_id": str(connector_id)}
            )
        elif row.status == "active":
            waiting = await c.execute(
                text(
                    "SELECT 1 FROM jobs WHERE kind = 'connector.sync' AND status IN ('pending', 'running') AND payload ->> 'connector_id' = :i"
                ),
                {"i": str(connector_id)},
            )
            if not waiting.first():
                await enqueue(
                    c, access.context.org_id, SYNC, f"{connector_id}:{uuid4()}", {"connector_id": str(connector_id)}
                )
        else:
            raise AppError(409, "not_connected", "This connection is not active.")


@router.delete("/orgs/{org_id}/connectors/{connector_id}", status_code=204)
async def disconnect(connector_id: UUID, access: Admin, db: Db) -> None:
    """Withdraws the permission and deletes the documents that came from this folder."""
    async with db.tenant(access.context) as c:
        row = (
            await c.execute(
                text(
                    "UPDATE connectors SET status = 'removing', next_sync_at = NULL, state_hash = NULL WHERE id = :i RETURNING folder_name"
                ),
                {"i": connector_id},
            )
        ).first()
        if row is None:
            raise _missing()
        await enqueue(c, access.context.org_id, REMOVE, str(connector_id), {"connector_id": str(connector_id)})
        await record(c, access, "connector.removed", "connector", connector_id, name=row.folder_name or "")


@router.get("/orgs/{org_id}/connectors/{connector_id}/problems")
async def problems(connector_id: UUID, access: Admin, db: Db) -> list[ProblemOut]:
    """Files that were not taken over, and why. Empty for everybody but the person who connected the folder."""
    async with db.tenant(access.context) as c:
        rows = await c.execute(
            text(
                "SELECT name, status, reason FROM connector_items WHERE connector_id = :i AND status IN ('skipped', 'failed') ORDER BY status, lower(name) LIMIT 500"
            ),
            {"i": connector_id},
        )
        return [ProblemOut(**r._mapping) for r in rows]
