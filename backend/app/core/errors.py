"""Every error leaves the API in one shape (RFC 9457) and without internal detail."""

import logging
from collections.abc import Awaitable, Callable
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg import errors as pg
from sqlalchemy.exc import DBAPIError
from sqlalchemy.exc import TimeoutError as PoolTimeout
from starlette.exceptions import HTTPException

from .logging import request_id

log = logging.getLogger("app.errors")


class AppError(Exception):
    """An expected failure with a message that is safe and useful to show."""

    def __init__(self, status: int, code: str, detail: str, headers: dict[str, str] | None = None) -> None:
        super().__init__(detail)
        self.status, self.code, self.detail, self.headers = status, code, detail, headers


def problem(
    status: int, code: str, detail: str, *, headers: dict[str, str] | None = None, **extra: Any
) -> JSONResponse:
    body = {"type": "about:blank", "title": HTTPStatus(status).phrase, "status": status, "code": code, "detail": detail}
    return JSONResponse(
        body | {"request_id": request_id.get()} | extra, status, media_type="application/problem+json", headers=headers
    )


def _unavailable() -> JSONResponse:
    return problem(
        503, "unavailable", "The service is busy or starting. Try again shortly.", headers={"Retry-After": "5"}
    )


def _database_problem(exc: DBAPIError) -> JSONResponse | None:
    match exc.orig:
        case pg.InsufficientPrivilege():
            log.warning("database refused a statement", extra={"sqlstate": exc.orig.sqlstate})
            return problem(403, "forbidden", "You are not allowed to do this.")
        case pg.Error(sqlstate="CO001"):
            return problem(409, "last_owner", "An organization needs at least one owner.")
        case pg.UniqueViolation():
            return problem(409, "conflict", "This already exists.")
        case pg.ForeignKeyViolation():
            return problem(409, "conflict", "This refers to something that does not exist or is still in use.")
        case pg.QueryCanceled():
            log.error("statement timeout")
            return _unavailable()
        case pg.OperationalError():
            log.error("database unavailable", extra={"error": type(exc.orig).__name__})
            return _unavailable()
    return None


def install_error_handlers(app: FastAPI) -> None:
    async def on_app_error(_: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, AppError)  # noqa: S101 - narrows the type; Starlette dispatches by class
        return problem(exc.status, exc.code, exc.detail, headers=exc.headers)

    async def on_http(_: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, HTTPException)  # noqa: S101
        return problem(
            exc.status_code, HTTPStatus(exc.status_code).name.lower(), str(exc.detail), headers=dict(exc.headers or {})
        )

    async def on_validation(_: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, RequestValidationError)  # noqa: S101
        # The rejected input is left out: it can hold a password.
        fields = [{"field": ".".join(map(str, e["loc"])), "message": e["msg"]} for e in exc.errors()]
        return problem(422, "invalid_input", "Some fields are missing or not valid.", errors=fields)

    async def on_database(_: Request, exc: Exception) -> JSONResponse:
        if isinstance(exc, DBAPIError) and (known := _database_problem(exc)):
            return known
        if isinstance(exc, PoolTimeout):
            log.error("no free database connection")
            return _unavailable()
        return unexpected(exc)

    handlers: dict[type[Exception], Callable[[Request, Exception], Awaitable[JSONResponse]]] = {
        AppError: on_app_error,
        HTTPException: on_http,
        RequestValidationError: on_validation,
        DBAPIError: on_database,
        PoolTimeout: on_database,
    }
    for kind, handler in handlers.items():
        app.add_exception_handler(kind, handler)


def unexpected(exc: Exception) -> JSONResponse:
    log.error("unhandled error", exc_info=exc)
    return problem(500, "internal", "Something went wrong on our side. Quote the request id if you report it.")
