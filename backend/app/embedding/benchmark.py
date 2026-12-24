"""Compares search methods on Belebele: the same passages and questions in all 13 languages, written by people.

Run: python -m app.embedding.benchmark --models e5-small bge-m3 --out results
Data: facebook/belebele, licence CC-BY-SA 4.0. It is downloaded, not shipped.
Finished models are kept in the output folder, so a stopped run continues where it was.
"""

import argparse
import json
import os
import platform
import time
from collections import Counter
from collections.abc import Sequence
from math import log
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt

from app.retrieval.terms import index_terms, query_groups

from .engine import Vectors, load, web_client
from .models import MODELS

LANGUAGES = {
    "en": "eng_Latn", "pl": "pol_Latn", "ru": "rus_Cyrl", "zh": "zho_Hans", "de": "deu_Latn", "fr": "fra_Latn", "es": "spa_Latn",
    "ar": "arb_Arab", "hi": "hin_Deva", "bg": "bul_Cyrl", "uk": "ukr_Cyrl", "ja": "jpn_Jpan", "tr": "tur_Latn",
}  # fmt: skip
Scores = npt.NDArray[np.float64]


def dataset(origin: str, folder: Path, size: int) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """The same `size` passages, and one question for each, in every language. Row i is the answer to question i."""
    folder.mkdir(parents=True, exist_ok=True)
    rows: dict[str, dict[tuple[str, int], dict[str, Any]]] = {}
    with web_client(origin) as client:
        for language, name in LANGUAGES.items():
            file = folder / f"{name}.jsonl"
            if not file.exists():
                r = client.get(f"/datasets/facebook/belebele/resolve/main/data/{name}.jsonl")
                r.raise_for_status()
                file.write_bytes(r.content)
            items = [json.loads(line) for line in file.read_text(encoding="utf-8").splitlines() if line.strip()]
            rows[language] = {(i["link"], int(i["question_number"])): i for i in items}
    chosen: dict[str, tuple[str, int]] = {}
    for key in sorted(set.intersection(*(set(r) for r in rows.values()))):
        chosen.setdefault(rows["en"][key]["flores_passage"], key)
    keys = sorted(chosen.values())[:size]
    return (
        {x: [r[k]["flores_passage"] for k in keys] for x, r in rows.items()},
        {x: [r[k]["question"] for k in keys] for x, r in rows.items()},
    )


def bm25(passages: Sequence[str], questions: Sequence[str], language: str) -> Scores:
    """The same formula as the SQL in app/retrieval/search.py."""
    indexed = [index_terms(p, language) for p in passages]
    average = sum(n for _, n in indexed) / len(indexed)
    postings: dict[str, dict[int, int]] = {}
    for i, (terms, _) in enumerate(indexed):
        for term, tf in terms.items():
            postings.setdefault(term, {})[i] = tf
    scores = np.zeros((len(questions), len(passages)))
    for q, question in enumerate(questions):
        for group in query_groups(question, [language]):
            hits: Counter[int] = Counter()
            for term in group:
                for i, tf in postings.get(term, {}).items():
                    hits[i] = max(hits[i], tf)
            weight = log(1 + (len(passages) - len(hits) + 0.5) / (len(hits) + 0.5))
            for i, tf in hits.items():
                scores[q, i] += weight * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * indexed[i][1] / average))
    return scores


def ranks(scores: Scores) -> npt.NDArray[np.int64]:
    """Position of the right passage for each question, starting at 1. Ties count against the method."""
    right = np.diag(scores)[:, None]
    return np.asarray((scores >= right).sum(1), dtype=np.int64)


def fuse(a: Scores, b: Scores) -> Scores:
    """Reciprocal rank fusion of the best 50 of each, as in the product."""
    total = np.zeros_like(a)
    for s in (a, b):
        place = (-s).argsort(axis=1, kind="stable").argsort(axis=1) + 1
        total += np.where((place <= 50) & (s > 0), 1 / (60 + place), 0)
    return total


def summary(r: npt.NDArray[np.int64]) -> dict[str, float]:
    return {
        "first": round(float((r <= 1).mean()), 4),
        "top5": round(float((r <= 5).mean()), 4),
        "mrr10": round(float(np.where(r <= 10, 1 / r, 0).mean()), 4),
    }


def average(parts: Sequence[dict[str, float]]) -> dict[str, float]:
    return {k: round(sum(p[k] for p in parts) / len(parts), 4) for k in parts[0]}


