"""Request id, size limit, security headers, access log and metrics, in one pure ASGI layer that keeps streaming."""

import logging
import re
import time
from uuid import uuid4

from prometheus_client import Counter, Histogram
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .errors import problem, unexpected
from .logging import request_id

log = logging.getLogger("app.access")
REQUESTS = Counter("http_requests_total", "Requests by route and status", ["method", "route", "status"])
DURATION = Histogram("http_request_seconds", "Time until the response is complete", ["method", "route"])

_VALID_ID = re.compile(r"[A-Za-z0-9-]{8,64}")
_METHODS = {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"}
_HEADERS = [
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"no-referrer"),
    (b"cache-control", b"no-store"),
]


class _BodyTooLarge(HTTPException):
    """An HTTPException, because FastAPI turns any other error raised while reading a body into a plain 400."""

    def __init__(self, limit: int) -> None:
        super().__init__(413, f"The request is larger than {limit} bytes.")


class RequestLayer:
    def __init__(self, app: ASGIApp, max_body_bytes: int, max_upload_bytes: int) -> None:
        self.app, self.json_limit, self.upload_limit = app, max_body_bytes, max_upload_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = dict(scope["headers"])
        upload = headers.get(b"content-type") == b"application/octet-stream"  # only upload routes read such a body
        limit = self.upload_limit if upload else self.json_limit
        given = headers.get(b"x-request-id", b"").decode("latin-1")
        rid = given if _VALID_ID.fullmatch(given) else uuid4().hex
        token = request_id.set(rid)
        started, status, received = time.perf_counter(), 0, 0

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > limit:
                raise _BodyTooLarge(limit)
            return message

        async def tagged_send(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                present = {k.lower() for k, _ in message["headers"]}
                message["headers"] = [
                    *message["headers"],
                    (b"x-request-id", rid.encode()),
                    *(h for h in _HEADERS if h[0] not in present),
                ]
            await send(message)

        try:
            declared = headers.get(b"content-length", b"0")
            if declared.isdigit() and int(declared) > limit:
                raise _BodyTooLarge(limit)
            await self.app(scope, limited_receive, tagged_send)
        except _BodyTooLarge as exc:
            if not status:
                response = problem(413, "content_too_large", exc.detail)
                await response(scope, receive, tagged_send)
        except Exception as exc:
            if status:
                raise  # the response has begun, so the connection has to break
            await unexpected(exc)(scope, receive, tagged_send)
        finally:
            seconds = time.perf_counter() - started
            # The route template, not the path: ids stay out of metrics, and query strings out of logs.
            route = getattr(scope.get("route"), "path", "unmatched")
            method = scope["method"] if scope["method"] in _METHODS else "OTHER"
            REQUESTS.labels(method, route, status).inc()
            DURATION.labels(method, route).observe(seconds)
            log.info(
                "request", extra={"method": method, "route": route, "status": status, "ms": round(seconds * 1000, 1)}
            )
            request_id.reset(token)
