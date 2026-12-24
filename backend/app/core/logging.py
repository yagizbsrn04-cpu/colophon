"""JSON logs, one object per line, with secrets removed before anything is written."""

import json
import logging
import re
import sys
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

request_id: ContextVar[str | None] = ContextVar("request_id", default=None)

_SECRET_NAME = re.compile(
    r"passw|secret|token|authorization|cookie|api_?key|credential|ciphertext|dsn|database_url", re.I
)
_SECRET_VALUE = [
    (re.compile(r"(?i)\b(bearer|basic)\s+[\w.~+/=-]{8,}"), r"\1 [redacted]"),
    (re.compile(r"\bsk-[\w-]{12,}"), "[redacted]"),
    (re.compile(r"(\w+://[^:/\s@]+:)[^@\s]+@"), r"\1[redacted]@"),
    (re.compile(r"(?i)\b(password|token|secret|api_?key)(\s*[=:]\s*)[^\s,;&]+"), r"\1\2[redacted]"),
]
_STANDARD = set(logging.makeLogRecord({}).__dict__) | {"message", "asctime", "taskName", "color_message"}


def redact(value: Any, name: str = "") -> Any:
    if name and _SECRET_NAME.search(name):
        return "[redacted]"
    if isinstance(value, dict):
        return {str(k): redact(v, str(k)) for k, v in value.items()}
    if isinstance(value, list | tuple | set):
        return [redact(v) for v in value]
    if isinstance(value, str):
        for pattern, replacement in _SECRET_VALUE:
            value = pattern.sub(replacement, value)
    return value


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": redact(record.getMessage()),
        }
        if current := request_id.get():
            entry["request_id"] = current
        entry |= {k: redact(v, k) for k, v in record.__dict__.items() if k not in _STANDARD}
        if record.exc_info:
            entry["exception"] = redact(self.formatException(record.exc_info))
        return json.dumps(entry, default=str, ensure_ascii=False)


def configure_logging(level: str) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    logging.root.handlers = [handler]
    logging.root.setLevel(level)
    logging.getLogger("httpx").setLevel(logging.WARNING)  # it writes full addresses, which can hold secrets
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logging.getLogger(name).handlers = []
        logging.getLogger(name).propagate = name != "uvicorn.access"  # the access log is written by our middleware
