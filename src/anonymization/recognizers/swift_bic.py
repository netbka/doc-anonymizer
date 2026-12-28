"""SWIFT/BIC bank identifier codes (ISO 9362).

There is no checksum in the standard - format is 8 or 11 characters (4-letter
bank code, 2-letter country code, 2 alnum location code, optional 3 alnum
branch code). Without a checksum, format alone matches far too much ordinary
text (product codes, abbreviations), so a nearby context word is *required*,
mirroring how the RF passport recognizer handles its own checksum-free format.
"""

from __future__ import annotations

from presidio_analyzer import Pattern

from src.anonymization.recognizers._base import RuPatternRecognizer
from src.domain.entities import EntityType

CONTEXT = ("swift", "bic", "correspondent bank", "beneficiary bank", "банк", "swift-код")


class SwiftBicRecognizer(RuPatternRecognizer):
    def __init__(self) -> None:
        super().__init__(
            supported_entity=EntityType.SWIFT_BIC,
            patterns=[
                Pattern(
                    name="swift-bic-11",
                    regex=r"\b[A-Za-z]{4}[A-Za-z]{2}[A-Za-z0-9]{2}[A-Za-z0-9]{3}\b",
                    score=0.4,
                ),
                Pattern(
                    name="swift-bic-8",
                    regex=r"\b[A-Za-z]{4}[A-Za-z]{2}[A-Za-z0-9]{2}\b",
                    score=0.35,
                ),
            ],
            name="SwiftBicRecognizer",
            context=CONTEXT,
            context_required=True,
            context_boost=0.4,
        )
