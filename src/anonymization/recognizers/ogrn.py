"""OGRN (ОГРН) recognizer: 13 digits, mod-11 checksum."""

from __future__ import annotations

from presidio_analyzer import Pattern

from src.anonymization.recognizers._base import RuPatternRecognizer, validate_ogrn
from src.domain.entities import EntityType


class OgrnRecognizer(RuPatternRecognizer):
    def __init__(self) -> None:
        super().__init__(
            supported_entity=EntityType.OGRN,
            patterns=[Pattern(name="ogrn-13", regex=r"(?<!\d)\d{13}(?!\d)", score=0.6)],
            name="OgrnRecognizer",
            context=("огрн", "государственный регистрационный"),
            context_boost=0.0,
        )

    def validate_result(self, pattern_text: str):  # type: ignore[override]
        return validate_ogrn(pattern_text)
