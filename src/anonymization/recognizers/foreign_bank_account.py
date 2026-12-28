"""Generic (non-RF, non-IBAN) bank account numbers.

A plain account number - no country prefix, no checksum, format varies by
bank - is identified only by a mandatory nearby context word, the same
trade-off as the SWIFT/BIC and foreign-passport recognizers.
"""

from __future__ import annotations

from presidio_analyzer import Pattern

from src.anonymization.recognizers._base import RuPatternRecognizer
from src.domain.entities import EntityType

CONTEXT = (
    "account",
    "a/c",
    "account no",
    "account number",
    "beneficiary account",
    "clearing",
    "счет",
    "счёт",
)


class ForeignBankAccountRecognizer(RuPatternRecognizer):
    def __init__(self) -> None:
        super().__init__(
            supported_entity=EntityType.FOREIGN_BANK_ACCOUNT,
            patterns=[
                Pattern(
                    name="foreign-bank-account",
                    regex=r"(?<![A-Za-z0-9])\d{6,18}(?![A-Za-z0-9])",
                    score=0.3,
                )
            ],
            name="ForeignBankAccountRecognizer",
            context=CONTEXT,
            context_required=True,
            context_boost=0.45,
        )
