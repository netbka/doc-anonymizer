"""IBAN: international bank account number, ISO 7064 MOD 97-10 checksum."""

from __future__ import annotations

from presidio_analyzer import Pattern

from src.anonymization.recognizers._base import RuPatternRecognizer, validate_iban
from src.domain.entities import EntityType


class IbanRecognizer(RuPatternRecognizer):
    def __init__(self) -> None:
        super().__init__(
            supported_entity=EntityType.IBAN,
            patterns=[
                Pattern(
                    # IBANs are commonly printed in space-separated groups of
                    # four (e.g. "GB82 WEST 1234 5698 7654 32"); the checksum
                    # itself strips whitespace before validating.
                    name="iban",
                    regex=r"\b[A-Za-z]{2}\d{2}(?:[ ]?[A-Za-z0-9]{1,4}){2,8}\b",
                    score=0.5,
                )
            ],
            name="IbanRecognizer",
            context=("iban", "bank", "account", "beneficiary", "счет", "банк"),
            context_boost=0.3,
            no_context_score=0.5,
        )

    def validate_result(self, pattern_text: str):  # type: ignore[override]
        # The checksum alone (1/97 false-positive rate) is strong enough that
        # a matching context is a confidence boost rather than a hard gate.
        return None if validate_iban(pattern_text) else False
