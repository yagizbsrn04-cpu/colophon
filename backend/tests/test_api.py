import io
import json
import logging
from collections.abc import AsyncIterator

import httpx
import psycopg
import pytest
from conftest import Server, settings_for
from fastapi import FastAPI
from pydantic import BaseModel, ValidationError
from sqlalchemy import text

from app.core.logging import JsonFormatter, redact
from app.core.settings import Settings
from app.main import create_app

SECRET = "Correct-Horse-9"


class Login(BaseModel):
    email: str
    password: int  # wrong on purpose: a text password must fail validation and must not come back


def with_test_routes(app: FastAPI) -> FastAPI:
    @app.post("/test/login")
    async def login(body: Login) -> None: ...

    @app.get("/test/crash/{item}")
    async def crash(item: str) -> None:
        raise RuntimeError(f"connect postgresql://app:{SECRET}@db/x failed")

    @app.get("/test/sql")
    async def sql(statement: str) -> None:
        async with app.state.database.without_tenant() as c:
            await c.execute(text(statement))

    return app


@pytest.fixture
async def client(server: Server) -> AsyncIterator[httpx.AsyncClient]:
    app = with_test_routes(
        create_app(settings_for(server, max_body_bytes=2048, metrics_token="m" * 32, statement_timeout_ms=300))
    )
    transport = httpx.ASGITransport(app, raise_app_exceptions=False)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport, base_url="http://localhost") as c,
    ):
        yield c


@pytest.fixture
def logs() -> io.StringIO:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    logging.root.addHandler(handler)
    return stream


async def test_health_and_readiness(client: httpx.AsyncClient) -> None:
    assert (await client.get("/healthz")).json() == {"status": "ok"}
    ready = await client.get("/readyz")
    assert (ready.status_code, ready.json()["database"]) == (200, "ok")


async def test_not_ready_with_an_old_schema(client: httpx.AsyncClient, admin: psycopg.Connection) -> None:
    current = admin.execute("SELECT version_num FROM migrations.alembic_version").fetchone()[0]
    admin.execute("UPDATE migrations.alembic_version SET version_num = '0001'")
    try:
        ready = await client.get("/readyz")
    finally:
        admin.execute("UPDATE migrations.alembic_version SET version_num = %s", (current,))
    assert (ready.status_code, ready.json()["schema_revision"]) == (503, "0001")


async def test_database_outage_is_reported_not_leaked(server: Server) -> None:
    settings = settings_for(server).model_copy(
        update={
            "database_url": type(settings_for(server).database_url)(
                f"postgresql+psycopg://app_api:{SECRET}@127.0.0.1:1/x"
            )
        }
    )
    app = with_test_routes(create_app(settings))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app, raise_app_exceptions=False), base_url="http://localhost"
    ) as c:
        assert (await c.get("/healthz")).status_code == 200
        assert (await c.get("/readyz")).status_code == 503
        failed = await c.get("/test/sql", params={"statement": "SELECT 1"})
    assert failed.status_code == 503 and failed.headers["retry-after"] == "5" and SECRET not in failed.text


async def test_errors_have_one_shape(client: httpx.AsyncClient) -> None:
    for response, status, code in (
        (await client.get("/nothing"), 404, "not_found"),
        (await client.post("/healthz"), 405, "method_not_allowed"),
        (await client.post("/test/login", json={}), 422, "invalid_input"),
        (await client.get("/test/crash/1"), 500, "internal"),
        (await client.get("/test/sql", params={"statement": "SELECT pg_sleep(2)"}), 503, "unavailable"),
        (await client.get("/test/sql", params={"statement": "SELECT * FROM users"}), 403, "forbidden"),
    ):
        body = response.json()
        assert (response.status_code, body["code"]) == (status, code)
        assert response.headers["content-type"] == "application/problem+json"
        assert body["request_id"] == response.headers["x-request-id"]


async def test_secrets_stay_out_of_answers_and_logs(client: httpx.AsyncClient, logs: io.StringIO) -> None:
    rejected = await client.post("/test/login?token=" + SECRET, json={"email": "a@b.co", "password": SECRET})
    crashed = await client.get("/test/crash/person@example.com", headers={"authorization": f"Bearer {SECRET}"})
    assert SECRET not in rejected.text + crashed.text and "postgresql" not in crashed.text
    written = logs.getvalue()
    lines = [json.loads(line) for line in written.splitlines()]
    assert any(x["message"] == "unhandled error" and "RuntimeError" in x["exception"] for x in lines)
    assert SECRET not in written and "person@example.com" not in written
    assert {x["route"] for x in lines if x["message"] == "request"} == {"/test/login", "/test/crash/{item}"}


def test_redaction() -> None:
    dirty = {
        "api_key": "k",
        "nested": [{"Set-Cookie": "c"}],
        "note": "password=hunter2 sk-ant-api03-abcdefghijkl",
        "ok": "tea",
    }
    assert redact(dirty) == {
        "api_key": "[redacted]",
        "nested": [{"Set-Cookie": "[redacted]"}],
        "note": "password=[redacted] [redacted]",
        "ok": "tea",
    }


async def test_size_limit_holds_without_a_declared_length(client: httpx.AsyncClient) -> None:
    async def stream() -> AsyncIterator[bytes]:
        for _ in range(10):
            yield b"x" * 1000

    assert (await client.post("/test/login", content=b"x" * 5000)).status_code == 413
    assert (await client.post("/test/login", content=stream())).status_code == 413


async def test_request_id_accepts_only_safe_values(client: httpx.AsyncClient) -> None:
    assert (await client.get("/healthz", headers={"x-request-id": "trace-12345"})).headers[
        "x-request-id"
    ] == "trace-12345"
    assert (await client.get("/healthz", headers={"x-request-id": 'x"} injected'})).headers[
        "x-request-id"
    ] != 'x"} injected'


async def test_headers_hosts_and_metrics(client: httpx.AsyncClient) -> None:
    answer = await client.get("/healthz")
    assert (answer.headers["x-content-type-options"], answer.headers["cache-control"]) == ("nosniff", "no-store")
    assert (await client.get("/healthz", headers={"host": "evil.example"})).status_code == 400
    assert (await client.get("/metrics")).status_code == 404
    metrics = await client.get("/metrics", headers={"authorization": "Bearer " + "m" * 32})
    assert 'route="/healthz"' in metrics.text


async def test_api_description_is_public_only_outside_production(server: Server, client: httpx.AsyncClient) -> None:
    assert (await client.get("/api/v1/openapi.json")).json()["info"]["title"] == "Colophon API"
    production = settings_for(server).model_copy(update={"environment": "production"})
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(create_app(production)), base_url="http://localhost"
    ) as c:
        assert (await c.get("/api/v1/openapi.json")).status_code == 404


def test_configuration_is_checked(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("COLOPHON_DATABASE_URL", raising=False)
    with pytest.raises(ValidationError, match="database_url"):
        Settings(_env_file=None)
    with pytest.raises(ValidationError, match="ALLOWED_HOSTS"):
        Settings(_env_file=None, environment="production", database_url="postgresql+psycopg://x")
    assert SECRET not in repr(Settings(_env_file=None, database_url=f"postgresql+psycopg://a:{SECRET}@h/d"))
