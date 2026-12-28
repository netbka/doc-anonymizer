"""Postal addresses, Russian and international.

Two kinds of evidence: the address itself (a Russian postal index, or two or
more ``г.`` / ``ул.`` / ``д.`` parts) and the words that announce one ("having
its registered office at ..."). An address ends where the sentence goes on, so
every hit is cut at the first sign of that; taking a fixed number of characters
used to swallow half of the next clause.
"""

from __future__ import annotations

import re
from typing import Sequence

from presidio_analyzer import EntityRecognizer, Pattern, RecognizerResult

from src.anonymization.recognizers._base import RuPatternRecognizer
from src.domain.entities import EntityType
from src.domain.lexicon import is_ordinary

_SHORT = r"(?:г|гор|обл|край|респ|р-н|ул|пер|пр-т|пр-кт|просп|пр|пл|наб|ш|б-р|мкр|д|корп|кор|к|стр|влд|кв|оф|пом)"
_MARKER = rf"(?<![\w.]){_SHORT}\.\s*"
_LONG_MARKER = (
    r"(?<!\w)(?:город|область|район|улица|переулок|проспект|площадь|набережная|шоссе|"
    r"бульвар|микрорайон|дом|корпус|строение|квартира|офис|помещение)\s+"
)
# A part of an address starts like one: a capital, a digit or a quote.
_CHUNK = r"(?-i:[A-ZА-ЯЁ0-9«\"])[^,;\n]{0,44}"

# A PDF line may end inside an address; a blank line never does.
_GAP = r"(?:[ \u00a0]*\n[ \u00a0]*|[ \u00a0]+)"
_STREET = r"(?:street|avenue|road|boulevard|lane|drive|square|highway|prospect|str\.|st\.|ave\.|rd\.|blvd\.)"
_STREET_NAME = rf"(?-i:[A-Z][\w'’\-]+)(?:{_GAP}(?-i:[A-Z][\w'’\-]+)){{0,2}}"

# ", Suite 400", ", London E1 6AN", ", Wilmington, DE 19801"
_UNIT = rf"(?:,{_GAP}(?:suite|floor|unit|office|apt\.?|room){_GAP}\w{{1,6}})?"
_CITY = (
    rf"(?:(?:,{_GAP}{_STREET_NAME})?,?{_GAP}"
    rf"(?-i:[A-Z]{{1,2}}\d[\dA-Z]?{_GAP}\d[A-Z]{{2}}|[A-Z]{{2}}{_GAP}\d{{5}}(?:-\d{{4}})?)(?!\w))?"
)

PATTERNS = [
    # "1200 Market Street", "Abay avenue 10"
    Pattern(
        name="address-street-en",
        regex=rf"(?<![\w.,])\d{{1,5}}[a-z]?,?{_GAP}{_STREET_NAME}{_GAP}{_STREET}(?!\w){_UNIT}{_CITY}|"
        rf"(?<!\w){_STREET_NAME}{_GAP}{_STREET},?{_GAP}(?:no\.?{_GAP}|building{_GAP}|bld\.?{_GAP})?"
        rf"\d{{1,4}}(?:/\d{{1,3}})?[a-z]?(?![\w%]){_UNIT}{_CITY}",
        score=0.75,
    ),
    Pattern(
        name="address-indexed",
        regex=rf"(?<!\d)\d{{6}}\s*,\s*(?:{_MARKER}|{_LONG_MARKER})?{_CHUNK}"
        rf"(?:\s*,\s*(?:{_MARKER}|{_LONG_MARKER})?{_CHUNK}){{0,6}}",
        score=0.8,
    ),
    Pattern(
        name="address-markers",
        regex=rf"(?:{_MARKER}|{_LONG_MARKER}){_CHUNK}"
        rf"(?:\s*,\s*(?:{_MARKER}|{_LONG_MARKER}){_CHUNK}){{1,6}}",
        score=0.75,
    ),
]

