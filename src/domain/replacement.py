"""Placeholder allocation.

The mapping value -> placeholder lives only inside one :class:`PlaceholderMap`
instance, which is created per job and dropped as soon as the job finishes. It
is never serialised, persisted or logged.
"""

from __future__ import annotations

import re

from presidio_anonymizer import AnonymizerEngine
from presidio_anonymizer.entities import OperatorConfig
from presidio_anonymizer.entities import RecognizerResult as AnonymizerRecognizerResult

from src.domain.detection import normalize_value
from src.domain.entities import DetectedEntity, EntityType

# Below this, a literal is an abbreviation/initial ("ИП", "И.") - sweeping it
# would replace ordinary words, not close a real detection gap.
_MIN_LITERAL_LENGTH = 3
# A case-sensitive literal is a defined short name ("OC"), which may be shorter.
_MIN_EXACT_LENGTH = 2

_NAME_TYPES = frozenset({EntityType.PERSON, EntityType.ORGANIZATION, EntityType.LOCATION})


def _fold_spaces(literal: str) -> str:
    return " ".join(literal.split())


def _literal_regex(literal: str, exact: bool) -> str:
    # A name may be wrapped across two lines of a PDF page.
    body = r"\s+".join(re.escape(part) for part in literal.split(" "))
    return body if exact else f"(?i:{body})"


class PlaceholderMap:
    """Assigns stable ``[TYPE_N]`` placeholders per unique normalised value."""

    __slots__ = (
        "_by_key", "_by_name", "_counters", "_exact", "_exact_keys", "_literals",
        "_literal_pattern",
    )

    def __init__(self) -> None:
        self._by_key: dict[tuple[str, str], str] = {}
        self._counters: dict[str, int] = {}
        # Exact literal text -> placeholder, for the residual sweep below.
        # Keyed case-insensitively so a re-occurrence with different casing
        # (e.g. at the start of a sentence) is still caught.
        self._literals: dict[str, str] = {}
        # Literals that are also ordinary words or short acronyms: same letter
        # case only, otherwise hiding "ICE" would hide every "ice".
        self._exact: dict[str, str] = {}
        self._exact_keys: set[tuple[str, str]] = set()
        # The models disagree with themselves about the type of one name from
        # paragraph to paragraph; the reader must still see one placeholder.
        self._by_name: dict[str, str] = {}
        self._literal_pattern: re.Pattern[str] | None = None

    def placeholder_for(self, entity: DetectedEntity) -> str:
        raw = entity.normalized or entity.text
        key = (entity.entity_type, normalize_value(raw))
        is_name = entity.entity_type in _NAME_TYPES
        existing = self._by_key.get(key) or (self._by_name.get(key[1]) if is_name else None)
        if existing is None and entity.entity_type == EntityType.PERSON and " " not in raw.strip():
            # A surname alone belongs to the person already introduced in full.
            existing = self.placeholder_for_literal(entity.text)
        if existing is not None:
            placeholder = existing
        else:
            index = self._counters.get(entity.entity_type, 0) + 1
            self._counters[entity.entity_type] = index
            placeholder = f"[{entity.entity_type}_{index}]"
        if key not in self._by_key:
            self._by_key[key] = placeholder
            if entity.exact:
                self._exact_keys.add(key)
        if is_name:
            self._by_name.setdefault(key[1], placeholder)
        self._literal_pattern = None
        for literal in entity.exact_aliases:
            self._exact.setdefault(_fold_spaces(literal), placeholder)
        if entity.exact:
            for literal in (entity.text, *entity.aliases):
                if len(literal) >= _MIN_EXACT_LENGTH:
                    self._exact.setdefault(_fold_spaces(literal), placeholder)
                    self._exact.setdefault(_fold_spaces(literal).upper(), placeholder)
            return placeholder
        for literal in (entity.text, *entity.aliases):
            if len(literal) >= _MIN_LITERAL_LENGTH:
                self._literals.setdefault(_fold_spaces(literal).casefold(), placeholder)
        # The fail-closed verification pass checks whether this value's
        # *normalised* (lemma) form survives anywhere in the document - see
        # build_residual_pattern. If a redacted surface form's lemma differs
        # from the surface text itself (natasha normalises "Исполнителем" to
        # "исполнитель", say), a bare occurrence of that lemma elsewhere would
        # satisfy verification's stricter check while never having been
        # registered here for the sweep to actually redact. Registering the
        # normalised form too keeps what gets swept in step with what
        # verification demands.
        if entity.normalized and len(entity.normalized) >= _MIN_LITERAL_LENGTH:
            self._literals.setdefault(_fold_spaces(entity.normalized).casefold(), placeholder)
        return placeholder

    def literal_pattern(self) -> re.Pattern[str] | None:
        """A single word-boundary-anchored regex over every literal seen so far.

        Used by the residual sweep (:meth:`src.docx.rewriter.PartRewriter.
        sweep_residual_literals`) to close a real gap: NER's per-paragraph
        detection can miss a repeat of a name/organisation it already found
        elsewhere (different sentence context, table cell, heading, ...).
        Rather than only proving that gap exists at verification time, every
        occurrence of a value already assigned a placeholder is swept for and
        replaced with that *same* placeholder - never a new detection, so
        this can only close gaps, not introduce new entity types.
        """
        if not self._literals and not self._exact:
            return None
        if self._literal_pattern is None:
            literals = [(literal, False) for literal in self._literals]
            literals += [(literal, True) for literal in self._exact]
            alternation = "|".join(
                _literal_regex(literal, exact)
                for literal, exact in sorted(literals, key=lambda item: len(item[0]), reverse=True)
            )
            self._literal_pattern = re.compile(rf"(?<!\w)(?:{alternation})(?!\w)")
        return self._literal_pattern

    def placeholder_for_literal(self, text: str) -> str | None:
        text = _fold_spaces(text)
        return self._exact.get(text) or self._literals.get(text.casefold())

    def __len__(self) -> int:
        return len(self._by_key)

    @property
    def unique_values(self) -> int:
        return len(self._by_key)

    def known_values(self) -> set[str]:
        """Normalised forms of every value that was assigned a placeholder.

        The verification pass uses these to assert that nothing the detector
        claimed in the source survived into the output. Values that double as
        ordinary words are in :meth:`exact_values` instead: their lower-case
        form is legitimate text.
        """
        values = {key[1] for key in self._by_key if key[1] and key not in self._exact_keys}
        values.update(normalize_value(literal) for literal in self._literals)
        return values

    def exact_values(self) -> set[str]:
        """Literals that must not survive in exactly this letter case."""
        return set(self._exact)

    def clear(self) -> None:
        self._by_key.clear()
        self._by_name.clear()
        self._exact.clear()
        self._exact_keys.clear()
        self._counters.clear()
        self._literals.clear()
        self._literal_pattern = None


