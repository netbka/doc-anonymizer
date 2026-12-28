"""Core domain types shared by detection, resolution and rewriting."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum


class EntityType:
    PERSON = "PERSON"
    ORGANIZATION = "ORGANIZATION"
    LOCATION = "LOCATION"
    ADDRESS = "ADDRESS"
    EMAIL = "EMAIL"
    PHONE = "PHONE"
    INN = "INN"
    KPP = "KPP"
    OGRN = "OGRN"
    OGRNIP = "OGRNIP"
    SNILS = "SNILS"
    PASSPORT = "PASSPORT"
    BANK_ACCOUNT = "BANK_ACCOUNT"
    CORRESPONDENT_ACCOUNT = "CORRESPONDENT_ACCOUNT"
    BIK = "BIK"
    CONTRACT_NUMBER = "CONTRACT_NUMBER"
    DOCUMENT_NUMBER = "DOCUMENT_NUMBER"
    DATE = "DATE"
    IP_ADDRESS = "IP_ADDRESS"
    URL = "URL"
    IBAN = "IBAN"
    SWIFT_BIC = "SWIFT_BIC"
    FOREIGN_PASSPORT = "FOREIGN_PASSPORT"
    FOREIGN_BANK_ACCOUNT = "FOREIGN_BANK_ACCOUNT"


ALL_ENTITY_TYPES: tuple[str, ...] = tuple(
    value
    for key, value in vars(EntityType).items()
    if not key.startswith("_") and isinstance(value, str)
)


class Priority(IntEnum):
    """Resolution priority: higher wins when spans overlap."""

    GENERIC = 1
    NER = 2
    STRUCTURED = 3
    VALIDATED = 4


@dataclass(slots=True)
class DetectedEntity:
    """A single detection inside one logical text string."""

    start: int
    end: int
    entity_type: str
    score: float
    text: str = ""
    priority: Priority = Priority.GENERIC
    normalized: str | None = None
    recognizer: str = ""

    @property
    def length(self) -> int:
        return self.end - self.start

    def with_text(self, source: str) -> "DetectedEntity":
        if not self.text:
            self.text = source[self.start : self.end]
        return self


@dataclass(slots=True)
class Replacement:
    start: int
    end: int
    value: str
    entity_type: str = ""


@dataclass(slots=True)
class DocumentStats:
    entity_count: int = 0
    entity_types: set[str] = field(default_factory=set)
    parts_processed: int = 0
