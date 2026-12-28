"""Names that announce themselves: companies by legal form, people by title,
patronymic, initials or position.

These anchors are language facts, not model guesses, so they both catch what the
small NER models miss ("Orlan Capital LLP", "Akimov Daniyar Kairatovich") and
outrank the models where the two disagree about the boundaries.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from src.domain.detection import normalize_value
from src.domain.entities import EntityType
from src.domain.lexicon import (
    has_proper_reading,
    is_cyrillic,
    is_dictionary_word,
    is_known_russian,
    is_ordinary,
    is_role_word,
)

OPEN_QUOTES = "“\"«„‟"
CLOSE_QUOTES = "”\"»“"

# A space, or one line break: PDF text wraps anywhere.
_GAP = r"(?:[  ]+|[  ]*\n[  ]*)"

_FORM_EN = (
    r"(?:L\.L\.C\.|L\.L\.P\.|L\.P\.|LLC|LLP|Limited|LIMITED|Ltd\b\.?|LTD\b\.?|Incorporated|"
    r"Inc\b\.?|INC\b\.?|Corporation|CORPORATION|Corp\b\.?|CORP\b\.?|P\.L\.C\.|PLC|Plc|plc|"
    r"GmbH|mbH|KGaA|AG|S\.A\.R\.L\.|S\.A\.|SARL|Sàrl|S\.à\s?r\.l\.|S\.r\.l\.|S\.p\.A\.|"
    r"N\.A\.|B\.V\.|BV|N\.V\.|NV|PJSC|OJSC|CJSC|JSC|OOO|PAO|OAO|ZAO|Pte\b\.?|PTE\b\.?|Pty\b\.?|"
    r"Oyj|OYJ|Oy|OY|A/S|ApS|FZE|FZCO|FZ-LLC|DMCC)"
)
_TRAILING_FORM_EN = re.compile(rf"(?:[\s,]+{_FORM_EN})+\s*$")
_TOKEN_EN = r"[A-Z0-9][\w&'’\-]*(?:\.(?:com|net|org|ru|io|ai|kz))?"
_JOINER = rf"(?:(?:of|and|for|the|&|de|du|van){_GAP})?"

_COMPANY_EN = re.compile(
    rf"(?<![\w.])(?P<name>{_TOKEN_EN}(?:{_GAP}{_JOINER}{_TOKEN_EN}){{0,6}}?"
    rf"(?:{_GAP}?\([A-Z][\w .]{{2,30}}\))?)"
    rf"[{CLOSE_QUOTES}]?,?{_GAP}{_FORM_EN}(?:,?{_GAP}{_FORM_EN})*(?!\w)"
    # "a company limited by shares", "Limited Liability Company"
    rf"(?!{_GAP}(?:by|BY|By|[Ll]iability|LIABILITY|[Pp]artnership)\b)"
)
_COMPANY_QUOTED_EN = re.compile(
    rf"[{OPEN_QUOTES}](?P<name>[^“”\"«»„\n]{{2,80}})[{CLOSE_QUOTES}]{_GAP}?,?{_GAP}?{_FORM_EN}(?!\w)"
)
# “TezKredit”, a joint stock company
_COMPANY_DESCRIBED_EN = re.compile(
    rf"[{OPEN_QUOTES}](?P<name>[^“”\"«»„\n]{{2,80}})[{CLOSE_QUOTES}],?{_GAP}an?{_GAP}"
    rf"(?:[\w-]+{_GAP}){{0,5}}?(?:company|partnership|corporation|bank)\b"
)

_FORM_RU = (
    r"(?:ООО|ОАО|ЗАО|ПАО|НАО|АО|ТОО|АНО|НКО|ФГУП|ГУП|МУП|ФГБУ|ГБУ|ОДО|СПАО|ЧОУ|"
    r"МКК|МФК|МФО|НПО|НПП|ЧОП|ТД|ГК|УК|СК|КБ|АКБ|ПКФ|ИП)"
)
_FORM_RU_LONG = (
    r"(?:обществ\w+\s+с\s+ограниченной\s+ответственностью|"
    r"(?:(?:не)?публичн\w+\s+|закрыт\w+\s+|открыт\w+\s+)?акционерн\w+\s+обществ\w+|"
    r"товариществ\w+\s+с\s+ограниченной\s+ответственностью|"
    r"автономн\w+\s+некоммерческ\w+\s+организаци\w+|"
    r"(?:государственн\w+|муниципальн\w+)\s+(?:унитарн\w+\s+)?(?:предприяти|учреждени)\w+)"
)
_QUOTED_NAME = r"(?:«(?P<{0}>[^»\n]{{1,100}})»{{1,2}}|[“„](?P<{1}>[^”“\n]{{1,100}})[”“]|\"(?P<{2}>[^\"\n]{{1,100}})\")"
_COMPANY_RU = re.compile(
    rf"(?<!\w){_FORM_RU}(?:{_GAP}{_FORM_RU})*{_GAP}?" + _QUOTED_NAME.format("a", "b", "c")
)
_COMPANY_RU_LONG = re.compile(
    rf"(?<!\w)(?i:{_FORM_RU_LONG}){_GAP}(?P<span>" + _QUOTED_NAME.format("a", "b", "c") + ")"
)
_COMPANY_RU_BARE = re.compile(
    rf"(?<!\w)(?:ООО|ОАО|ЗАО|ПАО|НАО|АО|ТОО|АНО|НКО|ФГУП|ГУП|МУП){_GAP}"
    rf"(?P<name>[А-ЯЁA-Z][\w\-]*(?:{_GAP}[А-ЯЁA-Z][\w\-]*){{0,3}})"
)
_FORM_RU_STRIP = re.compile(rf"(?<!\w)(?:{_FORM_RU}|(?i:{_FORM_RU_LONG}))(?!\w)")

_CAP = r"[A-ZА-ЯЁ][\w'’\-]+"
_INITIAL = r"[A-ZА-ЯЁ]\."
_TITLED = re.compile(
    rf"(?<!\w)(?:(?i:mr|mrs|ms|miss|dr|prof)\b\.?|(?i:г-н|г-жа|г-на|г-ну|господин\w*|госпож\w+)){_GAP}"
    rf"(?P<name>(?:{_INITIAL}{_GAP}?){{0,2}}{_CAP}(?:{_GAP}{_CAP}){{0,2}})"
)
_PATRONYMIC = (
    r"[A-ZА-ЯЁ][\w\-]+(?:ovich|evich|yevich|ovna|evna|yevna|ichna|"
    r"OVICH|EVICH|OVNA|EVNA|ович|евич|ович[аеуем]{1,2}|евич[аеуем]{1,2}|овн[аыуеой]{1,2}|"
    r"евн[аыуеой]{1,2}|ична|ОВИЧ|ЕВИЧ|ОВНА|ЕВНА)"
)
_WITH_PATRONYMIC = re.compile(
    rf"(?<!\w)(?:(?P<a>{_CAP}{_GAP}{_CAP}{_GAP}{_PATRONYMIC})|"
    rf"(?P<b>{_CAP}{_GAP}{_PATRONYMIC}(?:{_GAP}{_CAP})?))(?!\w)"
)
_WITH_INITIALS = re.compile(
    rf"(?<![\w.])(?:(?P<a>{_CAP}{_GAP}{_INITIAL}{_GAP}?{_INITIAL})|"
    rf"(?P<b>{_INITIAL}{_GAP}?{_INITIAL}{_GAP}?{_CAP}))(?!\w)"
)
_POSITION = (
    r"(?:(?:the\s+)?(?:general|managing|executive|independent|commercial|financial|deputy|sole)\s+)?"
    r"(?:director|ceo|cfo|coo|cto|chairman|chairwoman|chairperson|president|secretary|"
    r"member\s+of|authorised\s+signatory|authorized\s+signatory|partner|founder|shareholder)\b"
)
_WITH_POSITION = re.compile(
    rf"(?<!\w)(?P<name>{_CAP}(?:{_GAP}{_CAP}){{1,2}})(?:{_GAP}?\([^()\n]{{3,60}}\))?,{_GAP}(?i:{_POSITION})"
)
_INTRODUCED = re.compile(
    rf"(?<!\w)(?i:signed\s+by|represented\s+by|beneficiary\s*:|attention\s*:|attn\.?\s*:|"
    rf"in\s+the\s+person\s+of|contact\s+person\s*:|(?:full\s+)?name\s*:){_GAP}?"
    rf"(?:(?i:mr|mrs|ms|dr)\b\.?{_GAP})?(?P<name>{_CAP}(?:{_GAP}{_CAP}){{1,2}})"
)


@dataclass(frozen=True, slots=True)
class NameHit:
    start: int
    end: int
    entity_type: str
    core: str  # the name without legal form, quotes or title


def company_core(surface: str) -> str:
    """"Orlan Group LTD" and "ORLAN GROUP" are one company; so are the Russian forms."""
    core = re.sub(r"[“”\"«»„]", " ", surface)
    # English forms close the name ("AG Trading Ltd" keeps its "AG").
    core = _FORM_RU_STRIP.sub(" ", _TRAILING_FORM_EN.sub("", core))
    core = re.sub(r"\s*\([^()]*\)\s*$", "", core)  # "Orlan Trade (Cyprus) Limited"
    return re.sub(r"\s+", " ", core).strip(" ,.;:-")


def _trim_leading(text: str, start: int, end: int) -> int:
    """Drop words that merely precede a name: "the Buyer and AG Trading"."""
    while True:
        match = re.match(r"([\w'’\-]+)[\s,]+", text[start:end])
        if match is None:
            return start
        word = match.group(1)
        if not (
            is_role_word(word)
            or word.casefold() in _LEADING_WORDS
            or (word.islower() and is_dictionary_word(word))
        ):
            return start
        start += match.end()


_LEADING_WORDS = frozenset(
    """
    the a an this that these those and or of by to for in on at from with between
    under with whereas provided dated per via into whose his her its their our mr
    mrs ms dr signed represented director ceo chairman
    и или от для в на с по между как
    """.split()
)


def find_companies(text: str) -> list[NameHit]:
    hits: list[NameHit] = []

    def add(start: int, end: int, name: str) -> None:
        core = company_core(name)
        words = re.findall(r"[^\W\d_][\w'’\-]*", core)
        if not words or all(is_role_word(w) or w.casefold() in _LEADING_WORDS for w in words):
            return  # "Private Company Limited", "ООО «Заказчик»" in a template
        hits.append(NameHit(start, end, EntityType.ORGANIZATION, core))

    for pattern in (_COMPANY_QUOTED_EN, _COMPANY_DESCRIBED_EN):
        for match in pattern.finditer(text):
            end = match.end() if pattern is _COMPANY_QUOTED_EN else match.end("name")
            start = match.start() if pattern is _COMPANY_QUOTED_EN else match.start("name")
            add(start, end, match.group("name"))
    for match in _COMPANY_EN.finditer(text):
        start = _trim_leading(text, match.start("name"), match.end("name"))
        add(start, match.end(), text[start : match.end("name")])
    for match in _COMPANY_RU.finditer(text):
        name = match.group("a") or match.group("b") or match.group("c")
        if match.group(0).startswith("ИП"):
            continue
        add(match.start(), match.end(), name)
    for match in _COMPANY_RU_LONG.finditer(text):
        add(match.start("span"), match.end("span"), match.group("a") or match.group("b") or match.group("c"))
    for match in _COMPANY_RU_BARE.finditer(text):
        words = match.group("name").split()
        while words and is_role_word(words[-1]):
            words.pop()
        if not words or is_role_word(words[0]):
            continue
        end = match.start("name") + len(match.group("name"))
        if len(words) != len(match.group("name").split()):
            end = text.index(words[-1], match.start("name")) + len(words[-1])
        add(match.start(), end, " ".join(words))
    return hits


def find_persons(text: str) -> list[NameHit]:
    hits: list[NameHit] = []

    def add(start: int, end: int, anchored: bool) -> None:
        words = re.findall(r"[^\W\d_][\w'’\-]+", text[start:end])
        if not words or any(is_role_word(w) for w in words):
            return
        if not anchored and all(
            is_ordinary(w, heading=True) and not has_proper_reading(w, person=True) for w in words
        ):
            return
        hits.append(NameHit(start, end, EntityType.PERSON, text[start:end]))

    for match in _TITLED.finditer(text):
        add(match.start("name"), match.end("name"), anchored=True)
    for pattern in (_WITH_PATRONYMIC, _WITH_INITIALS):
        for match in pattern.finditer(text):
            start = _trim_leading(text, match.start(), match.end())
            if len(re.findall(r"\w+", text[start : match.end()])) > 1:
                add(start, match.end(), anchored=False)
    for pattern in (_WITH_POSITION, _INTRODUCED):
        for match in pattern.finditer(text):
            start = _trim_leading(text, match.start("name"), match.end("name"))
            if len(text[start : match.end("name")].split()) > 1:
                add(start, match.end("name"), anchored=False)
    return hits


_CAPITALISED_PAIR = re.compile(
    r"(?<![\w.'’\-])[A-ZА-ЯЁ][a-zа-яё'’\-]+(?:[ \u00a0]+[A-ZА-ЯЁ][a-zа-яё'’\-]+){1,3}(?![\w'’\-])"
)


def find_unfamiliar_pairs(text: str, lowercase_seen: frozenset[str]) -> list[NameHit]:
    """Two or more capitalised non-dictionary words in a row: "Marat Zhaksenov".

    The small models miss such names outside a full sentence (a notice block, a
    table cell). Contract terms never look like this: at least one of their words
    is in the dictionary.
    """
    hits: list[NameHit] = []
    for match in _CAPITALISED_PAIR.finditer(text):
        run: list[re.Match[str]] = []
        for word in [*re.finditer(r"[\w'’\-]+", match.group(0)), None]:
            if word is not None and _is_unfamiliar(word.group(0), lowercase_seen):
                run.append(word)
                continue
            if len(run) >= 2:
                start, end = match.start() + run[0].start(), match.start() + run[-1].end()
                hits.append(NameHit(start, end, EntityType.PERSON, text[start:end]))
            run = []
    return hits


def _is_unfamiliar(word: str, lowercase_seen: frozenset[str]) -> bool:
    if len(word) < 3 or is_ordinary(word, lowercase_seen):
        return False
    return not is_cyrillic(word) or has_proper_reading(word, person=True) or not is_known_russian(word)


def normalize_company(surface: str) -> str:
    return normalize_value(company_core(surface))