_anonymizer = AnonymizerEngine()


def anonymize_plain_text(
    text: str, entities: list[DetectedEntity], placeholders: PlaceholderMap
) -> str:
    """Anonymise a standalone string (XML attribute values such as comment authors).

    Runs are rewritten by :mod:`src.docx.rewriter` because presidio-anonymizer
    works on plain strings and would destroy the OOXML run structure; for real
    plain-text values it is exactly the right tool, so it is used here.
    """
    if not entities or not text:
        return text
    results = [
        AnonymizerRecognizerResult(
            entity_type=entity.entity_type,
            start=entity.start,
            end=entity.end,
            score=entity.score,
        )
        for entity in entities
    ]
    # Placeholders are allocated up front, from the *resolved* entities, and the
    # operator is a pure lookup. AnonymizerEngine probes every custom operator
    # with a sample string while validating the request; allocating inside the
    # lambda would therefore burn a placeholder number on that probe and pollute
    # the value -> placeholder map with a bogus entry.
    allocated: dict[tuple[str, str], str] = {}
    for entity in entities:
        entity.with_text(text)
        key = (entity.entity_type, normalize_value(entity.normalized or entity.text))
        allocated[key] = placeholders.placeholder_for(entity)

    operators = {
        entity.entity_type: OperatorConfig(
            "custom", {"lambda": _placeholder_lambda(entity.entity_type, allocated)}
        )
        for entity in entities
    }
    return _anonymizer.anonymize(
        text=text, analyzer_results=results, operators=operators
    ).text


def _placeholder_lambda(entity_type: str, allocated: dict[tuple[str, str], str]):
    def replace(value: str) -> str:
        placeholder = allocated.get((entity_type, normalize_value(value)))
        if placeholder is not None:
            return placeholder
        # Unknown value (presidio's validation probe, or an unexpected span):
        # fail closed — never echo the original text back.
        return f"[{entity_type}]"

    return replace
