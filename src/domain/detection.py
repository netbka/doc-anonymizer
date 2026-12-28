"""Detection protocol + shared text normalisation helpers."""

from __future__ import annotations

import re
import unicodedata
from typing import Protocol, runtime_checkable

from src.domain.entities import DetectedEntity

_WS = re.compile(r"\s+")
_QUOTES = str.maketrans({"«": '"', "»": '"', "“": '"', "”": '"', "„": '"', "’": "'", "‘": "'"})


@runtime_checkable
class Detector(Protocol):
    def detect(self, text: str) -> list[DetectedEntity]: ...


def normalize_for_search(text: str) -> str:
    """Fold a *haystack* the same way values are folded, without trimming it.

    ``normalize_value(v)`` is always a substring of ``normalize_for_search(t)``
    when ``v`` occurs in ``t``, which is what lets the verification pass look for
    surviving source values by plain substring search.
    """
    text = unicodedata.normalize("NFKC", text)
    text = text.translate(_QUOTES)
    return _WS.sub(" ", text).casefold()


def normalize_value(value: str) -> str:
    """Normalise a detected value so equal values map to the same placeholder."""
    return normalize_for_search(value).strip(" \t\r\n\"'.,;:()[]")


def digits_only(value: str) -> str:
    return "".join(ch for ch in value if ch.isdigit())


def has_context(text: str, start: int, end: int, words: tuple[str, ...], window: int = 60) -> bool:
    """True when one of ``words`` appears in a window around [start, end)."""
    left = max(0, start - window)
    right = min(len(text), end + window // 2)
    around = (text[left:start] + " " + text[end:right]).casefold()
    return any(_mentions(around, word) for word in words)


def _mentions(around: str, word: str) -> bool:
    # A short Latin label must stand alone: "bic" is also inside "arabic".
    if len(word) <= 5 and word.isascii() and word.isalpha():
        return re.search(rf"(?<![a-z]){word}(?![a-z])", around) is not None
    return word in around
