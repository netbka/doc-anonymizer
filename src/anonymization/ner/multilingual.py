"""Routes each piece of text to the Russian and/or English NER model.

Real documents are not guaranteed to be in Russian (an international
contract, for instance, may be entirely in English, or mix languages within
one paragraph - a Cyrillic organisation name inside an English clause).
Running the wrong model, or only one of two applicable models, silently
drops entities instead of raising an error, so this dispatches by script
rather than assuming a single document-wide language.
"""

from __future__ import annotations

from src.anonymization.ner.local_en import EnglishLocalNerProvider
from src.anonymization.ner.local_ru import RussianLocalNerProvider
from src.domain.entities import DetectedEntity

# Below this, a handful of Latin letters is a stray acronym/unit ("kg", "ID"),
# not enough context for a general-purpose English NER model to say anything
# meaningful - and it would just add latency for no recall gain.
_MIN_LATIN_CHARS = 20


def script_counts(text: str) -> tuple[int, int]:
    cyrillic = 0
    latin = 0
    for ch in text:
        lower = ch.lower()
        if lower == "ё" or "а" <= lower <= "я":  # а-я, ё
            cyrillic += 1
        elif "a" <= lower <= "z":
            latin += 1
    return cyrillic, latin


def routing_decision(text: str) -> tuple[bool, bool]:
    """Pure routing logic: (use_russian, use_english) for a piece of text."""
    cyrillic, latin = script_counts(text)
    use_ru = cyrillic > 0 or latin == 0
    use_en = latin >= max(_MIN_LATIN_CHARS, cyrillic)
    return use_ru, use_en


class MultilingualNerProvider:
    """Detects PERSON / ORGANIZATION / LOCATION in Russian and/or English text."""

    name = "local_multilingual"

    def __init__(self, model_path: str | None = None) -> None:
        self._ru = RussianLocalNerProvider(model_path=model_path)
        self._en = EnglishLocalNerProvider()

    def warmup(self) -> None:
        self._ru.warmup()
        self._en.warmup()

    def analyze(self, text: str) -> list[DetectedEntity]:
        if not text or not text.strip():
            return []
        # Pure-English text (no Cyrillic) skips the Russian model entirely -
        # natasha's tagger is unreliable off its training language and would
        # only add latency and noisy false positives.
        use_ru, use_en = routing_decision(text)
        entities: list[DetectedEntity] = []
        if use_ru:
            entities.extend(self._ru.analyze(text))
        if use_en:
            entities.extend(self._en.analyze(text))
        return entities
