"""How the API and the worker ask for vectors."""

import time
from collections.abc import Sequence
from typing import Literal, Protocol

import httpx
import numpy as np

from .models import MODELS, Model


class EmbeddingUnavailable(Exception):
    """The model is still loading or the service is away. Word search works without it."""


class Embedder(Protocol):
    chat_percent: int | None

    @property
    def model(self) -> Model: ...
    async def ready(self) -> bool: ...
    async def embed(self, texts: Sequence[str], kind: Literal["query", "passage"], seconds: float) -> list[str]: ...
    async def close(self) -> None: ...


class RemoteEmbedder:
    def __init__(self, url: str, model: str) -> None:
        self._client = httpx.AsyncClient(base_url=url, timeout=2)
        self._model = MODELS[model]
        self._asked, self._ready = 0.0, False
        self.chat_percent: int | None = None  # progress of the download for the model that writes answers

    @property
    def model(self) -> Model:
        return self._model

    async def ready(self) -> bool:
        """Asks at most every five seconds, so that a stopped service does not slow every search down."""
        if time.monotonic() - self._asked > 5:
            self._asked = time.monotonic()
            try:
                state = (await self._client.get("/status")).json()
                self.chat_percent = state.get("chat_percent")
                self._ready = bool(state["ready"]) and state["id"] == self._model.id
            except (httpx.HTTPError, ValueError, KeyError):
                self._ready = False
        return self._ready

    async def embed(self, texts: Sequence[str], kind: Literal["query", "passage"], seconds: float) -> list[str]:
        """Vectors in the text form that PostgreSQL reads."""
        try:
            r = await self._client.post("/embed", json={"texts": list(texts), "kind": kind}, timeout=seconds)
            r.raise_for_status()
        except httpx.HTTPError as exc:
            self._ready = False
            raise EmbeddingUnavailable(type(exc).__name__) from None
        vectors = np.frombuffer(r.content, dtype="<f4").reshape(len(texts), self._model.dimensions)
        if not np.isfinite(vectors).all():
            raise EmbeddingUnavailable("not a number")
        return ["[" + ",".join(f"{x:.7g}" for x in v) + "]" for v in vectors.tolist()]

    async def close(self) -> None:
        await self._client.aclose()
