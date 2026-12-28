"""Second opinion on every hit of the NER models.

A model hit is a proposal. It survives only with the part that can actually be a
name; a hit made of dictionary words is dropped before it can be swept through
the whole document. See :mod:`src.domain.lexicon` for what "dictionary word"
means and :mod:`src.anonymization.context` for the document's own vocabulary.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from src.anonymization.context import DocumentContext, is_heading
from src.anonymization.names import company_core
from src.domain.detection import normalize_value
from src.domain.entities import DetectedEntity, EntityType
from src.domain.generic_terms import is_generic_legal_term
from src.domain.lexicon import (
    has_proper_reading,
    is_acronym,
    is_country,
    is_cyrillic,
    is_given_name_word,
    is_home_jurisdiction,
    is_institution_word,
    is_ordinary,
    is_org_tail,
    is_place_prefix,
    is_role_word,
)

# Boundaries a name never crosses; the models happily do.
_HARD_BREAK = re.compile(r"[;:•\t]|\n[  ]*\n|[”»\"][^“«\"”»]{0,40}[“«\"]")
_TOKEN = re.compile(r"[^\W\d_][\w'’\-&]*")
_POSSESSIVE = re.compile(r"['’]s?$")
_ARTICLE = re.compile(r"^(?:the|an?)\s+", re.IGNORECASE)
_QUOTES = "“”\"«»„"


@dataclass(slots=True)
class _Token:
    start: int
    end: int
    text: str
    ordinary: bool


def refine(entity: DetectedEntity, text: str, context: DocumentContext) -> list[DetectedEntity]:
    """The plausible part(s) of one PERSON / ORGANIZATION / LOCATION hit, or nothing."""
    surface = text[entity.start : entity.end]
    if is_generic_legal_term(surface, entity.normalized) or context.is_generic(surface):
        return []
    out: list[DetectedEntity] = []
    cursor = entity.start
    for match in _HARD_BREAK.finditer(surface):
        out.extend(_refine_piece(entity, cursor, entity.start + match.start(), text, context))
        cursor = entity.start + match.end()
    out.extend(_refine_piece(entity, cursor, entity.end, text, context))
    return out


def _refine_piece(
    entity: DetectedEntity, start: int, end: int, text: str, context: DocumentContext
) -> list[DetectedEntity]:
    heading = is_heading(text)
    tokens = []
    for match in _TOKEN.finditer(text, start, end):
        word = _POSSESSIVE.sub("", match.group(0)) or match.group(0)
        tokens.append(
            _Token(
                match.start(),
                match.start() + len(word),
                word,
                is_ordinary(word, context.lowercase_seen, heading) or word.islower(),
            )
        )
    if not tokens:
        return []
    phrase = _ARTICLE.sub("", text[tokens[0].start : tokens[-1].end])
    if is_home_jurisdiction(phrase) or context.is_generic(phrase):
        return []
    if is_country(phrase):
        first = tokens[-1].end - len(phrase)
        return [_cut(entity, first, tokens[-1].end, text, EntityType.LOCATION, exact=phrase.isupper())]

    names = [t for t in tokens if not t.ordinary]
    if not names:
        return _all_ordinary(entity, tokens, start, end, text, context, heading)

    if entity.entity_type == EntityType.PERSON:
        groups = _person_groups(tokens)
    elif any(is_institution_word(t.text) and not t.text.islower() for t in tokens):
        groups = [_whole_institution(tokens)]
    else:
        groups = _name_groups(tokens, text)

    out = []
    for group in groups:
        first, last = group[0].start, group[-1].end
        entity_type = entity.entity_type
        if entity_type == EntityType.LOCATION:
            first = _with_place_prefix(text, first)
        value = text[first:last]
        if is_country(value):
            entity_type = EntityType.LOCATION
        elif entity_type == EntityType.PERSON and len(group) == 1 and is_acronym(value):
            entity_type = EntityType.ORGANIZATION
        out.append(_cut(entity, first, last, text, entity_type, exact=len(group) == 1 and is_acronym(value)))
    return out


def _all_ordinary(
    entity: DetectedEntity,
    tokens: list[_Token],
    start: int,
    end: int,
    text: str,
    context: DocumentContext,
    heading: bool,
) -> list[DetectedEntity]:
    """Names that do consist of dictionary words: "Mark Baker", «Ромашка», "Blue Sky Capital"."""
    words = [t.text for t in tokens]
    first, last = tokens[0].start, tokens[-1].end
    unseen = all(w.casefold() not in context.lowercase_seen for w in words)
    if any(is_role_word(w) for w in words):
        return []
    keep = False
    if entity.entity_type == EntityType.PERSON:
        if is_cyrillic(words[0]):
            keep = unseen and any(has_proper_reading(w, person=True) for w in words)
        else:
            keep = 2 <= len(words) <= 3 and is_given_name_word(words[0]) and all(
                w[0].isupper() for w in words
            ) and not heading
    elif is_cyrillic(words[0]):
        quoted = any(ch in _QUOTES for ch in text[max(0, start - 1) : end + 1])
        if entity.entity_type == EntityType.ORGANIZATION:
            keep = quoted or (
                len(words) >= 2
                and not heading
                and is_org_tail(words[-1])
                and all(w[0].isupper() for w in words)
            )
        else:
            keep = unseen and any(has_proper_reading(w) for w in words)
    elif entity.entity_type == EntityType.ORGANIZATION:
        keep = len(words) >= 2 and is_org_tail(words[-1]) and not heading and all(
            w[0].isupper() for w in words
        )
    return [_cut(entity, first, last, text, entity.entity_type, exact=True)] if keep else []


def _person_groups(tokens: list[_Token]) -> list[list[_Token]]:
    """Adjacent name words; a given name that is also a word joins its surname."""

    def belongs(token: _Token) -> bool:
        if not token.ordinary:
            return True
        if is_role_word(token.text) or not token.text[0].isupper():
            return False
        return (
            len(token.text) == 1
            or is_given_name_word(token.text)
            or has_proper_reading(token.text, person=True)
        )

    groups: list[list[_Token]] = [[]]
    for token in tokens:
        if belongs(token):
            groups[-1].append(token)
        elif groups[-1]:
            groups.append([])
    return [g for g in groups if any(not t.ordinary for t in g)]


def _with_place_prefix(text: str, first: int) -> int:
    match = re.search(r"([^\W\d_]+)\.?[ \u00a0\-]+$", text[max(0, first - 20) : first])
    if match and match.group(1)[0].isupper() and is_place_prefix(match.group(1)):
        return first - len(match.group(0))
    return first


def _whole_institution(tokens: list[_Token]) -> list[_Token]:
    """"the National Bank of the Republic of Belarus" without the article."""
    first = 0
    while first < len(tokens) - 1 and tokens[first].ordinary and tokens[first].text.islower():
        first += 1
    last = len(tokens)
    while last > first + 1 and tokens[last - 1].ordinary and tokens[last - 1].text.islower():
        last -= 1
    return tokens[first:last]


def _name_groups(tokens: list[_Token], text: str) -> list[list[_Token]]:
    """Runs of name words, bridging one capitalised or joining word: "Burj Nahar Tower Dubai"."""
    groups: list[list[_Token]] = []
    bridge: list[_Token] = []
    for token in tokens:
        if not token.ordinary:
            if groups and len(bridge) <= 1 and "," not in text[groups[-1][-1].end : token.start]:
                groups[-1].extend([*bridge, token])
            else:
                groups.append([token])
            bridge = []
        else:
            bridge.append(token)
    return groups


def _cut(
    entity: DetectedEntity, start: int, end: int, text: str, entity_type: str, exact: bool
) -> DetectedEntity:
    value = text[start:end]
    untouched = start == entity.start and end == entity.end
    normalized = entity.normalized if untouched else None
    if entity_type == EntityType.ORGANIZATION:
        core = company_core(normalized or value)
        normalized = core if normalize_value(core) else normalized
    return DetectedEntity(
        start=start,
        end=end,
        entity_type=entity_type,
        score=entity.score,
        text=value,
        priority=entity.priority,
        normalized=normalized,
        recognizer=entity.recognizer,
        exact=exact,
    )
