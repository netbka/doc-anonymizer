"""Residual-value checking, shared by the DOCX and PDF verification passes.

Both pipelines make the same fail-closed promise: *nothing the detector claimed
in the source may still be readable in the output*. The mechanics of that check
(fold the haystack, ignore our own placeholders, match on word boundaries) are
format-independent, so they live here rather than in either pipeline.
"""

from __future__ import annotations

import re

from src.domain.detection import normalize_for_search
from src.domain.entities import DetectedEntity

PLACEHOLDER_RE = re.compile(r"\[[A-Z_]+_\d+\]")

# Values shorter than this are abbreviations and initials ("ИП", "И."); matching
# them as literals produces only noise. Every fixed-format identifier the
# structured recognizers validate is far longer, and those are re-detected
# deterministically anyway.
MIN_RESIDUAL_LENGTH = 3


def outside_placeholders(
    text: str, entities: list[DetectedEntity]
) -> list[DetectedEntity]:
    """Drop detections that only match the placeholders we just inserted."""
    if not entities:
        return []
    spans = [m.span() for m in PLACEHOLDER_RE.finditer(text)]
    if not spans:
        return entities
    return [
        e
        for e in entities
        if not any(start <= e.start and e.end <= end for start, end in spans)
    ]


def build_residual_pattern(source_values: set[str]) -> re.Pattern[str] | None:
    """One word-boundary-anchored alternation over every replaced value."""
    candidates = sorted(
        (v for v in source_values if len(v) >= MIN_RESIDUAL_LENGTH),
        key=len,
        reverse=True,
    )
    if not candidates:
        return None
    alternation = "|".join(re.escape(value) for value in candidates)
    # Boundaries matter: without them "ип" (an ORGANIZATION natasha finds in
    # "ИП Петров") matches inside "ОГРНИП", and any short latin value matches
    # inside the word "ORGANIZATION" of a placeholder.
    return re.compile(rf"(?<!\w)(?:{alternation})(?!\w)")


def build_exact_pattern(values: set[str]) -> re.Pattern[str] | None:
    """The case-sensitive counterpart for names that double as ordinary words."""
    if not values:
        return None
    alternation = "|".join(
        r"\s+".join(re.escape(part) for part in value.split(" "))
        for value in sorted(values, key=len, reverse=True)
    )
    return re.compile(rf"(?<!\w)(?:{alternation})(?!\w)")


def survives_exactly(text: str, pattern: re.Pattern[str] | None) -> bool:
    if not text or pattern is None:
        return False
    return pattern.search(PLACEHOLDER_RE.sub(" ", text)) is not None


def survives(text: str, pattern: re.Pattern[str] | None) -> bool:
    """True when a value that was replaced in the source is still readable."""
    if not text or pattern is None:
        return False
    # Placeholders are our own output; they must not be searched for matches.
    return pattern.search(normalize_for_search(PLACEHOLDER_RE.sub(" ", text))) is not None