_ABBREVIATION = re.compile(
    rf"(?<![\w.])(?:{_SHORT}|build|bldg|app|apt|st|str|ave|rd|blvd|sq|no|office|of|fl)\.$",
    re.IGNORECASE,
)
_SENTENCE_END = re.compile(r"\.(?=\s+[A-ZА-ЯЁ])|\.(?=\s*$)")
_CONTINUATION = re.compile(
    r"[;(\t]|\s/\s|\n\s*\n|\n\s*[^\W\d_][\w \-]{1,25}:|"
    r",?\s+(?:hereinafter|hereafter|incorporated|registered|represented|carrying|acting|"
    r"holding|having|duly|which|who|whose|business\s+identification|and\s+(?:a|the|is|has)\b|"
    r"инн|кпп|огрн\w*|бик|р/с|к/с|тел\b|телефон|e-?mail|эл\.|электронн\w+|в\s+лице|именуем\w+|"
    r"далее|паспорт|действующ\w+|зарегистрирован\w*|расположенн\w*)|"
    r",\s+(?-i:an?\s+[a-z])",
    re.IGNORECASE,
)
_ANNOUNCED = re.compile(
    r"(?<!\w)(?:registered\s+(?:office|address)(?:\s+(?:is|address))?\s*(?:at|:|located\s+at)|"
    r"principal\s+place\s+of\s+business\s+(?:is\s+)?(?:at|in)|having\s+its\s+address\s+at|"
    r"whose\s+address\s+is|residing\s+at|located\s+at|address\s*:|"
    r"(?:зарегистрирован|расположен|проживающ|находящ)\w*\s+по\s+адресу|"
    r"(?:юридический|почтовый|фактический)\s+адрес|место(?:\s|\s?на)хождени[ея]|"
    r"адрес(?:\s+(?:регистрации|места\s+нахождения|доставки|проживания))?(?=\s*:))"
    r"\s*:?\s*",
    re.IGNORECASE,
)
_MAX_ANNOUNCED = 240


def address_end(text: str, start: int, end: int) -> int:
    """Where the address starting at ``start`` really stops."""
    stop = _CONTINUATION.search(text, start, end)
    if stop is not None:
        end = stop.start()
    for match in _SENTENCE_END.finditer(text, start, end):
        if not _ABBREVIATION.search(text[start : match.end()]):
            end = match.start()
            break
    while end > start and text[end - 1] in " ,.;: \n\t–-":
        end -= 1
    return end


class AddressRecognizer(RuPatternRecognizer):
    def __init__(self) -> None:
        super().__init__(
            supported_entity=EntityType.ADDRESS,
            patterns=PATTERNS,
            name="AddressRecognizer",
        )

    def analyze(self, text, entities=None, nlp_artifacts=None, regex_flags=None):  # type: ignore[override]
        results = super().analyze(text, entities, nlp_artifacts, regex_flags)
        for result in results:
            result.end = address_end(text, result.start, result.end)
        return [r for r in results if _looks_like_address(text[r.start : r.end])]


def _looks_like_address(value: str) -> bool:
    if len(value.strip()) < 8:
        return False
    return any(ch.isdigit() for ch in value) or (
        re.search(rf"(?<![\w.])(?:г|гор|обл|ул|пер|пр-т|пр-кт|просп|наб|б-р|мкр)\.", value, re.I)
        is not None
    )


class AnnouncedAddressRecognizer(EntityRecognizer):
    """"registered office at <address>", "Address: <address>", "по адресу: <адрес>"."""

    def __init__(self) -> None:
        super().__init__(
            supported_entities=[EntityType.ADDRESS],
            name="AnnouncedAddressRecognizer",
            supported_language="ru",
        )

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
        for match in _ANNOUNCED.finditer(text):
            start = match.end()
            end = address_end(text, start, min(len(text), start + _MAX_ANNOUNCED))
            value = text[start:end]
            words = re.findall(r"[^\W\d_][\w'’\-]+", value)
            if (
                "," not in value
                or not any(ch.isdigit() for ch in value)
                or not any(w[0].isupper() and not is_ordinary(w) for w in words)
            ):
                continue  # "located at the Company's premises"
            results.append(
                RecognizerResult(
                    entity_type=EntityType.ADDRESS, start=start, end=end, score=0.8
                )
            )
        return results
