"""Reading files, in the same sandbox the worker uses."""

import json
import time
from pathlib import Path

import files
import pytest

from app.ingestion.chunk import LIMIT, split
from app.ingestion.language import SUPPORTED, detect_language
from app.ingestion.parse import Unreadable
from app.ingestion.sandbox import parse_safely

SAMPLES = Path(__file__).parents[2] / "frontend/samples/text"


async def read(tmp_path: Path, kind: str, data: bytes, **limits: float) -> dict:
    path = tmp_path / "file"
    path.write_bytes(data)
    return await parse_safely(kind, path, **limits)


async def test_word_keeps_headings_and_tables(tmp_path: Path) -> None:
    passages = split((await read(tmp_path, "docx", files.docx()))["blocks"])
    assert [(p.heading_path, p.text.split("\n")[0][:20]) for p in passages] == [
        (["Tedarik sözleşmesi"], "Taraflardan her biri"),
        (["Tedarik sözleşmesi", "Ödeme"], "Faturalar 30 gün içi"),
        (["Tedarik sözleşmesi", "Ödeme"], "Kalem | Tutar"),
        (["Fesih"], "Erken fesih yüzde 4 "),
    ]


async def test_excel_powerpoint_pdf(tmp_path: Path) -> None:
    sheet = split((await read(tmp_path, "xlsx", files.xlsx()))["blocks"])
    assert (
        sheet[0].heading_path == ["Lieferanten"]
        and sheet[0].text == "Name | Betrag | Fällig\nNordwind | 1200 | 2027-06-30\nSüd | 80.5"
    )
    slide = split((await read(tmp_path, "pptx", files.pptx()))["blocks"])
    assert slide[0].heading_path == ["Итоги квартала"] and "Подробности" in slide[0].text and slide[0].page_from == 1
    paper = await read(tmp_path, "pdf", files.pdf("First page about notice.", "", "Third page about payment."))
    assert (paper["pages"], paper["empty_pages"]) == (3, [2])
    assert [(p.page_from, p.page_to) for p in split(paper["blocks"])] == [(1, 3)]


@pytest.mark.parametrize(
    ("text", "encoding"),
    [
        ("Zażółć gęślą jaźń na polecenie zarządu spółki.", "cp1250"),
        ("Договор вступает в силу с момента подписания сторонами.", "cp1251"),
        ("İğdır şubesi için ödeme günü", "utf-8"),
        ("契約期間は二年とする。", "utf-16"),
        ("契約は書面で解除できる。通知は三十日前までに行う。", "shift_jis"),
    ],
)
async def test_text_in_old_encodings(tmp_path: Path, text: str, encoding: str) -> None:
    assert (await read(tmp_path, "txt", text.encode(encoding)))["blocks"][0]["text"] == text


async def test_csv_with_semicolons_and_quotes(tmp_path: Path) -> None:
    result = await read(tmp_path, "csv", b'Ad;Tutar\n"Kaya; Ltd";"1.200,50"\n')
    assert result["blocks"][0]["text"] == "Ad | Tutar\nKaya; Ltd | 1.200,50"


@pytest.mark.parametrize(
    ("kind", "data", "code"),
    [
        ("pdf", files.pdf("secret", password="x"), "protected"),
        ("pdf", b"%PDF-1.7 broken", "damaged"),
        ("docx", files.docx()[:900], "damaged"),
        ("pdf", files.pdf("", ""), "no_text"),
        ("txt", b"  \n\n ", "no_text"),
    ],
    ids=["password", "broken pdf", "cut docx", "scan without text", "blank"],
)
async def test_unreadable_files_say_why(tmp_path: Path, kind: str, data: bytes, code: str) -> None:
    with pytest.raises(Unreadable) as e:
        await read(tmp_path, kind, data)
    assert e.value.code == code


async def test_a_document_cannot_read_the_server(tmp_path: Path) -> None:
    try:
        text = json.dumps(await read(tmp_path, "docx", files.external_entity()))
    except Unreadable:
        return
    assert "root:" not in text


async def test_memory_and_time_limits_hold(tmp_path: Path) -> None:
    with pytest.raises(Unreadable) as e:
        await read(tmp_path, "txt", b"word " * 30_000_000, memory=300 * 1024 * 1024)
    assert e.value.code in ("too_complex", "damaged", "too_long")
    started = time.monotonic()
    with pytest.raises(Unreadable) as e:
        await read(tmp_path, "csv", b"a,b\n" * 3_000_000, wall=0.2)
    assert e.value.code == "too_complex" and time.monotonic() - started < 3


def test_long_text_is_split_at_sentences_without_loss() -> None:
    text = " ".join(f"Sentence number {i} says something about delivery." for i in range(400))
    parts = split([{"kind": "text", "text": text}])
    assert all(len(p.text) <= LIMIT for p in parts) and all(p.text.endswith(".") for p in parts)
    assert " ".join(p.text for p in parts) == text
    assert all(a.char_end + 2 == b.char_start for a, b in zip(parts, parts[1:], strict=False))
    japanese = split([{"kind": "text", "text": "契約は書面で解除できる。" * 400}])
    assert (
        all(p.text.endswith("。") for p in japanese)
        and "".join(p.text for p in japanese) == "契約は書面で解除できる。" * 400
    )
    assert max(len(p.text) for p in split([{"kind": "text", "text": "x" * 9000}])) == LIMIT


def test_long_tables_repeat_their_header() -> None:
    parts = split(
        [{"kind": "table", "text": "\n".join(["Name | Amount"] + [f"Supplier {i} | {i * 10}" for i in range(400)])}]
    )
    assert len(parts) > 3 and all(p.text.startswith("Name | Amount\n") for p in parts)
    assert sum(p.text.count("Supplier") for p in parts) == 400


@pytest.mark.parametrize("language", SUPPORTED)
def test_language_of_a_document(language: str) -> None:
    texts = json.loads((SAMPLES / f"{language}.json").read_text(encoding="utf-8"))
    assert detect_language(" ".join(texts.values())) == language


def test_no_guess_without_text() -> None:
    assert detect_language("1200 | 80.5") is None


@pytest.mark.parametrize(
    ("drawn", "read"),
    [
        ("Late submissions are not accommodated, so plan\naccordingly to meet your grade.", "Late submissions are not accommodated, so plan accordingly to meet your grade."),
        ("A heading\nThe first sentence of the text is long and continues\nhere.", "A heading\nThe first sentence of the text is long and continues here."),
        ("• the first point of this list is long enough\n• the second point of this list is long", "• the first point of this list is long enough\n• the second point of this list is long"),
        ("契約はいつでも書面で解除することができますが、その場合は三か月前までに\n通知します。", "契約はいつでも書面で解除することができますが、その場合は三か月前までに通知します。"),
        ("Name\nAge\nTown", "Name\nAge\nTown"),
    ],
)  # fmt: skip
def test_drawn_lines_become_sentences(drawn: str, read: str) -> None:
    from app.ingestion.parse import join_lines

    assert join_lines(drawn) == read
