"""Decides what a file is from its content. The name only has to agree."""

import zipfile
from dataclasses import dataclass
from pathlib import Path

from app.core.errors import AppError

MIME = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "txt": "text/plain",
    "csv": "text/csv",
}
_OFFICE = {"word/document.xml": "docx", "xl/workbook.xml": "xlsx", "ppt/presentation.xml": "pptx"}
MAX_UNPACKED, MAX_ENTRIES, MAX_RATIO = 400 * 1024 * 1024, 10_000, 200


@dataclass(frozen=True, slots=True)
class FileType:
    extension: str

    @property
    def mime(self) -> str:
        return MIME[self.extension]


def _refuse(code: str, detail: str) -> AppError:
    return AppError(422, code, detail)


def _office_type(path: Path) -> str | None:
    try:
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
    except (zipfile.BadZipFile, ValueError, NotImplementedError, OSError):
        raise _refuse("file_damaged", "The file is damaged.") from None
    names = {e.filename for e in entries}
    unpacked = sum(e.file_size for e in entries)
    if len(entries) > MAX_ENTRIES or unpacked > MAX_UNPACKED or unpacked > MAX_RATIO * max(path.stat().st_size, 1024):
        raise _refuse("file_unsafe", "The file unpacks to an unreasonable size.")
    if any(n.lower().endswith("vbaproject.bin") for n in names):
        raise _refuse("file_unsafe", "Files with macros are not accepted.")
    return next((kind for marker, kind in _OFFICE.items() if marker in names), None)


def detect(path: Path, name: str) -> FileType:
    extension = name.rpartition(".")[2].lower()
    if extension not in MIME:
        raise _refuse("file_type", "This file type is not supported.")
    with path.open("rb") as file:
        head = file.read(1 << 16)
    if not head:
        raise _refuse("file_empty", "The file is empty.")
    found: str | None
    if b"%PDF-" in head[:1024]:
        found = "pdf"
    elif head.startswith(b"PK\x03\x04"):
        found = _office_type(path)
    elif head.startswith(b"\xd0\xcf\x11\xe0"):
        raise _refuse("file_protected", "The file is protected with a password or saved in an old Office format.")
    elif extension in ("txt", "csv") and _is_text(head):
        found = extension
    else:
        found = None
    if found != extension:
        raise _refuse("file_mismatch", "The content does not match the file's name.")
    return FileType(extension)


def _is_text(head: bytes) -> bool:
    if head.startswith((b"\xff\xfe", b"\xfe\xff")):
        return True
    control = sum(1 for b in head if b < 32 and b not in b"\t\n\r\f")
    return b"\x00" not in head and control * 100 <= len(head)
