"""Shared building blocks for the Russian structured-data recognizers."""

from __future__ import annotations

import re
from typing import Iterable, Sequence

from presidio_analyzer import EntityRecognizer, Pattern, PatternRecognizer, RecognizerResult

from src.domain.detection import has_context


class RuPatternRecognizer(PatternRecognizer):
    """A presidio pattern recognizer with explicit, deterministic context rules.

    We deliberately do *not* rely on presidio's lemma-based context enhancer
    (it needs a loaded spaCy pipeline); instead the context window is inspected
    directly, which keeps the whole engine model-free and offline.
    """

    context_words: tuple[str, ...] = ()
    context_required: bool = False
    context_boost: float = 0.15
    no_context_score: float | None = None

    def __init__(
        self,
        supported_entity: str,
        patterns: Sequence[Pattern],
        name: str | None = None,
        context: Iterable[str] | None = None,
        context_required: bool = False,
        context_boost: float = 0.15,
        no_context_score: float | None = None,
    ) -> None:
        super().__init__(
            supported_entity=supported_entity,
            patterns=list(patterns),
            name=name or f"{supported_entity}Recognizer",
            supported_language="ru",
        )
        self.context_words = tuple(w.casefold() for w in (context or ()))
        self.context_required = context_required
        self.context_boost = context_boost
        self.no_context_score = no_context_score

    # -- presidio hook ------------------------------------------------------
    def analyze(  # type: ignore[override]
        self,
        text: str,
        entities: Sequence[str] | None = None,
        nlp_artifacts=None,
        regex_flags: int | None = None,
    ) -> list[RecognizerResult]:
        results = super().analyze(text, list(entities or [self.supported_entities[0]]), nlp_artifacts)
        out: list[RecognizerResult] = []
        for result in results:
            if result.score <= 0:
                continue
            if self.context_words:
                found = has_context(text, result.start, result.end, self.context_words)
                if found:
                    result.score = min(1.0, result.score + self.context_boost)
                elif self.context_required:
                    continue
                elif self.no_context_score is not None:
                    result.score = min(result.score, self.no_context_score)
            out.append(result)
        return out


class RegexGroupRecognizer(EntityRecognizer):
    """Recognizer that matches a wide regex but reports only one capture group.

    Needed for things like ``Договор № 12/АБ-2024`` where the anchor word must
    participate in the match but must not be replaced.
    """

    def __init__(
        self,
        supported_entity: str,
        regex: str,
        score: float,
        group: int = 1,
        name: str | None = None,
        flags: int = re.IGNORECASE | re.UNICODE,
    ) -> None:
        super().__init__(
            supported_entities=[supported_entity],
            name=name or f"{supported_entity}GroupRecognizer",
            supported_language="ru",
        )
        self._regex = re.compile(regex, flags)
        self._score = score
        self._group = group

    def load(self) -> None:  # pragma: no cover - nothing to load
        return None

    def analyze(  # type: ignore[override]
        self,
        text: str,
        entities: Sequence[str] | None = None,
        nlp_artifacts=None,
        regex_flags: int | None = None,
    ) -> list[RecognizerResult]:
        results: list[RecognizerResult] = []
        for match in self._regex.finditer(text):
            start, end = match.span(self._group)
            if start < 0 or end <= start:
                continue
            results.append(
                RecognizerResult(
                    entity_type=self.supported_entities[0],
                    start=start,
                    end=end,
                    score=self._score,
                )
            )
        return results


# --------------------------------------------------------------------------
# Checksum helpers (official published algorithms)
# --------------------------------------------------------------------------

def _digits(value: str) -> list[int]:
    return [int(ch) for ch in value if ch.isdigit()]


_INN10_WEIGHTS = (2, 4, 10, 3, 5, 9, 4, 6, 8)
_INN12_WEIGHTS_11 = (7, 2, 4, 10, 3, 5, 9, 4, 6, 8)
_INN12_WEIGHTS_12 = (3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8)


