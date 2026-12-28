"""BIK (БИК) recognizer: 9 digits starting with the RF country code 04."""

from __future__ import annotations

from presidio_analyzer import Pattern

from src.anonymization.recognizers._base import RuPatternRecognizer, validate_bik
from src.domain.entities import EntityType


class BikRecognizer(RuPatternRecognizer):
    def __init__(self) -> None:
        super().__init__(
            supported_entity=EntityType.BIK,
            patterns=[Pattern(name="bik", regex=r"(?<!\d)04\d{7}(?!\d)", score=0.55)],
            name="BikRecognizer",
            context=("бик", "банк", "кредитн"),
            context_boost=0.25,
            no_context_score=0.6,
        )

    def validate_result(self, pattern_text: str):  # type: ignore[override]
        return None if validate_bik(pattern_text) else False
