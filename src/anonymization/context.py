"""What the document itself says about its words.

Detection runs paragraph by paragraph, but whether "OC" or "Claim" is a name is
decided by the whole document: contracts define their own vocabulary, and the
definition tells a role ("the “Buyer”") from a short name of a real company
("“OC” means “Orlan Capital LLP”, ..."). This is read once, before detection,
and lives only as long as the job.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable

from src.anonymization.names import CLOSE_QUOTES, OPEN_QUOTES, NameHit, find_companies
from src.domain.detection import normalize_value
from src.domain.lexicon import is_acronym, is_ordinary, is_public_acronym

_WORD = re.compile(r"[^\W\d_][\w'’\-]*")
_LOWERCASE_WORD = re.compile(r"(?<![\w@./\-])[a-zа-яё]{3,}(?![\w@]|[./]\w)")
_QUOTED = rf"[{OPEN_QUOTES}](?P<term>[^“”\"«»„\n]{{1,80}})[{CLOSE_QUOTES}]"

# “X” means ... / «X» означает ...
_MEANS = re.compile(
    _QUOTED + r"\s*,?\s*(?:means?|shall\s+mean|refers?\s+to|has\s+the\s+meaning|"
    r"означа\w+|понима\w+|[–—-])\s+"
    # Looked at, not consumed: one line may define several terms.
    r"(?=(?P<definition>[^\n]{0,300}))"
)
# ... (the “X”) / (далее – «X»)
_PARENTHESES = re.compile(r"\((?P<inside>[^()\n]{0,120})\)")
_QUOTED_RE = re.compile(_QUOTED)
# ... hereinafter referred to as the “X” / именуемое в дальнейшем «X»
_HEREINAFTER = re.compile(
    r"(?:hereinafter|hereafter|referred\s+to\s+as|именуем\w+|далее)[^“”\"«»„\n]{0,60}" + _QUOTED,
    re.IGNORECASE,
)
_BEFORE = 200


@dataclass(slots=True)
class DocumentContext:
    lowercase_seen: frozenset[str] = frozenset()
    # Defined terms that name a role or a thing, casefolded.
    generic_terms: set[str] = field(default_factory=set)
    # Short names of real organisations: exact surface -> normalised full name.
    aliases: dict[str, str] = field(default_factory=dict)
    _alias_pattern: re.Pattern[str] | None = None

    def is_generic(self, phrase: str) -> bool:
        return normalize_value(phrase) in self.generic_terms

    def alias_pattern(self) -> re.Pattern[str] | None:
        if self.aliases and self._alias_pattern is None:
            names = sorted(self.aliases, key=len, reverse=True)
            self._alias_pattern = re.compile(
                rf"(?<!\w)(?:{'|'.join(_spaced(n) for n in names)})(?!\w)"
            )
        return self._alias_pattern

    def company_behind(self, alias: str) -> str:
        return self.aliases[" ".join(alias.split())]

    def clear(self) -> None:
        self.lowercase_seen = frozenset()
        self.generic_terms.clear()
        self.aliases.clear()
        self._alias_pattern = None


def _spaced(name: str) -> str:
    return r"\s+".join(re.escape(part) for part in name.split())


# A line break inside a paragraph (a PDF line, a soft break in Word).
_WRAP = re.compile(r"(?<!\n)[ \u00a0]*\n[ \u00a0]*(?!\n)")


def is_heading(text: str) -> bool:
    letters = [ch for ch in text if ch.isalpha()]
    return len(letters) >= 4 and sum(ch.isupper() for ch in letters) >= 0.7 * len(letters)


def _expansion(acronym: str, phrase: str) -> str | None:
    """The part of ``phrase`` the acronym stands for.

    "DIFC" / "the Dubai International Financial Centre", "LUSE" / "the Lusaka
    Stock Exchange": every capitalised word starts with the next letter taken.
    """
    words = [m for m in _WORD.finditer(phrase) if m.group(0)[0].isupper()]
    letters = "".join(ch for ch in acronym.casefold() if ch.isalpha())
    for first in range(len(words)):
        for last in range(len(words), first + 1, -1):
            names = [m.group(0).casefold() for m in words[first:last]]
            if _spells(letters, names):
                return phrase[words[first].start() : words[last - 1].end()]
    return None


def _spells(letters: str, names: list[str]) -> bool:
    if len(names) > len(letters) or not names or letters[:1] != names[0][:1]:
        return False

    def fits(index: int, rest: str) -> bool:
        if index == len(names):
            return not rest
        name = names[index]
        if not rest or rest[0] != name[0]:
            return False
        # The word gives its initial and possibly a few more letters, in order.
        taken, position = 1, 1
        if fits(index + 1, rest[1:]):
            return True
        while taken < len(rest):
            position = name.find(rest[taken], position)
            if position < 0:
                return False
            position += 1
            taken += 1
            if fits(index + 1, rest[taken:]):
                return True
        return False

    return fits(0, letters)


def _is_named(phrase: str, lowercase_seen: frozenset[str]) -> bool:
    return any(not is_ordinary(w, lowercase_seen) for w in _WORD.findall(phrase) if w[0].isupper())


def build_context(texts: Iterable[str]) -> DocumentContext:
    texts = [t for t in texts if t and t.strip()]
    seen: set[str] = set()
    for text in texts:
        seen.update(_LOWERCASE_WORD.findall(text))
    context = DocumentContext(lowercase_seen=frozenset(seen))
    texts = [_WRAP.sub(" ", t) for t in texts]
    for text in texts:
        _read_definitions(text, context)
    _read_undefined_acronyms(texts, context)
    # A term one clause defines as a company's short name is never a mere role.
    context.generic_terms -= {normalize_value(alias) for alias in context.aliases}
    return context


_ACRONYM = re.compile(r"(?<![\w.\-])[A-ZА-ЯЁ]{3,6}(?![\w\-])")
_CAPITALISED_PHRASE = re.compile(
    r"(?<!\w)[A-ZА-ЯЁ][a-zа-яё]+(?:\s+(?:(?:of|and|for|the|по|и)\s+)*[A-ZА-ЯЁ][a-zа-яё]+){1,6}"
)


def _read_undefined_acronyms(texts: list[str], context: DocumentContext) -> None:
    """"LUSE" used without a definition next to "Lusaka Stock Exchange" in full."""
    acronyms = {
        a
        for text in texts
        if not is_heading(text)
        for a in _ACRONYM.findall(text)
        if a not in context.aliases
        and not context.is_generic(a)
        and not is_ordinary(a, context.lowercase_seen)
    }
    if not acronyms:
        return
    initials = {a[0] for a in acronyms}
    phrases = {
        p
        for text in texts
        for p in _CAPITALISED_PHRASE.findall(text)
        if initials & {w[0] for w in p.split()} and _is_named(p, context.lowercase_seen)
    }
    for acronym in acronyms:
        for phrase in sorted(phrases):
            expansion = _expansion(acronym, phrase)
            if expansion and _is_named(expansion, context.lowercase_seen):
                context.aliases[acronym] = normalize_value(expansion)
                break


def _read_definitions(text: str, context: DocumentContext) -> None:
    if not any(q in text for q in OPEN_QUOTES) and "(" not in text:
        return
    for match in _MEANS.finditer(text):
        definition = match.group("definition")
        phrase = re.split(r"[.,;(]", definition, maxsplit=1)[0]
        _classify(match.group("term"), definition, phrase, context, after=True)
    for match in _HEREINAFTER.finditer(text):
        before = text[max(0, match.start() - _BEFORE) : match.start()]
        _classify(match.group("term"), before, before, context, after=False)
    for match in _PARENTHESES.finditer(text):
        before = text[max(0, match.start() - _BEFORE) : match.start()]
        phrase = re.split(r"[.,;:“”\"«»]", before.rstrip(" ”\"»"))[-1]
        inside = match.group("inside")
        quoted = [m.group("term") for m in _QUOTED_RE.finditer(inside)]
        if not quoted and is_acronym(inside.strip()):
            quoted = [inside.strip()]
        for term in quoted:
            _classify(term, before, phrase, context, after=False)


def _classify(
    term: str, surroundings: str, phrase: str, context: DocumentContext, after: bool
) -> None:
    term = " ".join(term.split())
    term = re.sub(r"^(?:the|an?)\s+", "", term.strip(" ,.;:"), flags=re.IGNORECASE)
    words = _WORD.findall(term)
    if not words:
        return
    unfamiliar = [w for w in words if not is_ordinary(w, context.lowercase_seen)]
    acronym = words[0] if len(words) == 1 and is_acronym(words[0]) else None
    expansion = _expansion(acronym, phrase) if acronym else None
    if expansion is not None:
        # An abbreviation of something that is itself a name is a name ("DIFC"),
        # an abbreviation of ordinary words is not ("SHA").
        company = _nearest_company(surroundings, after)
        if company is not None and normalize_value(company.core) == normalize_value(expansion):
            context.aliases.setdefault(term, normalize_value(company.core))
        elif _is_named(expansion, context.lowercase_seen):
            context.aliases.setdefault(term, normalize_value(expansion))
        else:
            context.generic_terms.add(normalize_value(term))
        return
    company = _nearest_company(surroundings, after)
    if company is not None and _shortens(term, words, unfamiliar, company):
        context.aliases.setdefault(term, normalize_value(company.core))
        return
    if not unfamiliar:
        context.generic_terms.add(normalize_value(term))
        return
    if acronym and company is None:
        context.generic_terms.add(normalize_value(term))


def _nearest_company(text: str, after: bool) -> NameHit | None:
    companies = find_companies(text)
    if after:
        # The definition must *start* with the company, not mention one later on.
        companies = [c for c in companies if c.start <= 60]
        return min(companies, key=lambda c: c.start, default=None)
    return max(companies, key=lambda c: c.end, default=None)


def _shortens(term: str, words: list[str], unfamiliar: list[str], company: NameHit) -> bool:
    """Is ``term`` a short *name* of the company rather than its role in the contract?"""
    core = normalize_value(company.core)
    if re.search(rf"(?<!\w){re.escape(normalize_value(term))}(?!\w)", core):
        return True
    return (
        len(words) == 1
        and bool(unfamiliar)
        and not is_public_acronym(words[0])
        and core[:1] == words[0][0].casefold()
    )