def _weighted_mod(digits: Sequence[int], weights: Sequence[int]) -> int:
    return sum(d * w for d, w in zip(digits, weights)) % 11 % 10


def validate_inn(value: str) -> bool:
    d = _digits(value)
    if len(d) == 10:
        return _weighted_mod(d[:9], _INN10_WEIGHTS) == d[9]
    if len(d) == 12:
        return (
            _weighted_mod(d[:10], _INN12_WEIGHTS_11) == d[10]
            and _weighted_mod(d[:11], _INN12_WEIGHTS_12) == d[11]
        )
    return False


def validate_ogrn(value: str) -> bool:
    d = _digits(value)
    if len(d) != 13:
        return False
    body = int("".join(str(x) for x in d[:12]))
    return body % 11 % 10 == d[12]


def validate_ogrnip(value: str) -> bool:
    d = _digits(value)
    if len(d) != 15:
        return False
    body = int("".join(str(x) for x in d[:14]))
    return body % 13 % 10 == d[14]


def validate_snils(value: str) -> bool:
    d = _digits(value)
    if len(d) != 11:
        return False
    number = d[:9]
    if len(set(number)) == 1:
        return False
    checksum = sum(digit * (9 - i) for i, digit in enumerate(number))
    if checksum < 100:
        control = checksum
    elif checksum in (100, 101):
        control = 0
    else:
        control = checksum % 101
        if control in (100, 101):
            control = 0
    return control == d[9] * 10 + d[10]


def validate_bik(value: str) -> bool:
    d = _digits(value)
    if len(d) != 9:
        return False
    # RF country code for the CBR BIC directory.
    if d[0] != 0 or d[1] != 4:
        return False
    # Positions 7..9 hold the conditional bank number: 00..01 and 50..999 are
    # reserved for correspondent-account bookkeeping but are still valid BIKs.
    return True


_ACCOUNT_WEIGHTS = (7, 1, 3) * 8


def validate_account(account: str, bik: str) -> bool:
    """20-digit account checksum, validated against the owning bank's BIK."""
    acc = "".join(ch for ch in account if ch.isdigit())
    bik_digits = "".join(ch for ch in bik if ch.isdigit())
    if len(acc) != 20 or len(bik_digits) != 9:
        return False
    if acc.startswith("301") or acc.startswith("30101"):
        prefix = "0" + bik_digits[4:6]
    else:
        prefix = bik_digits[6:9]
    control_string = prefix + acc
    total = sum(
        (int(ch) * w) % 10 for ch, w in zip(control_string, _ACCOUNT_WEIGHTS[: len(control_string)])
    )
    return total % 10 == 0


BIK_IN_TEXT = re.compile(r"\b04\d{7}\b")


def find_biks(text: str) -> list[str]:
    return BIK_IN_TEXT.findall(text)


def validate_iban(value: str) -> bool:
    """ISO 7064 MOD 97-10, the standard IBAN checksum.

    Move the 4-character country+check-digit prefix to the end, expand every
    letter to its base-36 value (A=10 ... Z=35), and the whole number must be
    congruent to 1 mod 97. This is a real, universally-used checksum - a
    random alphanumeric string of the right shape passes with probability
    1/97, comparable to the RF structured identifiers above.
    """
    v = re.sub(r"[\s-]", "", value).upper()
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{10,30}", v):
        return False
    rearranged = v[4:] + v[:4]
    try:
        digits = "".join(str(int(ch, 36)) for ch in rearranged)
        return int(digits) % 97 == 1
    except ValueError:
        return False


# ISO 9362 has no checksum; format + a mandatory nearby context word (bank,
# swift, bic, correspondent, ...) is the recognizer's only real safeguard.
SWIFT_BIC_RE = re.compile(r"\b[A-Z]{4}[A-Z]{2}[A-Z0-9]{2}(?:[A-Z0-9]{3})?\b")
