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
from src.domain.entities import DetectedEntity

# Below this, a literal is an abbreviation/initial ("ИП", "И.") - sweeping it
# would replace ordinary words, not close a real detection gap.
_MIN_LITERAL_LENGTH = 3


class PlaceholderMap:
    """Assigns stable ``[TYPE_N]`` placeholders per unique normalised value."""

    __slots__ = ("_by_key", "_counters", "_literals", "_literal_pattern")

    def __init__(self) -> None:
        self._by_key: dict[tuple[str, str], str] = {}
        self._counters: dict[str, int] = {}
        # Exact literal text -> placeholder, for the residual sweep below.
        # Keyed case-insensitively so a re-occurrence with different casing
        # (e.g. at the start of a sentence) is still caught.
        self._literals: dict[str, str] = {}
        self._literal_pattern: re.Pattern[str] | None = None

    def placeholder_for(self, entity: DetectedEntity) -> str:
        raw = entity.normalized or entity.text
        key = (entity.entity_type, normalize_value(raw))
        existing = self._by_key.get(key)
        if existing is not None:
            placeholder = existing
        else:
            index = self._counters.get(entity.entity_type, 0) + 1
            self._counters[entity.entity_type] = index
            placeholder = f"[{entity.entity_type}_{index}]"
            self._by_key[key] = placeholder
        if entity.text and len(entity.text) >= _MIN_LITERAL_LENGTH:
            self._literals.setdefault(entity.text.casefold(), placeholder)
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
            self._literals.setdefault(entity.normalized.casefold(), placeholder)
            self._literal_pattern = None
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
        if not self._literals:
            return None
        if self._literal_pattern is None:
            alternation = "|".join(
                re.escape(literal)
                for literal in sorted(self._literals, key=len, reverse=True)
            )
            self._literal_pattern = re.compile(
                rf"(?<!\w)(?:{alternation})(?!\w)", re.IGNORECASE
            )
        return self._literal_pattern

    def placeholder_for_literal(self, text: str) -> str | None:
        return self._literals.get(text.casefold())

    def __len__(self) -> int:
        return len(self._by_key)

    @property
    def unique_values(self) -> int:
        return len(self._by_key)

    def known_values(self) -> set[str]:
        """Normalised forms of every value that was assigned a placeholder.

        The verification pass uses these to assert that nothing the detector
        claimed in the source survived into the output.
        """
        return {value for _entity_type, value in self._by_key if value}

    def clear(self) -> None:
        self._by_key.clear()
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
