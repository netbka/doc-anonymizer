"""RF internal passport: 4-digit series + 6-digit number, context required."""

from __future__ import annotations

from presidio_analyzer import Pattern

from src.anonymization.recognizers._base import RuPatternRecognizer
from src.domain.entities import EntityType

CONTEXT = (
    "паспорт",
    "серия",
    "серии",
    "выдан",
    "удостоверяющ",
    "документ, удостоверяющий личность",
)


class PassportRecognizer(RuPatternRecognizer):
    def __init__(self) -> None:
        super().__init__(
            supported_entity=EntityType.PASSPORT,
            patterns=[
                Pattern(
                    name="passport-spaced",
                    regex=r"(?<!\d)\d{2}\s?\d{2}\s+\d{6}(?!\d)",
                    score=0.55,
                ),
                Pattern(
                    name="passport-plain",
                    regex=r"(?<!\d)\d{4}\s?№?\s?\d{6}(?!\d)",
                    score=0.5,
                ),
                Pattern(
                    name="passport-labelled",  # "серия 4511 номер 654321"
                    regex=r"(?<!\d)\d{2}\s?\d{2}\s*,?\s*(?:номер|№|N)\s*\d{6}(?!\d)",
                    score=0.6,
                ),
            ],
            name="PassportRecognizer",
            context=CONTEXT,
            context_required=True,
            context_boost=0.35,
        )

    def validate_result(self, pattern_text: str):  # type: ignore[override]
        digits = "".join(ch for ch in pattern_text if ch.isdigit())
        if len(digits) != 10:
            return False
        # Series encodes an OKATO region code; 00xx is never issued.
        if digits[:2] == "00":
            return False
        return None
