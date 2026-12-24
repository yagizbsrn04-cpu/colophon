"""Where original files live. Names are built from ids only, so nothing a person types becomes a path."""

import asyncio
import os
import shutil
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Protocol
from uuid import UUID, uuid4


class Storage(Protocol):
    async def adopt(self, temporary: Path, key: str) -> None: ...
    async def delete_prefix(self, prefix: str) -> None: ...
    def read(self, key: str) -> AsyncIterator[bytes]: ...
    def local_copy(self, key: str) -> Path: ...


def document_prefix(org: UUID, kb: UUID, document: UUID) -> str:
    return f"{org}/{kb}/{document}"


class LocalStorage:
    """Files on a disk that the API and the worker share."""

    def __init__(self, root: Path) -> None:
        self._root = root.resolve()
        self.incoming = self._root / "incoming"
        self.incoming.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        parts = key.split("/")
        for part in parts:
            UUID(part)  # raises for anything that is not an id, so no "..", no absolute path
        if not 2 <= len(parts) <= 4:
            raise ValueError("unexpected storage key")
        return self._root.joinpath(*parts)

    def temporary(self) -> Path:
        return self.incoming / uuid4().hex

    async def adopt(self, temporary: Path, key: str) -> None:
        target = self._path(key)

        def move() -> None:
            target.parent.mkdir(parents=True, exist_ok=True)
            os.chmod(temporary, 0o640)
            os.replace(temporary, target)

        await asyncio.to_thread(move)

    async def delete_prefix(self, prefix: str) -> None:
        path = self._path(prefix)

        def remove() -> None:
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink(missing_ok=True)

        await asyncio.to_thread(remove)

    async def read(self, key: str) -> AsyncIterator[bytes]:
        with await asyncio.to_thread(self._path(key).open, "rb") as file:
            while block := await asyncio.to_thread(file.read, 1 << 18):
                yield block

    def local_copy(self, key: str) -> Path:
        return self._path(key)

    def stored(self) -> dict[str, float]:
        """Every stored file with the time it was written."""
        return {
            "/".join(p.relative_to(self._root).parts): p.stat().st_mtime
            for p in self._root.glob("*-*/*-*/*-*/*-*")
            if p.is_file()
        }

    def clear_incoming(self, before: float) -> None:
        for path in self.incoming.iterdir():
            if path.stat().st_mtime < before:
                path.unlink(missing_ok=True)
