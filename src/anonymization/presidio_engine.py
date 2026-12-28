"""Detection engine.

presidio-analyzer is used as an in-process *library*: the custom Russian
recognizers and a few presidio built-ins are driven directly, without the
AnalyzerEngine's spaCy NLP pipeline (which would require downloading a language
model at runtime — forbidden in this deployment). Presidio's ``RecognizerResult``
remains the common wire format between recognizers.
"""

from __future__ import annotations

from typing import Iterable, Sequence

import tldextract
from presidio_analyzer import EntityRecognizer, RecognizerResult
from presidio_analyzer.predefined_recognizers import (
    EmailRecognizer,
    IpRecognizer,
    UrlRecognizer,
)

# presidio's EmailRecognizer validates a hit with ``tldextract.extract()``, whose
# default extractor downloads the public suffix list from publicsuffix.org /
# raw.githubusercontent.com on first use and caches it on disk. Both are
# forbidden here: the container has no internet access and a read-only root
# filesystem. Pinning an offline extractor with an empty URL list makes it use
# the snapshot bundled in the tldextract wheel and never touch the network.
tldextract.extract = tldextract.TLDExtract(  # type: ignore[assignment]
    suffix_list_urls=(),
    fallback_to_snapshot=True,
    cache_dir=None,
)

from src.anonymization.ner.base import NerProvider
from src.anonymization.recognizers.address import AddressRecognizer
from src.anonymization.recognizers.bank_account import BankAccountRecognizer
from src.anonymization.recognizers.bik import BikRecognizer
from src.anonymization.recognizers.contract_number import (
    ContractNumberRecognizer,
    DocumentNumberRecognizer,
)
from src.anonymization.recognizers.correspondent_account import (
    CorrespondentAccountRecognizer,
)
from src.anonymization.recognizers.dates import DateRecognizer
from src.anonymization.recognizers.foreign_bank_account import ForeignBankAccountRecognizer
from src.anonymization.recognizers.foreign_passport import ForeignPassportRecognizer
from src.anonymization.recognizers.iban import IbanRecognizer
from src.anonymization.recognizers.inn import InnRecognizer
from src.anonymization.recognizers.kpp import KppRecognizer
from src.anonymization.recognizers.ogrn import OgrnRecognizer
from src.anonymization.recognizers.ogrnip import OgrnipRecognizer
from src.anonymization.recognizers.passport import PassportRecognizer
from src.anonymization.recognizers.phone import RuPhoneRecognizer
from src.anonymization.recognizers.snils import SnilsRecognizer
from src.anonymization.recognizers.swift_bic import SwiftBicRecognizer
from src.domain.entities import DetectedEntity, EntityType, Priority
from src.domain.generic_terms import is_generic_legal_term

# NER types where a bare Russian contract-boilerplate word ("Договор",
# "Исполнитель", ...) is a false positive, not a real identity - see
# src/domain/generic_terms.py. LOCATION is included because natasha's
# ORG/LOC boundary is fuzzy enough that these words get mistagged as either.
_FILTERED_NER_TYPES = frozenset(
    {EntityType.PERSON, EntityType.ORGANIZATION, EntityType.LOCATION}
)

# Entity types produced by recognizers whose result is checksum-validated.
VALIDATED_TYPES = frozenset(
    {
        EntityType.INN,
        EntityType.OGRN,
        EntityType.OGRNIP,
        EntityType.SNILS,
        EntityType.BANK_ACCOUNT,
        EntityType.CORRESPONDENT_ACCOUNT,
        EntityType.IBAN,
    }
)

# presidio built-in entity name -> our name
_PRESIDIO_RENAME = {
    "EMAIL_ADDRESS": EntityType.EMAIL,
    "URL": EntityType.URL,
    "IP_ADDRESS": EntityType.IP_ADDRESS,
    "PHONE_NUMBER": EntityType.PHONE,
}

# Structured recognizers are precise enough to be re-run over *every* XML part
# during the verification pass.
STRUCTURED_TYPES = frozenset(
    {
        EntityType.INN,
        EntityType.KPP,
        EntityType.OGRN,
        EntityType.OGRNIP,
        EntityType.SNILS,
        EntityType.BIK,
        EntityType.BANK_ACCOUNT,
        EntityType.CORRESPONDENT_ACCOUNT,
        EntityType.PASSPORT,
        EntityType.EMAIL,
        EntityType.PHONE,
        EntityType.IP_ADDRESS,
        EntityType.IBAN,
        EntityType.SWIFT_BIC,
        EntityType.FOREIGN_PASSPORT,
        EntityType.FOREIGN_BANK_ACCOUNT,
    }
)

