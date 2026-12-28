"""Registration, tax and licence numbers that no checksum covers.

Company numbers differ by country (a Kazakh BIN has 12 digits, an ADGM number
five), so the label in front of the number is what identifies it.
"""

from __future__ import annotations

import re

from src.anonymization.recognizers._base import RegexGroupRecognizer
from src.domain.entities import EntityType

_SEP = r"(?:\s*(?:is|under|number|no\b\.?|№|#|:|–|-))*\s*"
_VALUE = r"([A-ZА-ЯЁ]{0,4}-?\d[\w./\-]{2,28}\w)"

_LABELLED_REGEX = (
    r"(?<!\w)(?:business\s+identification\s+number|individual\s+identification\s+number|"
    r"registration\s+(?:number|no\b\.?)|registered\s+(?:number|no\b\.?)|"
    r"company\s+(?:number|no\b\.?)|tax(?:payer)?\s+(?:identification\s+|id\s+)?(?:number|no\b\.?)|"
    r"vat\s+(?:number|no\b\.?)|BIN|IIN|TIN|EIN|ISIN|БИН|ИИН|УНП|"
    r"регистрационн\w+\s+номер\w*|рег\.\s*номер\w*)" + _SEP + _VALUE
)
# Russian land register: 50:11:0010203:456
_CADASTRAL_REGEX = r"(?<![\d:])(\d{2}:\d{2}:\d{6,7}:\d{1,6})(?![\d:])"
# A licence needs an explicit number sign: "a licence for 2026" is not a number.
_LICENCE_REGEX = (
    r"(?<!\w)(?:licen[cs]e|certificate|лицензи\w*|свидетельств\w*|сертификат\w*)"
    r"[^\n№;]{0,40}?(?:№|(?<!\w)no\b\.?)\s*" + _VALUE
)
_ROUTING_REGEX = r"(?<!\w)(?:FW|ABA|fedwire|routing\s+(?:number|no\b\.?)|sort\s+code)\s*:?\s*(\d[\d\-]{4,10}\d)(?!\w)"


class _NumberRecognizer(RegexGroupRecognizer):
    def analyze(self, text, entities=None, nlp_artifacts=None, regex_flags=None):  # type: ignore[override]
        return [
            r
            for r in super().analyze(text, entities, nlp_artifacts, regex_flags)
            if sum(ch.isdigit() for ch in text[r.start : r.end]) >= 4
            and not re.fullmatch(r"\d{1,2}[./]\d{1,2}[./]\d{4}", text[r.start : r.end])
        ]


class RegistrationNumberRecognizer(_NumberRecognizer):
    def __init__(self) -> None:
        super().__init__(
            supported_entity=EntityType.REGISTRATION_NUMBER,
            regex=_LABELLED_REGEX,
            score=0.8,
            name="RegistrationNumberRecognizer",
        )


class CadastralNumberRecognizer(_NumberRecognizer):
    def __init__(self) -> None:
        super().__init__(
            supported_entity=EntityType.REGISTRATION_NUMBER,
            regex=_CADASTRAL_REGEX,
            score=0.9,
            name="CadastralNumberRecognizer",
        )


class LicenceNumberRecognizer(_NumberRecognizer):
    def __init__(self) -> None:
        super().__init__(
            supported_entity=EntityType.REGISTRATION_NUMBER,
            regex=_LICENCE_REGEX,
            score=0.8,
            name="LicenceNumberRecognizer",
        )


class RoutingNumberRecognizer(RegexGroupRecognizer):
    def __init__(self) -> None:
        super().__init__(
            supported_entity=EntityType.FOREIGN_BANK_ACCOUNT,
            regex=_ROUTING_REGEX,
            score=0.8,
            name="RoutingNumberRecognizer",
        )
