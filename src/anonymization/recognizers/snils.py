"""SNILS (СНИЛС) recognizer: 11 digits, weighted-sum checksum."""

from __future__ import annotations

from presidio_analyzer import Pattern

from src.anonymization.recognizers._base import RuPatternRecognizer, validate_snils
from src.domain.entities import EntityType


class SnilsRecognizer(RuPatternRecognizer):
    def __init__(self) -> None:
        super().__init__(
            supported_entity=EntityType.SNILS,
            patterns=[
                # The separator before the check digits may be a plain, a
                # non-breaking or a thin space (U+00A0, U+2007, U+2009, U+202F).
                Pattern(
                    name="snils-formatted",
                    regex=r"(?<!\d)\d{3}-\d{3}-\d{3}[ \-    ]\d{2}(?!\d)",
                    score=0.6,
                ),
                Pattern(
                    name="snils-spaced",
                    regex=r"(?<!\d)\d{9}[     ]\d{2}(?!\d)",
                    score=0.6,
                ),
                Pattern(name="snils-plain", regex=r"(?<!\d)\d{11}(?!\d)", score=0.6),
            ],
            name="SnilsRecognizer",
            context=("снилс", "страховое свидетельство", "пенсионн"),
            context_boost=0.0,
        )

    def validate_result(self, pattern_text: str):  # type: ignore[override]
        return validate_snils(pattern_text)
