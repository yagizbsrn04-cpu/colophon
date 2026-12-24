"""Cuts answers into claims and compares them with their sources. No model is involved here."""

import re
from dataclasses import dataclass

import regex

NOT_FOUND = "NOT_FOUND"
_MARKER = re.compile(r"\s*\[(\d{1,2}(?:\s*,\s*\d{1,2})*)\]")
# A sentence ends at a full stop before a space, at a CJK or Hindi full stop, or at a new line. "3. Mai" and "Art. 5" go on.
_END = regex.compile(r"(?<=\p{L}{3}|[)\]\"'”»%\d]{2}|\p{L}\d)[.!?…]+[\"'”»)]*(?=\s|$)|[。！？।؟]+[」』”]*|\n+")  # noqa: RUF001
_NUMBER = regex.compile(r"\p{Nd}+(?:[.,:/\u00a0\u202f']\p{Nd}+)*")
_LIST_NUMBER = re.compile(r"^\s*(?:\d{1,2}[.)]|[-*•])\s+")


@dataclass(slots=True)
class Claim:
    start: int  # in the cleaned answer
    end: int
    text: str
    sources: list[int]  # numbers the model named, starting at 1


def sentences(text: str) -> list[tuple[int, int]]:
    out, start = [], 0
    for m in _END.finditer(text):
        # "[2]." and ". [2]": markers behind the full stop still belong to the sentence
        end = m.end() if "\n" not in m[0] else m.start()
        if marker := re.compile(r"(?:[ \t]*\[\d[\d, ]*\])+").match(text, end):
            end = marker.end()
        if end <= start:
            start = max(start, m.end())
            continue
        out.append((start, end))
        start = max(end, m.end())
    out.append((start, len(text)))
    cleaned = []
    for a, b in out:
        while a < b and text[a].isspace():
            a += 1
        while b > a and text[b - 1].isspace():
            b -= 1
        if regex.search(r"\p{L}|\p{N}", text[a:b]):
            cleaned.append((a, b))
    return cleaned


def read_answer(raw: str, count: int) -> tuple[str, list[Claim]]:
    """The answer without its markers, and its claims. Numbers of sources that do not exist are dropped."""
    out, claims, at = "", [], 0
    for a, b in sentences(raw):
        out += _MARKER.sub("", raw[at:a])
        named = [int(n) for m in _MARKER.finditer(raw[a:b]) for n in m[1].split(",")]
        text = _MARKER.sub("", raw[a:b]).strip()
        lead = m.end() if (m := _LIST_NUMBER.match(text)) else 0
        if text[lead:]:
            claims.append(
                Claim(
                    len(out) + lead,
                    len(out) + len(text),
                    text[lead:],
                    [n for n in dict.fromkeys(named) if 1 <= n <= count],
                )
            )
        out += text
        at = b
    return out, claims


def numbers(text: str) -> set[str]:
    """Numbers without their separators: 1.500,00 and 1,500.00 are both 1500."""
    found = set()
    for m in _NUMBER.finditer(text):
        digits = "".join(str(int(c)) if c.isdigit() else c for c in m[0])
        digits = re.sub(r"[.,]0{1,2}$", "", digits) if re.search(r"\d[.,]\d{2}$|\d[.,]0$", digits) else digits
        found |= {p.lstrip("0") or "0" for p in re.split(r"[:/]", re.sub(r"[.,\u00a0\u202f']", "", digits))}
    return found


def missing_numbers(claim: str, source: str) -> set[str]:
    """Numbers of the claim that the source does not contain. Single digits are often written as words, so they pass."""
    have = numbers(source)
    return {n for n in numbers(claim) - have if len(n) > 1}


def tokens_about(text: str) -> int:
    """A careful guess: every CJK character counts, other scripts three letters each."""
    wide = len(regex.findall(r"[\p{Han}\p{Hiragana}\p{Katakana}\p{Devanagari}\p{Arabic}]", text))
    return wide + (len(text) - wide) // 3 + 1


def is_not_found(raw: str) -> bool:
    return raw.strip().strip(".`*\"' ").upper().replace(" ", "_").startswith(NOT_FOUND)
