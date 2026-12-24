"""Secrets of other services, encrypted before they reach the database.

AES-256-GCM. The purpose and the organization are part of the seal, so a value copied to another row or tenant does not open.
"""

import secrets
from uuid import UUID

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .settings import Settings


class SecretsUnavailable(Exception):
    """No key is configured, or it is not the key the value was sealed with."""


class SecretBox:
    def __init__(self, settings: Settings) -> None:
        key = settings.secrets_key.get_secret_value() if settings.secrets_key else ""
        self._cipher = AESGCM(bytes.fromhex(key)) if key else None

    @property
    def ready(self) -> bool:
        return self._cipher is not None

    def seal(self, value: str, org: UUID, purpose: str) -> bytes:
        if self._cipher is None:
            raise SecretsUnavailable
        nonce = secrets.token_bytes(12)
        return nonce + self._cipher.encrypt(nonce, value.encode(), f"{org}:{purpose}".encode())

    def open(self, sealed: bytes, org: UUID, purpose: str) -> str:
        if self._cipher is None:
            raise SecretsUnavailable
        try:
            return self._cipher.decrypt(sealed[:12], sealed[12:], f"{org}:{purpose}".encode()).decode()
        except InvalidTag:
            raise SecretsUnavailable from None
