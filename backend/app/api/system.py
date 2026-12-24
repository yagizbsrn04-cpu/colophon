import hmac
import logging

from fastapi import APIRouter, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.core.database import Database
from app.core.errors import AppError
from app.core.settings import Settings

log = logging.getLogger("app.health")
router = APIRouter(tags=["system"])


class Health(BaseModel):
    status: str


class Readiness(BaseModel):
    status: str
    database: str
    schema_revision: str | None


@router.get("/healthz")
async def live() -> Health:
    """The process is running. Says nothing about its dependencies, so a database outage does not restart it."""
    return Health(status="ok")


@router.get("/readyz", responses={503: {"model": Readiness}})
async def ready(request: Request, response: Response) -> Readiness:
    """The service can do work: the database answers and has the schema this version expects."""
    database: Database = request.app.state.database
    expected: str = request.app.state.expected_revision
    try:
        async with database.without_tenant() as connection:
            found = (await connection.execute(text("SELECT version_num FROM migrations.alembic_version"))).scalar()
    except (SQLAlchemyError, OSError) as exc:
        log.error("not ready", extra={"error": type(exc).__name__})
        response.status_code = 503
        return Readiness(status="unavailable", database="unreachable", schema_revision=None)
    if found != expected:
        response.status_code = 503
        return Readiness(status="unavailable", database="wrong schema version", schema_revision=found)
    return Readiness(status="ok", database="ok", schema_revision=found)


@router.get("/metrics", include_in_schema=False)
async def metrics(request: Request) -> Response:
    settings: Settings = request.app.state.settings
    expected = settings.metrics_token.get_secret_value() if settings.metrics_token else None
    given = request.headers.get("authorization", "").removeprefix("Bearer ")
    if not expected or not hmac.compare_digest(given.encode(), expected.encode()):
        raise AppError(404, "not_found", "Not Found")
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
