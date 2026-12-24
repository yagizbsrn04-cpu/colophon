"""Turns a file into headings, paragraphs and tables. Runs only inside the sandbox process."""

import csv
import io
import re
import subprocess
import unicodedata
from collections.abc import Callable, Iterable, Iterator
from itertools import pairwise
from pathlib import Path
from typing import Any, NotRequired, TypedDict

MAX_PAGES, MAX_ROWS, MAX_CHARS = 5_000, 200_000, 20_000_000


class Block(TypedDict):
    kind: str  # heading, text or table
    text: str
    level: NotRequired[int]
    page: NotRequired[int]


class Unreadable(Exception):
    """A lasting problem with the file. The code is shown to the person."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


_CONTROL = re.compile(r"[\x00-\x08\x0b\x0e-\x1f\x7f\ud800-\udfff\ufffe\uffff]")


def clean(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x0c", "\n").replace("\xa0", " ").replace("\xad", "")
    return re.sub(r"[ \t]+", " ", _CONTROL.sub("", text)).strip()


def _row(cells: Iterable[Any]) -> str:
    values = [clean(str(c)).replace("\n", " ") if c is not None else "" for c in cells]
    while values and not values[-1]:
        values.pop()
    return " | ".join(values)


def _table(rows: Iterable[Iterable[Any]], page: int | None = None) -> Iterator[Block]:
    lines = [line for r in rows if (line := _row(r)).strip(" |")]
    if lines:
        block: Block = {"kind": "table", "text": "\n".join(lines)}
        if page is not None:
            block["page"] = page
        yield block


_BIDI_MARKS = re.compile(r"[\u200e\u200f\u202a-\u202e\u2066-\u2069]")
_ARABIC_SHAPES = re.compile(r"[\ufb50-\ufdff\ufe70-\ufefc]+")


_BULLET = re.compile(r"(?m)^[ \t]*([•●▪◦‣■○*])[ \t]*\n\s*(?=\S)")
_NEW_LINE = re.compile(r"[•●▪◦‣■○*–—-] |\(?\w{1,3}[.)] ")  # noqa: RUF001
_NO_SPACES = re.compile(r"[\u3000-\u30ff\u3400-\u9fff\uff00-\uffef]")


def join_lines(paragraph: str) -> str:
    """A PDF stores drawn lines. A line that reaches the right edge goes on in the next one, a shorter line ends there."""
    lines = [line.strip() for line in paragraph.split("\n")]
    edge = max(map(len, lines)) * 0.75
    out = lines[0]
    for before, line in pairwise(lines):
        if len(before) < edge or len(before) < 25 or _NEW_LINE.match(line):
            out += "\n" + line
        elif _NO_SPACES.match(before[-1]) and _NO_SPACES.match(line):
            out += line
        else:
            out += " " + line
    return out


def pdf(path: Path) -> Iterator[Block]:
    """Poppler's pdftotext. In our comparison it read 12 of 13 languages without a mistake in the test files;

    PDFium mixed up the word order in Cyrillic files with several fonts and doubled letters in Hindi.
    """
    target = Path("text")  # the sandbox works in a folder of its own
    command = ["pdftotext", "-enc", "UTF-8", "-l", str(MAX_PAGES + 1), str(path), str(target)]
    done = subprocess.run(command, capture_output=True)  # noqa: S603
    if done.returncode:
        raise Unreadable("protected" if b"password" in done.stderr.lower() else "damaged")
    text = _BIDI_MARKS.sub("", target.read_text(encoding="utf-8", errors="replace"))
    # Files made for printing store the drawn shape of an Arabic letter instead of the letter
    text = _ARABIC_SHAPES.sub(lambda m: unicodedata.normalize("NFKC", m[0]), text)
    # Some programs store the joined letters lam and alef in reverse. These two word starts do not exist in Arabic
    text = re.sub(r"(?<!\w)([وفبك]?)ا([أإآا])ل", r"\1ال\2", text)  # noqa: RUF001
    pages = text.split("\f")
    if pages and not pages[-1].strip():
        pages.pop()
    if len(pages) > MAX_PAGES:
        raise Unreadable("too_long")
    for number, page in enumerate((_BULLET.sub(r"\1 ", p) for p in pages), 1):
        yield {"kind": "page", "text": "", "page": number}
        for paragraph in re.split(r"\n\s*\n", page):
            if body := join_lines(clean(paragraph)):
                yield {"kind": "text", "text": body, "page": number}


def docx(path: Path) -> Iterator[Block]:
    from docx import Document
    from docx.table import Table

    for item in Document(str(path)).iter_inner_content():
        if isinstance(item, Table):
            yield from _table([c.text for c in row.cells] for row in item.rows)
            continue
        text, style = clean(item.text), (item.style.style_id if item.style else "") or ""
        level = re.fullmatch(r"(?:Heading|berschrift|Titre|Balk|Nagwek)\s?([1-6])", style)
        if text:
            yield (
                {"kind": "heading", "text": text, "level": int(level[1])}
                if level
                else (
                    {"kind": "heading", "text": text, "level": 1}
                    if style == "Title"
                    else {"kind": "text", "text": text}
                )
            )


def pptx(path: Path) -> Iterator[Block]:
    from pptx import Presentation

    def shapes(group: Any) -> Iterator[Any]:
        for shape in group:
            if shape.shape_type == 6:  # a group
                yield from shapes(shape.shapes)
            else:
                yield shape

    for number, slide in enumerate(Presentation(str(path)).slides, 1):
        yield {"kind": "page", "text": "", "page": number}
        title = slide.shapes.title
        if title is not None and (text := clean(title.text_frame.text)):
            yield {"kind": "heading", "text": text.replace("\n", " "), "level": 1, "page": number}
        for shape in shapes(slide.shapes):
            if title is not None and shape.shape_id == title.shape_id:
                continue
            if shape.has_text_frame and (text := clean(shape.text_frame.text)):
                yield {"kind": "text", "text": text, "page": number}
            elif getattr(shape, "has_table", False) and shape.has_table:
                yield from _table(([c.text for c in row.cells] for row in shape.table.rows), page=number)
        if slide.has_notes_slide and (text := clean(slide.notes_slide.notes_text_frame.text)):
            yield {"kind": "text", "text": text, "page": number}


def xlsx(path: Path) -> Iterator[Block]:
    from openpyxl import load_workbook

    # Stored results instead of formulas; nothing is calculated and no link is followed.
    # An open file, because openpyxl judges paths by their ending and stored files have none.
    book, rows = load_workbook(path.open("rb"), read_only=True, data_only=True, keep_links=False), 0
    for number, sheet in enumerate(book.worksheets, 1):
        lines = []
        for row in sheet.iter_rows(values_only=True):
            rows += 1
            if rows > MAX_ROWS:
                raise Unreadable("too_long")
            if any(c is not None for c in row):
                lines.append(row)
        if lines:
            yield {"kind": "heading", "text": clean(sheet.title), "level": 1, "page": number}
            yield from _table(lines, page=number)


def decode(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig",):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    from charset_normalizer import from_bytes

    best = from_bytes(raw[:200_000]).best()
    if best is None:
        raise Unreadable("damaged")
    return raw.decode(best.encoding, errors="replace")


def txt(path: Path) -> Iterator[Block]:
    for paragraph in re.split(r"\n\s*\n", decode(path.read_bytes()).replace("\r\n", "\n")):
        if text := clean(paragraph):
            yield {"kind": "text", "text": text}


def csv_file(path: Path) -> Iterator[Block]:
    text = decode(path.read_bytes())
    try:
        dialect: Any = csv.Sniffer().sniff(text[:20_000], ",;\t|")
    except csv.Error:
        dialect = csv.excel
    csv.field_size_limit(1_000_000)
    try:
        rows = list(csv.reader(io.StringIO(text, newline=""), dialect))
    except csv.Error:
        raise Unreadable("damaged") from None
    if len(rows) > MAX_ROWS:
        raise Unreadable("too_long")
    yield from _table(rows)


PARSERS: dict[str, Callable[[Path], Iterator[Block]]] = {
    "pdf": pdf,
    "docx": docx,
    "pptx": pptx,
    "xlsx": xlsx,
    "txt": txt,
    "csv": csv_file,
}


def parse(kind: str, path: Path) -> dict[str, Any]:
    blocks: list[Block] = []
    pages: dict[int, bool] = {}
    size = 0
    for block in PARSERS[kind](path):
        page = block.get("page")
        if page is not None:
            pages[page] = pages.get(page, False) or bool(block["text"])
        if block["kind"] == "page":
            continue
        size += len(block["text"])
        if size > MAX_CHARS:
            raise Unreadable("too_long")
        blocks.append(block)
    if not blocks:
        raise Unreadable("no_text")
    empty = [p for p, has_text in pages.items() if not has_text] if kind == "pdf" else []
    return {"blocks": blocks, "pages": len(pages) or None, "empty_pages": empty}
