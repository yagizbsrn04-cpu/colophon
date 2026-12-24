"""Request limits in Redis, shared by all API processes."""

import hashlib
import logging
from dataclasses import dataclass
from typing import Any

from redis.asyncio import Redis
from redis.exceptions import RedisError

from .errors import AppError

log = logging.getLogger("app.ratelimit")
# Counting and setting the expiry in one step: a crash between them would otherwise block a person forever.
_COUNT = """
local n = redis.call('INCR', KEYS[1])
if n == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
return {n, redis.call('TTL', KEYS[1])}
"""


@dataclass(frozen=True, slots=True)
class Limit:
    name: str
    times: int
    seconds: int
    strict: bool = False  # without Redis: refuse (sign-in, sign-up) or let through (everything else)


SIGN_IN_ADDRESS = Limit("sign-in-ip", 30, 300, strict=True)
SIGN_IN_ACCOUNT = Limit("sign-in-account", 10, 900, strict=True)
SIGN_UP = Limit("sign-up", 10, 3600, strict=True)
INVITATION_LOOKUP = Limit("invitation-lookup", 30, 300, strict=True)
INVITE = Limit("invite", 50, 3600)
GENERAL = Limit("general", 600, 60)
SEARCH = Limit("search", 60, 60)
ASK = Limit("ask", 20, 60)
RESEARCH = Limit("research", 20, 3600)
MEASURE = Limit("measure", 20, 3600)
CONNECT = Limit("connect", 30, 3600)


class RateLimiter:
    def __init__(self, url: str) -> None:
        self._redis: Redis = Redis.from_url(url, socket_timeout=1, socket_connect_timeout=1)
        self._count: Any = self._redis.register_script(_COUNT)

    async def check(self, limit: Limit, subject: str) -> None:
        # Hashed, so email addresses do not lie around in Redis
        key = f"limit:{limit.name}:{hashlib.sha256(subject.casefold().encode()).hexdigest()[:32]}"
        try:
            used, wait = await self._count(keys=[key], args=[limit.seconds])
        except (RedisError, OSError) as exc:
            log.error("rate limiter unavailable", extra={"limit": limit.name, "error": type(exc).__name__})
            if limit.strict:
                raise AppError(503, "unavailable", "Try again shortly.", {"Retry-After": "5"}) from None
            return
        if used > limit.times:
            log.warning("rate limit reached", extra={"limit": limit.name})
            raise AppError(
                429, "too_many_requests", "Too many attempts. Try again later.", {"Retry-After": str(max(wait, 1))}
            )

    async def close(self) -> None:
        await self._redis.aclose()
