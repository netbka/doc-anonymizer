"""Russian phone numbers, and international ones written with a plus sign."""

from __future__ import annotations

from presidio_analyzer import Pattern

from src.anonymization.recognizers._base import RuPatternRecognizer
from src.domain.entities import EntityType

PATTERNS = [
    Pattern(
        name="ru-phone",
        regex=r"(?<![\d\-])(?:\+7|8)[\s\-]?\(?\d{3}\)?[\s\-]?\d{3}[\s\-]?\d{2}[\s\-]?\d{2}(?![\d\-])",
        score=0.85,
    ),
    Pattern(
        name="ru-phone-city",
        regex=r"(?<![\d\-])\(\d{3,5}\)\s?\d{2,3}[\s\-]?\d{2}[\s\-]?\d{2}(?![\d\-])",
        score=0.7,
    ),
    Pattern(
        name="international-phone",
        regex=r"(?<![\w+])\+[1-9]\d{0,2}(?:[\s\-.]?\(?\d{1,4}\)?){2,6}(?![\d\-])",
        score=0.8,
    ),
]


class RuPhoneRecognizer(RuPatternRecognizer):
    def __init__(self) -> None:
        super().__init__(
            supported_entity=EntityType.PHONE,
            patterns=PATTERNS,
            name="RuPhoneRecognizer",
        )

    def validate_result(self, pattern_text: str):  # type: ignore[override]
        digits = "".join(ch for ch in pattern_text if ch.isdigit())
        longest = 15 if pattern_text.lstrip().startswith("+") else 11
        return None if 10 <= len(digits) <= longest else False
