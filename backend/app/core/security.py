"""Passwords and tokens. Tokens are random, so a fast hash is enough; passwords are not, so they get Argon2id."""

import asyncio
import hashlib
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

_hasher = PasswordHasher()  # Argon2id with the library's current defaults
_DUMMY = _hasher.hash(secrets.token_urlsafe(16))
_slots = asyncio.Semaphore(4)  # each hash takes 64 MB; more at once would let sign-ins exhaust memory

MIN_PASSWORD, MAX_PASSWORD = 12, 128


def new_token(prefix: str = "") -> str:
    return prefix + secrets.token_urlsafe(32)


def token_hash(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


async def hash_password(password: str) -> str:
    async with _slots:
        return await asyncio.to_thread(_hasher.hash, password)


async def verify_password(password: str, stored: str | None) -> bool:
    """Takes the same time for an unknown account, so the answer time does not reveal who has one."""

    def check() -> bool:
        try:
            return _hasher.verify(stored or _DUMMY, password) and stored is not None
        except (VerificationError, InvalidHashError):
            return False

    async with _slots:
        return await asyncio.to_thread(check)


def is_guessable(password: str, *personal: str) -> bool:
    lowered = password.casefold()
    parts = {w for p in personal for w in p.casefold().replace("@", " ").replace(".", " ").split() if len(w) >= 4}
    leftover = lowered
    for word in parts | {"password", "qwerty", "123456", "abcdef", "letmein", "welcome", "admin"}:
        leftover = leftover.replace(word, "")
    return len(set(lowered)) < 5 or len(leftover) < 6
