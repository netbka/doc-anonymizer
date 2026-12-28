"""Non-RF passport/national ID numbers: format varies by country, so this
relies on a mandatory nearby context word rather than a fixed shape or
checksum - the same trade-off the SWIFT/BIC recognizer makes.
"""

from __future__ import annotations

from presidio_analyzer import Pattern

from src.anonymization.recognizers._base import RuPatternRecognizer
from src.domain.entities import EntityType

CONTEXT = (
    "passport",
    "passport no",
    "passport №",
    "national id",
    "id number",
    "identity card",
    "паспорт",
)


class ForeignPassportRecognizer(RuPatternRecognizer):
    def __init__(self) -> None:
        super().__init__(
            supported_entity=EntityType.FOREIGN_PASSPORT,
            patterns=[
                Pattern(
                    name="foreign-passport",
                    regex=r"(?<![A-Za-z0-9])[A-Za-z]{0,3}\d{6,10}(?![A-Za-z0-9])",
                    score=0.3,
                )
            ],
            name="ForeignPassportRecognizer",
            context=CONTEXT,
            context_required=True,
            context_boost=0.45,
        )
