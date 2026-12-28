"""KPP (КПП) recognizer: 9 characters, NNNNPPXXX, requires context (no checksum exists)."""

from __future__ import annotations

from presidio_analyzer import Pattern

from src.anonymization.recognizers._base import RuPatternRecognizer
from src.domain.entities import EntityType

_REASON_CODES = set("0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ")


class KppRecognizer(RuPatternRecognizer):
    def __init__(self) -> None:
        super().__init__(
            supported_entity=EntityType.KPP,
            patterns=[
                Pattern(name="kpp", regex=r"(?<![\dA-Z])\d{4}[0-9A-Z]{2}\d{3}(?![\dA-Z])", score=0.5)
            ],
            name="KppRecognizer",
            context=("кпп", "код причины постановки"),
            context_required=True,
            context_boost=0.35,
        )

    def validate_result(self, pattern_text: str):  # type: ignore[override]
        body = pattern_text.strip()
        if len(body) != 9:
            return False
        # The tax-authority code (first 4 digits) is never 0000.
        if body[:4] == "0000":
            return False
        if not set(body[4:6]) <= _REASON_CODES:
            return False
        return None  # keep the pattern score, context decides
