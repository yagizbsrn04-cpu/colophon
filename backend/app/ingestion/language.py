"""The main language of a document, among the languages the product supports."""

import re
from functools import lru_cache
from typing import Any

SUPPORTED = ["en", "pl", "ru", "zh", "de", "fr", "es", "ar", "hi", "bg", "uk", "ja", "tr"]
_CJK = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff]")
_KANA, _LETTERS = re.compile(r"[\u3040-\u30ff]"), re.compile(r"[^\W\d_]")


@lru_cache
def _model() -> Any:
    from py3langid.langid import MODEL_FILE, LanguageIdentifier

    model = LanguageIdentifier.from_model_file(MODEL_FILE, norm_probs=True)
    model.set_languages(SUPPORTED)
    return model


def detect_language(text: str) -> str | None:
    """None if there is too little text to tell."""
    sample = text[:20_000]
    letters = len(_LETTERS.findall(sample))
    if letters < (8 if _CJK.search(sample) else 20):  # one Chinese character says more than one letter
        return None
    if len(_KANA.findall(sample)) > letters * 0.05:  # kana appears only in Japanese
        return "ja"
    language, confidence = _model().classify(sample)
    return str(language) if confidence >= 0.6 else None
