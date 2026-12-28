"""OGRNIP (ОГРНИП) recognizer: 15 digits, mod-13 checksum."""

from __future__ import annotations

from presidio_analyzer import Pattern

from src.anonymization.recognizers._base import RuPatternRecognizer, validate_ogrnip
from src.domain.entities import EntityType


class OgrnipRecognizer(RuPatternRecognizer):
    def __init__(self) -> None:
        super().__init__(
            supported_entity=EntityType.OGRNIP,
            patterns=[Pattern(name="ogrnip-15", regex=r"(?<!\d)\d{15}(?!\d)", score=0.6)],
            name="OgrnipRecognizer",
            context=("огрнип", "индивидуальный предприниматель"),
            context_boost=0.0,
        )

    def validate_result(self, pattern_text: str):  # type: ignore[override]
        return validate_ogrnip(pattern_text)
