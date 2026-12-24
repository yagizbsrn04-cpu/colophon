"""The model service: one process holds the model, the API and the worker ask it. Reachable inside the network only."""

import logging
import threading
import time
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, Response
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.logging import configure_logging
from app.llm.models import CHAT_MODELS

from .engine import Engine, fetch, load, web_client
from .models import MODELS

log = logging.getLogger("app.embedding")


class ModelSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="COLOPHON_", env_file=".env", extra="ignore")

    embedding_model: str = "bge-m3"
    chat_model: str = Field("", description="Is downloaded here too, for the service that writes answers")
    models_dir: Path = Path("data/models")
    models_origin: str = "https://huggingface.co"
    embedding_threads: int = Field(0, ge=0, description="0 uses every core")


class Texts(BaseModel):
    texts: Annotated[list[Annotated[str, Field(max_length=20_000)]], Field(min_length=1, max_length=64)]
    kind: Literal["query", "passage"]


class Holder:
    """Loads the model in the background and keeps trying: a computer may be offline at first."""

    def __init__(self, settings: ModelSettings) -> None:
        self.settings, self.model = settings, MODELS[settings.embedding_model]
        self.engine: Engine | None = None
        self.stopping = threading.Event()
        self.megabytes = 0

    def run(self) -> None:
        wait = 5.0
        while not self.stopping.is_set():
            try:
                self.engine = load(
                    self.model,
                    self.settings.models_dir,
                    self.settings.models_origin,
                    self.settings.embedding_threads,
                    self._progress,
                )
                log.info("model ready", extra={"model": self.model.key})
                return
            except Exception as exc:
                log.error(
                    "model not loaded", extra={"model": self.model.key, "error": f"{type(exc).__name__}: {exc}"[:300]}
                )
            self.stopping.wait(wait)
            wait = min(wait * 2, 300)

    def _progress(self, name: str, size: int) -> None:
        if size >> 20 >= self.megabytes + 50 or size >> 20 < self.megabytes:
            self.megabytes = size >> 20
            log.info("downloading model", extra={"file": name, "megabytes": self.megabytes})


class ChatDownload:
    """The model for answers runs in another service. That one waits until the complete, checked file is there."""

    def __init__(self, settings: ModelSettings) -> None:
        self.settings, self.model = settings, CHAT_MODELS[settings.chat_model]
        self.done, self.bytes = False, 0

    def run(self) -> None:
        wait = 5.0
        while not self.done:
            try:
                with web_client(self.settings.models_origin) as client:
                    fetch(self.model, self.model.weights, self.settings.models_dir, client, self._progress)
                self.done = True
                log.info("answer model stored", extra={"model": self.model.key})
            except Exception as exc:
                log.error("answer model not stored", extra={"error": f"{type(exc).__name__}: {exc}"[:300]})
                time.sleep(wait)
                wait = min(wait * 2, 300)

    def _progress(self, size: int) -> None:
        self.bytes = size

    @property
    def percent(self) -> int:
        return 100 if self.done else min(99, self.bytes * 100 // max(self.model.weights.size, 1))


def create_app(settings: ModelSettings | None = None) -> FastAPI:
    settings = settings or ModelSettings()
    configure_logging("INFO")
    holder = Holder(settings)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.holder = holder
    threading.Thread(target=holder.run, name="model-loader", daemon=True).start()

    chat = ChatDownload(settings) if settings.chat_model else None
    if chat:
        threading.Thread(target=chat.run, name="chat-download", daemon=True).start()

    @app.get("/status")
    def status() -> dict[str, object]:
        return {
            "model": holder.model.key,
            "id": holder.model.id,
            "ready": holder.engine is not None,
            "chat_percent": chat.percent if chat else None,
        }

    @app.post("/embed", response_class=Response)
    def embed(body: Texts) -> Response:
        """The vectors as 32-bit floats, one after the other. Runs in a thread, so the service stays reachable."""
        if holder.engine is None:
            return Response(status_code=503, headers={"retry-after": "10"})
        return Response(
            holder.engine.embed(body.texts, body.kind).astype("<f4").tobytes(), media_type="application/octet-stream"
        )

    return app
