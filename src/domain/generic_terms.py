"""Contract boilerplate that local NER can mistake for a real entity.

"Buyer", "Seller", "Party" (English) and "Исполнитель", "Заказчик", "Сторона"
(Russian) are capitalised *defined terms* in virtually every contract
template - a stand-in for whichever real party is named earlier in the
document, not a name in their own right. Both natasha (trained on Russian
news text) and spaCy's English model occasionally tag one of these as PERSON
or ORGANIZATION. Once that happens even once, the value gets a placeholder
and the fail-closed verification pass (which checks whether the detected
value's *normalised* form still appears anywhere) then demands every bare
occurrence of that same common word be blacked out too - dozens or hundreds
of times in a longer contract - while the redaction sweep, keyed on the exact
surface form(s) NER actually flagged, only ever covers a subset of them. The
result is neither a leak nor a usable document: either a guaranteed
verification failure, or - once redaction is made aggressive enough to
actually cover every occurrence - a contract with every "Buyer"/"Seller"
blacked out, unreadable even though none of it was ever personal data.

Filtering this fixed, small set of generic role/document nouns out of
PERSON/ORGANIZATION/LOCATION detection - by lemma or exact (not substring)
surface match - closes that gap at its source, rather than trying to make
redaction coverage match an ever-broadening verification target.
"""

from __future__ import annotations

GENERIC_RU_TERMS: frozenset[str] = frozenset(
    {
        "договор", "исполнитель", "заказчик", "сторона", "стороны",
        "работы", "услуги", "документ", "приложение", "соглашение",
        "контракт", "поставщик", "покупатель", "продавец",
        "арендатор", "арендодатель", "подрядчик", "субподрядчик",
        "акт", "счет", "счёт", "накладная", "протокол", "система",
    }
)

GENERIC_EN_TERMS: frozenset[str] = frozenset(
    {
        "buyer", "seller", "party", "parties", "purchaser", "vendor",
        "agreement", "contract", "company", "companies", "shareholder",
        "shareholders", "borrower", "lender", "landlord", "tenant",
        "supplier", "customer", "client", "contractor", "subcontractor",
        "guarantor", "assignor", "assignee", "licensor", "licensee",
        "employer", "employee", "director", "directors", "effective date",
        "completion", "closing", "transaction", "schedule", "exhibit",
        "annex", "recital", "recitals",
    }
)

GENERIC_TERMS: frozenset[str] = GENERIC_RU_TERMS | GENERIC_EN_TERMS


def is_generic_legal_term(text: str, normalized: str | None) -> bool:
    """True when the whole matched span is one of these terms - not a
    substring check, so a real name containing one of these words
    (e.g. an organisation named "Seller Solutions Ltd") is unaffected.
    """
    candidates = {text.strip().casefold()}
    if normalized:
        candidates.add(normalized.strip().casefold())
    return bool(candidates & GENERIC_TERMS)
