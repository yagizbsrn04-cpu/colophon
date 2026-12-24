"""Downloads a model once, checks it, and turns text into vectors on the processor."""

import functools
import hashlib
import logging
import os
import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Literal, Protocol

import httpx
import numpy as np
import numpy.typing as npt
import onnxruntime as ort
import tokenizers

from .models import File, Model

log = logging.getLogger("app.embedding")
Kind = Literal["query", "passage"]
Vectors = npt.NDArray[np.float32]


class ModelFileInvalid(Exception):
    """A downloaded file is not the one we measured and approved."""


def _digest(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


class Repository(Protocol):
    """Where a model comes from, and the name of its folder."""

    @property
    def key(self) -> str: ...
    @property
    def repository(self) -> str: ...


def fetch(
    model: Repository, file: File, folder: Path, client: httpx.Client, progress: Callable[[int], None] | None = None
) -> Path:
    """Continues an interrupted download. A file appears under its final name only when it is complete and checked."""
    target = folder / model.key / file.name.replace("/", "_")
    if target.exists():
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(target.suffix + ".part")
    have = part.stat().st_size if part.exists() else 0
    url = f"/{model.repository}/resolve/main/{file.name}"
    if not (file.size and have == file.size):
        with client.stream("GET", url, headers={"range": f"bytes={have}-"} if have else {}) as r:
            if r.status_code == 416:  # the partial file does not fit the server's file
                part.unlink(missing_ok=True)
            r.raise_for_status()
            resumed = r.status_code == 206
            with part.open("ab" if resumed else "wb") as f:
                for block in r.iter_bytes(1 << 20):
                    f.write(block)
                    if progress:
                        progress(f.tell())
    found = _digest(part)
    if file.sha256 and found != file.sha256:
        part.unlink()
        raise ModelFileInvalid(f"{model.repository}/{file.name} has checksum {found}")
    os.replace(part, target)
    return target


def web_client(origin: str) -> httpx.Client:
    return httpx.Client(base_url=origin, follow_redirects=True, timeout=httpx.Timeout(30, read=60))


class Engine:
    def __init__(self, model: Model, weights: Path, tokenizer: Path, threads: int = 0) -> None:
        self.model = model
        options = ort.SessionOptions()
        options.intra_op_num_threads = threads
        self._session = ort.InferenceSession(str(weights), options, providers=["CPUExecutionProvider"])
        words: Any = tokenizers.Tokenizer.from_file(str(tokenizer))
        self._tokenizer = words
        words.enable_truncation(model.max_tokens)
        words.no_padding()
        self._inputs: list[Any] = self._session.get_inputs()
        outputs = self._session.get_outputs()
        named = {o.name: o for o in outputs}
        self._output = next(
            (named[n].name for n in ("last_hidden_state", "token_embeddings") if n in named), outputs[0].name
        )
        self._lock = threading.Lock()
        self._counter = threading.Lock()
        self._urgent = 0  # searches that wait; indexing lets them pass between batches

    def embed(self, texts: Sequence[str], kind: Kind, batch: int = 8) -> Vectors:
        prefix = self.model.query_prefix if kind == "query" else self.model.passage_prefix
        encoded = [e.ids for e in self._tokenizer.encode_batch([prefix + t for t in texts])]
        result = np.zeros((len(texts), self.model.dimensions), dtype=np.float32)
        order = sorted(range(len(texts)), key=lambda i: len(encoded[i]))  # similar lengths together: less padding
        if kind == "query":
            with self._counter:
                self._urgent += 1
        try:
            for start in range(0, len(order), batch):
                some = order[start : start + batch]
                while kind == "passage" and self._urgent:
                    time.sleep(0.005)
                with self._lock:
                    result[some] = self._run([encoded[i] for i in some])
        finally:
            if kind == "query":
                with self._counter:
                    self._urgent -= 1
        return result

    def _run(self, ids: list[list[int]]) -> Vectors:
        width = max(1, *(len(i) for i in ids))
        tokens, mask = np.zeros((len(ids), width), dtype=np.int64), np.zeros((len(ids), width), dtype=np.int64)
        for row, one in enumerate(ids):
            tokens[row, : len(one)], mask[row, : len(one)] = one, 1
        feed: dict[str, npt.NDArray[Any]] = {}
        for wanted in self._inputs:
            if wanted.name == "input_ids":
                feed[wanted.name] = tokens
            elif wanted.name == "attention_mask":
                feed[wanted.name] = mask
            elif wanted.name == "token_type_ids":
                feed[wanted.name] = np.zeros_like(tokens)
            elif wanted.name == "position_ids":
                feed[wanted.name] = np.maximum(mask.cumsum(1) - 1, 0)
            elif wanted.name.startswith("past_key_values"):  # decoder models: no earlier text
                _, heads, _, size = wanted.shape
                kind = np.float16 if "16" in wanted.type else np.float32
                feed[wanted.name] = np.zeros((len(ids), heads, 0, size), dtype=kind)
            else:
                raise ValueError(f"unknown model input {wanted.name}")
        hidden = np.asarray(self._session.run([self._output], feed)[0], dtype=np.float32)
        if hidden.ndim == 2:
            pooled = hidden
        elif self.model.pooling == "mean":
            weight = mask[..., None].astype(np.float32)
            pooled = (hidden * weight).sum(1) / np.maximum(weight.sum(1), 1)
        elif self.model.pooling == "first":
            pooled = hidden[:, 0]
        else:
            pooled = hidden[np.arange(len(ids)), np.maximum(mask.sum(1) - 1, 0)]
        length = np.maximum(np.linalg.norm(pooled, axis=1, keepdims=True), 1e-9)
        normal: Vectors = np.asarray(pooled / length, dtype=np.float32)
        return normal


def load(
    model: Model, folder: Path, origin: str, threads: int = 0, progress: Callable[[str, int], None] | None = None
) -> Engine:
    paths = {}
    with web_client(origin) as client:
        for file in (model.tokenizer, model.weights, *model.extra):
            report = functools.partial(progress, file.name) if progress else None
            paths[file.name] = fetch(model, file, folder, client, report)
    return Engine(model, paths[model.weights.name], paths[model.tokenizer.name], threads)
