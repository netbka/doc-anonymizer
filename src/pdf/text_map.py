"""Logical page text <-> word bounding-box mapping.

The PDF counterpart of :mod:`src.docx.text_map`. A PDF has no paragraphs or
runs; the smallest addressable unit PyMuPDF hands back with geometry is a
*word*. So a page is turned into one logical string (words joined with spaces,
lines with newlines, blocks with blank lines, which is what gives the
recognizers and the NER models natural-language-shaped input), while every word
keeps the character span it occupies in that string alongside its rectangle.

A detected entity is then a character span, and the rectangles to black out are
exactly the boxes of the words that span overlaps.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# ``page.get_text("words")`` tuple layout.
_X0, _Y0, _X1, _Y1, _WORD, _BLOCK, _LINE, _WORD_NO = range(8)

Rect = tuple[float, float, float, float]

# Characters that are invisible on the page but break up a value in the
# extracted text (soft hyphen, zero-width space/joiners, word joiner, BOM).
_INVISIBLE = re.compile(r"[\u00ad\u200b\u200c\u200d\u2060\ufeff]")


_SOFT_HYPHEN_BETWEEN_DIGITS = re.compile(r"(?<=\d)­(?=\d)")
# Space variants seen in PDF text; replaced 1:1 so character offsets stay valid.
_SPACE_VARIANTS = str.maketrans(
    {"\u2010": "-", "\u2011": "-", " ": " ", " ": " ", " ": " ", " ": " ", " ": " ", " ": " "}
)


def strip_invisible(text: str) -> str:
    """Normalise extracted PDF text.

    A soft hyphen between two digits stands for a hyphen (a SNILS typeset as
    ``112``, soft hyphen, ``233`` reads ``112-233``), so it becomes ``-``; any other soft
    hyphen and zero-width characters are removed; non-breaking and thin spaces
    become plain spaces.
    """
    text = _SOFT_HYPHEN_BETWEEN_DIGITS.sub("-", text)
    return _INVISIBLE.sub("", text).translate(_SPACE_VARIANTS)


@dataclass(slots=True)
class WordSpan:
    start: int
    end: int
    rect: Rect


@dataclass(slots=True)
class PageTextMap:
    """One page's logical text plus the geometry behind every character."""

    text: str = ""
    words: list[WordSpan] = field(default_factory=list)

    @property
    def char_count(self) -> int:
        return len(self.text.strip())

    def rects_for(self, start: int, end: int) -> list[Rect]:
        """Every word box touched by the half-open character span [start, end)."""
        if end <= start:
            return []
        return [w.rect for w in self.words if w.start < end and start < w.end]


def _wraps(previous: tuple, entry: tuple, page_right: float) -> bool:
    """Does the line of ``entry`` continue the sentence ``previous`` ends with?

    MuPDF makes a block of every line once the line spacing is wide enough, so a
    new block alone does not mean a new paragraph: a name or an address broken
    by the line end would be read as two unrelated pieces. A continued line is
    full width, close above and does not end like a sentence.
    """
    height = previous[_Y1] - previous[_Y0]
    gap = entry[_Y0] - previous[_Y1]
    return (
        previous[_X1] >= 0.75 * page_right
        and -0.5 * height <= gap <= height
        and entry[_X0] < previous[_X0]
        and not previous[_WORD].endswith((".", ":", ";", "!", "?"))
    )


def build_page_map(page) -> PageTextMap:
    """Reconstruct a page's reading-order text with per-word offsets."""
    raw = page.get_text("words") or []
    # get_text("words") is already in reading order per PyMuPDF, but the sort
    # keys are part of the payload, so ordering is made explicit rather than
    # assumed - a wrong order would silently mis-map every span.
    raw = sorted(raw, key=lambda w: (w[_BLOCK], w[_LINE], w[_WORD_NO]))

    pieces: list[str] = []
    words: list[WordSpan] = []
    offset = 0
    previous: tuple[int, int] | None = None
    previous_entry: tuple | None = None
    page_right = max((w[_X1] for w in raw), default=0.0)

    for entry in raw:
        word = strip_invisible(entry[_WORD])
        if not word:
            continue
        key = (entry[_BLOCK], entry[_LINE])
        if previous is not None:
            if key[0] != previous[0]:
                separator = "\n" if _wraps(previous_entry, entry, page_right) else "\n\n"
            elif key[1] != previous[1]:
                separator = "\n"
            else:
                separator = " "
            pieces.append(separator)
            offset += len(separator)
        start = offset
        pieces.append(word)
        offset += len(word)
        words.append(
            WordSpan(
                start=start,
                end=offset,
                rect=(
                    float(entry[_X0]),
                    float(entry[_Y0]),
                    float(entry[_X1]),
                    float(entry[_Y1]),
                ),
            )
        )
        previous = key
        previous_entry = entry

    return PageTextMap(text="".join(pieces), words=words)
