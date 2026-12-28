"""Contract / generic document numbers anchored on a document noun."""

from __future__ import annotations

from src.anonymization.recognizers._base import RegexGroupRecognizer
from src.domain.entities import EntityType

# "N" is a number sign only as a capital of its own; the rest is case-insensitive.
_NUM = r"(?:№|(?<!\w)(?-i:No\b\.?|NO\b\.?|N)(?=[\s\d]))\s*"
# At least one digit: "договор № б/н" has no number to hide.
_VALUE = r"((?=[^\s\d]{0,29}\d)[0-9A-Za-zА-Яа-яЁё][0-9A-Za-zА-Яа-яЁё\-/._]{0,29})(?<![._\-/])"

# The number must belong to the document noun, not to an annex or a law named next.
_BETWEEN = (
    r"(?:(?!приложени|пункт|раздел|стать|закон|annex|schedule|clause|section|exhibit)"
    r"[^\n№]){0,40}?"
)

CONTRACT_REGEX = (
    r"(?<!\w)(?:договор\w*|контракт\w*|соглашен\w*|agreement|contract)"
    + _BETWEEN + _NUM + _VALUE
)

DOCUMENT_REGEX = (
    r"(?<!\w)(?:приказ\w*|акт\w*|счет\w*|счёт\w*|накладн\w*|доверенност\w*|протокол\w*|"
    r"заявлен\w*|уведомлен\w*|исх\.|вх\.|письм\w*|спецификац\w*|заявк\w*|"
    r"invoice|purchase\s+order|power\s+of\s+attorney)"
    + _BETWEEN + _NUM + _VALUE
)


class ContractNumberRecognizer(RegexGroupRecognizer):
    def __init__(self) -> None:
        super().__init__(
            supported_entity=EntityType.CONTRACT_NUMBER,
            regex=CONTRACT_REGEX,
            score=0.8,
            name="ContractNumberRecognizer",
        )


class DocumentNumberRecognizer(RegexGroupRecognizer):
    def __init__(self) -> None:
        super().__init__(
            supported_entity=EntityType.DOCUMENT_NUMBER,
            regex=DOCUMENT_REGEX,
            score=0.75,
            name="DocumentNumberRecognizer",
        )
