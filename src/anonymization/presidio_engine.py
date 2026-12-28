"""Detection engine.

presidio-analyzer is used as an in-process *library*: the custom Russian
recognizers and a few presidio built-ins are driven directly, without the
AnalyzerEngine's spaCy NLP pipeline (which would require downloading a language
model at runtime — forbidden in this deployment). Presidio's ``RecognizerResult``
remains the common wire format between recognizers.
"""

from __future__ import annotations

import re
from dataclasses import replace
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

from src.anonymization.context import DocumentContext, build_context
from src.anonymization.names import find_companies, find_persons, find_unfamiliar_pairs
from src.anonymization.ner.base import NerProvider
from src.anonymization.plausibility import refine
from src.anonymization.recognizers.address import (
    AddressRecognizer,
    AnnouncedAddressRecognizer,
)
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
from src.anonymization.recognizers.registration_number import (
    CadastralNumberRecognizer,
    LicenceNumberRecognizer,
    RegistrationNumberRecognizer,
    RoutingNumberRecognizer,
)
from src.anonymization.recognizers.snils import SnilsRecognizer
from src.anonymization.recognizers.swift_bic import SwiftBicRecognizer
from src.domain.entities import DetectedEntity, EntityType, Priority
from src.domain.lexicon import is_acronym, is_cyrillic, is_ordinary, is_role_word, person_forms

# NER hits that need a second opinion: on contract language the models tag
# ordinary words ("Claim", "loan", "Исполнитель") as names - see
# src/anonymization/plausibility.py.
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
        EntityType.REGISTRATION_NUMBER,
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
    def analyze(self, text, entities, nlp_artifacts=None, regex_flags=None):  # type: ignore[override]
        results = super().analyze(text, entities, nlp_artifacts) or []
        return [r for r in results if _is_url(text[r.start : r.end])]


def _is_url(value: str) -> bool:
    """presidio also accepts bare "host.tld", where any two words with a missing
    space qualify: "2.SALE", "1.DEfinitions", "the Buyer.In addition"."""
    if "://" in value or value.lower().startswith("www."):
        return True
    host = value.split("/", 1)[0]
    labels = host.split(".")
    if not any(ch.isalpha() for ch in "".join(labels[:-1])):
        return False
    suffix = labels[-1]
    return suffix.islower() or (host.isupper() and "/" not in value and len(suffix) > 1)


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
        AnnouncedAddressRecognizer(),
        RegistrationNumberRecognizer(),
        CadastralNumberRecognizer(),
        LicenceNumberRecognizer(),
        RoutingNumberRecognizer(),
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


def _anchored_names(text: str, context: DocumentContext) -> list[DetectedEntity]:
    """Companies, people and defined short names recognised without a model."""
    found: list[DetectedEntity] = []
    for hit in (*find_companies(text), *find_persons(text)):
        surface = text[hit.start : hit.end]
        aliases: tuple[str, ...] = ()
        if hit.entity_type == EntityType.ORGANIZATION:
            aliases = (hit.core,)
        found.append(
            DetectedEntity(
                start=hit.start,
                end=hit.end,
                entity_type=hit.entity_type,
                score=0.95,
                text=surface,
                priority=Priority.ANCHORED,
                normalized=hit.core,
                recognizer="anchor",
                # «Ромашка» is hidden in every quote or legal form, but the word
                # "ромашка" elsewhere in the text stays a word.
                exact=_reads_as_words(hit.core, context),
                aliases=aliases,
            )
        )
    pattern = context.alias_pattern()
    if pattern is not None:
        for match in pattern.finditer(text):
            found.append(
                DetectedEntity(
                    start=match.start(),
                    end=match.end(),
                    entity_type=EntityType.ORGANIZATION,
                    score=0.9,
                    text=match.group(0),
                    priority=Priority.ANCHORED,
                    normalized=context.company_behind(match.group(0)),
                    recognizer="definition",
                    exact=True,
                )
            )
    return found


