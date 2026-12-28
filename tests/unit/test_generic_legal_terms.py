"""A bare contract-role noun must never be treated as a real entity.

Regression for two real documents: natasha occasionally tags "Договор" or
"Исполнитель" (ubiquitous defined terms in Russian contract templates) as
PERSON/ORGANIZATION, and spaCy does the same with "Buyer"/"Seller" in English
M&A agreements - none of them real names. Once that happens once, fail-closed
verification demands every bare occurrence of that same common word be
redacted everywhere in the document. Before the generic-term filter existed
this either failed verification outright, or - once redaction covered every
occurrence - blacked out every "Buyer"/"Seller"/"Договор" in the contract,
making it unreadable even though none of it was personal data.
"""

from __future__ import annotations

from src.anonymization.presidio_engine import DetectionEngine
from src.domain.entities import DetectedEntity, Priority
from src.domain.generic_terms import is_generic_legal_term


class _FalsePositiveNer:
    """Simulates natasha mistakenly tagging a boilerplate word as an entity."""

    name = "fake-false-positive"

    def __init__(self, hits: list[tuple[str, str, str | None]]) -> None:
        # (surface_text, entity_type, normalized)
        self._hits = hits

    def analyze(self, text: str) -> list[DetectedEntity]:
        found = []
        for surface, entity_type, normalized in self._hits:
            start = text.find(surface)
            if start < 0:
                continue
            found.append(
                DetectedEntity(
                    start=start,
                    end=start + len(surface),
                    entity_type=entity_type,
                    score=0.85,
                    text=surface,
                    priority=Priority.NER,
                    normalized=normalized,
                )
            )
        return found


def test_is_generic_legal_term_matches_whole_word_only():
    assert is_generic_legal_term("Договор", None)
    assert is_generic_legal_term("Исполнителем", "исполнитель")  # by lemma
    assert is_generic_legal_term("ЗАКАЗЧИК", None)
    # A real organisation name containing the word is not filtered out.
    assert not is_generic_legal_term("Договор Плюс", None)
    assert not is_generic_legal_term('ООО "Исполнитель Сервис"', None)


def test_bare_contract_role_noun_is_never_flagged_by_ner():
    ner = _FalsePositiveNer([("Исполнитель", "ORGANIZATION", "исполнитель")])
    engine = DetectionEngine(ner_provider=ner)
    hits = engine.detect("Раздел 1. Исполнитель обязуется выполнить работы.", use_ner=True)
    assert not any(h.entity_type == "ORGANIZATION" and h.text == "Исполнитель" for h in hits)


def test_a_real_organisation_is_still_detected():
    ner = _FalsePositiveNer([("ООО Ромашка", "ORGANIZATION", "ооо ромашка")])
    engine = DetectionEngine(ner_provider=ner)
    hits = engine.detect("Договор с ООО Ромашка заключён сегодня.", use_ner=True)
    assert any(h.entity_type == "ORGANIZATION" and h.text == "ООО Ромашка" for h in hits)


def test_a_real_person_named_like_a_role_word_is_still_filtered_by_design():
    # Deliberately documents the trade-off: if a genuine surname happened to
    # be spelled exactly like one of these common nouns it would also be
    # filtered. None of GENERIC_TERMS are plausible surnames, so this is an
    # accepted, intentional precision/recall trade-off.
    ner = _FalsePositiveNer([("Стороны", "PERSON", "сторона")])
    engine = DetectionEngine(ner_provider=ner)
    hits = engine.detect("Стороны подписали акт.", use_ner=True)
    assert not any(h.text == "Стороны" for h in hits)


def test_english_contract_role_nouns_are_never_flagged_by_ner():
    ner = _FalsePositiveNer(
        [("Buyer", "ORGANIZATION", None), ("Seller", "PERSON", None)]
    )
    engine = DetectionEngine(ner_provider=ner)
    hits = engine.detect(
        "The Buyer shall pay the Seller within 30 days of Completion.", use_ner=True
    )
    assert not any(h.text in ("Buyer", "Seller") for h in hits)


def test_a_real_english_organisation_is_still_detected():
    ner = _FalsePositiveNer([("Acme Corporation Ltd", "ORGANIZATION", None)])
    engine = DetectionEngine(ner_provider=ner)
    hits = engine.detect("This Agreement is made with Acme Corporation Ltd.", use_ner=True)
    assert any(h.text == "Acme Corporation Ltd" for h in hits)


def test_organisation_name_containing_a_role_word_is_not_filtered():
    assert not is_generic_legal_term("Seller Solutions Ltd", None)
    assert not is_generic_legal_term("The Buyer Group Inc", None)