# Relationship targets and field instructions are machine-readable strings, so
# NER must not run over them (it would flag switches like ``MERGEFORMAT``), but
# a URL *is* the payload of an external hyperlink and must be covered there.
TARGET_TYPES = STRUCTURED_TYPES | {EntityType.URL}


class _ScoreFloorMixin:
    """presidio scores URLs/IPs at 0.5-0.6, below our PII threshold.

    A URL or an IP address inside a corporate document is identifying data, so
    a floor is applied instead of lowering the global threshold.
    """

    score_floor = 0.85

    def analyze(self, text, entities, nlp_artifacts=None, regex_flags=None):  # type: ignore[override]
        results = super().analyze(text, entities, nlp_artifacts) or []
        for result in results:
            result.score = max(result.score, self.score_floor)
        return results


class _ConfidentUrlRecognizer(_ScoreFloorMixin, UrlRecognizer):
    pass


class _ConfidentIpRecognizer(_ScoreFloorMixin, IpRecognizer):
    pass


def _build_recognizers(anonymize_dates: bool) -> list[EntityRecognizer]:
    recognizers: list[EntityRecognizer] = [
        InnRecognizer(),
        OgrnRecognizer(),
        OgrnipRecognizer(),
        SnilsRecognizer(),
        KppRecognizer(),
        BikRecognizer(),
        BankAccountRecognizer(),
        CorrespondentAccountRecognizer(),
        PassportRecognizer(),
        ForeignPassportRecognizer(),
        IbanRecognizer(),
        SwiftBicRecognizer(),
        ForeignBankAccountRecognizer(),
        ContractNumberRecognizer(),
        DocumentNumberRecognizer(),
        AddressRecognizer(),
        RuPhoneRecognizer(),
        EmailRecognizer(),
        _ConfidentUrlRecognizer(),
        _ConfidentIpRecognizer(),
    ]
    if anonymize_dates:
        recognizers.append(DateRecognizer())
    return recognizers


def _priority_for(entity_type: str) -> Priority:
    if entity_type in VALIDATED_TYPES:
        return Priority.VALIDATED
    return Priority.STRUCTURED


class DetectionEngine:
    """Runs the pattern recognizers and (optionally) the NER provider."""

    def __init__(
        self,
        ner_provider: NerProvider | None = None,
        anonymize_dates: bool = True,
        pii_threshold: float = 0.65,
        ner_threshold: float = 0.70,
    ) -> None:
        self._recognizers = _build_recognizers(anonymize_dates)
        self._ner = ner_provider
        self._pii_threshold = pii_threshold
        self._ner_threshold = ner_threshold

    # -- public API ---------------------------------------------------------
    def detect(self, text: str, use_ner: bool = True) -> list[DetectedEntity]:
        if not text or not text.strip():
            return []
        found = self._run_patterns(text, self._recognizers)
        if use_ner and self._ner is not None:
            for entity in self._ner.analyze(text):
                if entity.score < self._ner_threshold:
                    continue
                entity.with_text(text)
                if entity.entity_type in _FILTERED_NER_TYPES and is_generic_legal_term(
                    entity.text, entity.normalized
                ):
                    continue
                found.append(entity)
        return found

    def detect_structured_only(self, text: str) -> list[DetectedEntity]:
        """Precise, low-false-positive subset, used by the verification pass."""
        return [e for e in self._run_patterns(text, self._recognizers)
                if e.entity_type in STRUCTURED_TYPES]

    def detect_in_target(self, text: str) -> list[DetectedEntity]:
        """Detection for field instructions and external relationship targets."""
        if not text or not text.strip():
            return []
        return [e for e in self._run_patterns(text, self._recognizers)
                if e.entity_type in TARGET_TYPES]

    # -- internals ----------------------------------------------------------
    def _run_patterns(
        self, text: str, recognizers: Iterable[EntityRecognizer]
    ) -> list[DetectedEntity]:
        out: list[DetectedEntity] = []
        for recognizer in recognizers:
            entities: Sequence[str] = recognizer.supported_entities
            try:
                results: list[RecognizerResult] = recognizer.analyze(text, entities, None)
            except Exception:
                # A broken recognizer must never take the whole job down, but it
                # also must not silently reduce coverage: re-raise in that case.
                raise
            for result in results or []:
                entity_type = _PRESIDIO_RENAME.get(result.entity_type, result.entity_type)
                if result.score < self._pii_threshold:
                    continue
                out.append(
                    DetectedEntity(
                        start=result.start,
                        end=result.end,
                        entity_type=entity_type,
                        score=float(result.score),
                        text=text[result.start : result.end],
                        priority=_priority_for(entity_type),
                        recognizer=getattr(recognizer, "name", ""),
                    )
                )
        return out
