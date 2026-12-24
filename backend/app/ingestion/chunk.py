"""Splits a document along its own structure. Passages never cross a heading and never overlap,

so that putting them in a row gives back the document.
"""

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass

from .parse import Block

TARGET, LIMIT = 1_200, 1_800  # characters; about 300 and 450 tokens of English, more of Chinese or Japanese
# The full-width marks end Chinese and Japanese sentences
_SENTENCE = re.compile(r"(?<=[.!?…؟।])\s+|(?<=[。！？])|\n")  # noqa: RUF001


@dataclass(slots=True)
class Passage:
    heading_path: list[str]
    text: str
    page_from: int | None
    page_to: int | None
    char_start: int = 0
    char_end: int = 0


def _split_text(text: str, limit: int) -> Iterator[str]:
    """At sentence ends where possible, then at spaces, then anywhere."""
    rest = text
    while len(rest) > limit:
        ends = [m.end() for m in _SENTENCE.finditer(rest, 0, limit) if m.end() > limit // 3]
        cut = ends[-1] if ends else (rest.rfind(" ", limit // 3, limit) + 1 or limit)
        yield rest[:cut].strip()
        rest = rest[cut:].lstrip()
    if rest:
        yield rest


def _split_table(text: str, limit: int) -> Iterator[str]:
    """Between rows. The first row is repeated, because values mean nothing without their column names."""
    lines = text.split("\n")
    header = lines[0] if len(lines[0]) < limit // 3 else ""
    part: list[str] = []
    size = 0
    for i, line in enumerate(lines):
        for piece in _split_text(line, limit - len(header) - 1):
            if part and size + len(piece) > limit:
                yield "\n".join(part)
                part = [header] if header and i > 0 else []
                size = len(header)
            part.append(piece)
            size += len(piece) + 1
    if part:
        yield "\n".join(part)


def split(blocks: Iterable[Block]) -> list[Passage]:
    passages: list[Passage] = []
    path: list[tuple[int, str]] = []
    open_passage: Passage | None = None

    def close() -> None:
        nonlocal open_passage
        if open_passage is not None:
            passages.append(open_passage)
            open_passage = None

    for block in blocks:
        page = block.get("page")
        if block["kind"] == "heading":
            close()
            level = block.get("level", 1)
            path = [p for p in path if p[0] < level] + [(level, block["text"][:200])]
            continue
        table = block["kind"] == "table"
        for piece in (_split_table if table else _split_text)(block["text"], LIMIT):
            fits = open_passage is not None and not table and len(open_passage.text) + len(piece) + 2 <= TARGET
            if fits and open_passage is not None:
                open_passage.text += "\n\n" + piece
                open_passage.page_to = page
            else:
                close()
                open_passage = Passage([t for _, t in path], piece, page, page)
        if table:
            close()
    close()
    if not passages and path:  # nothing but headings
        passages.append(Passage([], "\n".join(t for _, t in path), None, None))
    position = 0
    for passage in passages:
        passage.char_start, passage.char_end = position, position + len(passage.text)
        position = passage.char_end + 2
    return passages
