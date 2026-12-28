"""Contract / generic document numbers anchored on a Russian document noun."""

from __future__ import annotations

from src.anonymization.recognizers._base import RegexGroupRecognizer
from src.domain.entities import EntityType

_NUM = r"(?:№|No\.?|N)\s*"
_VALUE = r"([0-9A-Za-zА-Яа-яЁё][0-9A-Za-zА-Яа-яЁё\-/._]{0,29})"

CONTRACT_REGEX = (
    r"(?:договор\w*|контракт\w*|соглашен\w*)" r"[^\n№N]{0,40}?" + _NUM + _VALUE
)

DOCUMENT_REGEX = (
    r"(?:приказ\w*|акт\w*|счет\w*|счёт\w*|накладн\w*|доверенност\w*|протокол\w*|"
    r"заявлен\w*|уведомлен\w*|исх\.|вх\.|письм\w*|спецификац\w*|заявк\w*)"
    r"[^\n№N]{0,40}?" + _NUM + _VALUE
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