def _reads_as_words(name: str, context: DocumentContext) -> bool:
    words = re.findall(r"[^\W\d_][\w'’\-]*", name)
    if len(words) == 1 and is_acronym(words[0]):
        return True
    return all(is_ordinary(w, context.lowercase_seen, heading=True) for w in words)


def _join_names(entities: Iterable[DetectedEntity], text: str) -> list[DetectedEntity]:
    """The Russian model sometimes returns "Белова" and "Анна" as two people."""
    joined: list[DetectedEntity] = []
    for entity in sorted(entities, key=lambda e: e.start):
        last = joined[-1] if joined else None
        if (
            last is not None
            and last.entity_type == entity.entity_type == EntityType.PERSON
            and entity.start > last.end
            and not text[last.end : entity.start].strip(" \u00a0")
            and " " not in text[last.start : last.end] + text[entity.start : entity.end]
        ):
            joined[-1] = replace(
                last, end=entity.end, text=text[last.start : entity.end], normalized=None
            )
            continue
        joined.append(entity)
    return joined


def _identify_person(entity: DetectedEntity, context: DocumentContext) -> None:
    """Surname spellings to look for elsewhere, and one key for every case form."""
    words = re.findall(r"[^\W\d_][\w'’\-]{2,}", entity.text)
    if len(re.findall(r"\w+", entity.text)) < 2:
        return
    plain: list[str] = []
    exact: list[str] = []
    if any(is_cyrillic(w) for w in words):
        normalized, surnames = person_forms(tuple(words))
        if entity.recognizer == "anchor" and len(words) >= 2:
            entity.normalized = normalized
        for word, forms in surnames.items():
            if context.is_generic(word):
                continue
            for form in (word, *forms):
                if len(form) < 4:
                    continue
                # "Мороз" the person is hidden, "мороз" the weather is not.
                wordlike = is_ordinary(form, context.lowercase_seen, heading=True)
                (exact if wordlike else plain).append(form.capitalize() if wordlike else form)
    else:
        for word in words:
            if len(word) < 4:
                continue
            if not is_ordinary(word, context.lowercase_seen, heading=True):
                plain.append(word)
            elif (
                word == words[-1]
                and word.casefold() not in context.lowercase_seen
                and not context.is_generic(word)
                and not is_role_word(word)
            ):
                exact.append(word)  # "Oliver Hart", then "Hart acknowledges"
    entity.aliases = tuple(dict.fromkeys(plain))
    entity.exact_aliases = tuple(dict.fromkeys(exact))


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
    def detect(
        self, text: str, use_ner: bool = True, context: DocumentContext | None = None
    ) -> list[DetectedEntity]:
        """Everything confidential in one piece of text.

        ``context`` is what the whole document says about its own vocabulary;
        without it the piece is judged on its own.
        """
        if not text or not text.strip():
            return []
        if context is None:
            context = build_context([text])
        found = self._run_patterns(text, self._recognizers)
        found.extend(_anchored_names(text, context))
        if use_ner and self._ner is not None:
            for entity in _join_names(self._ner.analyze(text), text):
                if entity.score < self._ner_threshold:
                    continue
                entity.with_text(text)
                if entity.entity_type in _FILTERED_NER_TYPES:
                    found.extend(refine(entity, text, context))
                else:
                    found.append(entity)
            for hit in find_unfamiliar_pairs(text, context.lowercase_seen):
                found.append(
                    DetectedEntity(
                        start=hit.start,
                        end=hit.end,
                        entity_type=hit.entity_type,
                        score=0.7,
                        text=text[hit.start : hit.end],
                        priority=Priority.GENERIC,
                        recognizer="unfamiliar",
                    )
                )
        for entity in found:
            if entity.entity_type == EntityType.PERSON and not entity.exact:
                _identify_person(entity, context)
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
    @staticmethod
    def build_context(texts: Iterable[str]) -> DocumentContext:
        return build_context(texts)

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