def measure(
    key: str,
    passages: dict[str, list[str]],
    questions: dict[str, list[str]],
    words: dict[str, Scores],
    models: Path,
    origin: str,
) -> dict[str, Any]:
    print(f"\n[{key}] model hazirlaniyor / loading", flush=True)
    engine = load(
        MODELS[key], models, origin, progress=lambda name, n: print(f"  {name}: {n >> 20} MB   ", end="\r", flush=True)
    )
    p: dict[str, Vectors] = {}
    q: dict[str, Vectors] = {}
    reading = 0.0
    for language in LANGUAGES:
        at = time.perf_counter()
        p[language] = engine.embed(passages[language], "passage")
        reading += time.perf_counter() - at
        q[language] = engine.embed(questions[language], "query")
        print(f"  {language} ok", flush=True)
    single = []
    for text in questions["tr"][:20]:
        at = time.perf_counter()
        engine.embed([text], "query")
        single.append(time.perf_counter() - at)
    dense = {(a, b): np.asarray(q[a] @ p[b].T, dtype=np.float64) for a in LANGUAGES for b in LANGUAGES}
    own = {x: summary(ranks(dense[x, x])) for x in LANGUAGES}
    hybrid = {x: summary(ranks(fuse(words[x], dense[x, x]))) for x in LANGUAGES}
    right = np.concatenate([np.diag(s) for s in dense.values()])
    wrong = np.concatenate([(s - np.eye(len(s)) * 9).max(1) for s in dense.values()])
    marks = [1, 5, 25, 50, 75, 95, 99]
    return {
        "same_language": average(list(own.values())), "hybrid_same_language": average(list(hybrid.values())),
        "other_language": average([summary(ranks(s)) for (a, b), s in dense.items() if a != b]),
        "languages": own, "hybrid_languages": hybrid,
        "question_in": {a: average([summary(ranks(dense[a, b])) for b in LANGUAGES if b != a]) for a in LANGUAGES},
        "similarity_right": dict(zip(map(str, marks), np.percentile(right, marks).round(4).tolist(), strict=True)),
        "similarity_best_wrong": dict(zip(map(str, marks), np.percentile(wrong, marks).round(4).tolist(), strict=True)),
        "passages_per_second": round(sum(map(len, passages.values())) / reading, 1),
        "query_ms": round(float(np.median(single)) * 1000, 1), "download_mb": round(MODELS[key].weights.size / 1e6),
    }  # fmt: skip


def report(results: dict[str, Any]) -> str:
    """Short enough for one screenshot."""
    line = "{:<14}{:>9}{:>9}{:>11}{:>11}{:>9}{:>9}{:>7}"
    out = [
        "Dogru bolum ilk sirada / ilk 5'te bulundu (yuzde)", "Right passage found first / among the first 5 (percent)", "",
        line.format("", "ayni dil", "ilk 5", "baska dil", "ilk 5", "hibrit", "bolum/s", "ms"),
    ]  # fmt: skip
    share = "{:.1f}".format
    w = results["words"]["same_language"]
    out.append(line.format("kelime", share(w["first"] * 100), share(w["top5"] * 100), "-", "-", "-", "-", "-"))
    for key, r in results["models"].items():
        if "error" in r:
            out.append(f"{key:<14}HATA: {r['error'][:80]}")
            continue
        s, o, h = r["same_language"], r["other_language"], r["hybrid_same_language"]
        out.append(line.format(key, *(share(x * 100) for x in (s["first"], s["top5"], o["first"], o["top5"], h["first"])), r["passages_per_second"], round(r["query_ms"])))  # fmt: skip
    out += ["", f"{results['size']} bolum ve soru x 13 dil, {results['cores']} cekirdek, {results['processor']}"]
    return "\n".join(out)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", nargs="+", choices=list(MODELS), default=list(MODELS))
    parser.add_argument("--out", type=Path, default=Path("results"))
    parser.add_argument("--models-dir", type=Path, default=Path("data/models"))
    parser.add_argument("--origin", default="https://huggingface.co")
    parser.add_argument("--size", type=int, default=250)
    a = parser.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    print("Veri indiriliyor / downloading data", flush=True)
    passages, questions = dataset(a.origin, a.models_dir / "belebele", a.size)
    words = {x: bm25(passages[x], questions[x], x) for x in LANGUAGES}
    by_language = {x: summary(ranks(s)) for x, s in words.items()}
    results: dict[str, Any] = {
        "size": len(passages["en"]), "cores": os.cpu_count(), "processor": platform.machine(),
        "words": {"same_language": average(list(by_language.values())), "languages": by_language}, "models": {},
    }  # fmt: skip
    for key in a.models:
        kept = a.out / f"{key}-{results['size']}.json"
        if kept.exists():
            results["models"][key] = json.loads(kept.read_text())
        else:
            try:
                results["models"][key] = measure(key, passages, questions, words, a.models_dir, a.origin)
                kept.write_text(json.dumps(results["models"][key], indent=1))
            except Exception as exc:  # one model must not cost the others
                results["models"][key] = {"error": f"{type(exc).__name__}: {exc}"}
                print(f"  HATA: {exc}", flush=True)
        (a.out / "sonuc.json").write_text(json.dumps(results, indent=1))
        (a.out / "sonuc.txt").write_text(report(results), encoding="utf-8")
    print("\n" + report(results), flush=True)


if __name__ == "__main__":
    main()
