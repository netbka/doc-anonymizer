"""INN (ИНН) recognizer: 10-digit legal entity / 12-digit individual, checksum-validated."""

from __future__ import annotations

from presidio_analyzer import Pattern

from src.anonymization.recognizers._base import RuPatternRecognizer, validate_inn
from src.domain.entities import EntityType

CONTEXT = ("инн", "налогоплательщик", "идентификационный номер")


class InnRecognizer(RuPatternRecognizer):
    def __init__(self) -> None:
        super().__init__(
            supported_entity=EntityType.INN,
            patterns=[
                Pattern(name="inn-12", regex=r"(?<!\d)\d{12}(?!\d)", score=0.6),
                Pattern(name="inn-10", regex=r"(?<!\d)\d{10}(?!\d)", score=0.6),
            ],
            name="InnRecognizer",
            context=CONTEXT,
            context_boost=0.0,
        )

    def validate_result(self, pattern_text: str):  # type: ignore[override]
        return validate_inn(pattern_text)
