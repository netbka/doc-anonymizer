"""Date recognizer.

Only date-*shaped* strings are matched; a bare four-digit number is never
treated as a date.
"""

from __future__ import annotations

from presidio_analyzer import Pattern

from src.anonymization.recognizers._base import RuPatternRecognizer
from src.domain.entities import EntityType

_MONTHS_EN = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
    r"sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b\.?"
)
_MONTHS = (
    "январ|феврал|март|апрел|ма[йя]|июн|июл|август|сентябр|октябр|ноябр|декабр"
)

PATTERNS = [
    # 14 сентября 2026 года / «14» сентября 2026 г.
    Pattern(
        name="date-ru-long",
        regex=rf"[«\"]?\d{{1,2}}[»\"]?\s+(?:{_MONTHS})\w*\s+\d{{4}}\s*(?:года|год|г\.|г\b)?",
        score=0.85,
    ),
    # 14.09.2026 / 14/09/2026 / 14-09-2026
    Pattern(
        name="date-numeric",
        # A full stop may follow ("issued on 14.09.2026."), another number may not.
        regex=r"(?<![\d.])\d{1,2}[./-]\d{1,2}[./-]\d{4}(?!\.?\d)",
        score=0.85,
    ),
    # 14 September 2026 / 1st day of June, 2026
    Pattern(
        name="date-en-day-first",
        regex=rf"(?<!\d)\d{{1,2}}(?:st|nd|rd|th)?\s+(?:day\s+of\s+)?{_MONTHS_EN},?\s+\d{{4}}(?!\d)",
        score=0.85,
    ),
    # September 14, 2026
    Pattern(
        name="date-en-month-first",
        regex=rf"(?<!\w){_MONTHS_EN}\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+\d{{4}}(?!\d)",
        score=0.85,
    ),
    # 2026-09-14 (ISO)
    Pattern(name="date-iso", regex=r"(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)", score=0.85),
    # сентября 2026 года (month + year with an explicit year marker)
    Pattern(
        name="date-month-year",
        regex=rf"(?:{_MONTHS})\w*\s+\d{{4}}\s*(?:года|год|г\.)",
        score=0.7,
    ),
]


class DateRecognizer(RuPatternRecognizer):
    def __init__(self) -> None:
        super().__init__(
            supported_entity=EntityType.DATE,
            patterns=PATTERNS,
            name="DateRecognizer",
        )

    def validate_result(self, pattern_text: str):  # type: ignore[override]
        digits = [int(p) for p in "".join(
            ch if ch.isdigit() else " " for ch in pattern_text
        ).split()]
        if not digits:
            return False
        # Reject impossible day/month combinations in numeric forms.
        if len(digits) == 3 and all(len(str(d)) <= 4 for d in digits):
            a, b, c = digits
            if c > 1000:  # d.m.Y
                if not (1 <= a <= 31 and 1 <= b <= 12):
                    return False
            elif a > 1000:  # Y-m-d
                if not (1 <= b <= 12 and 1 <= c <= 31):
                    return False
        return None
