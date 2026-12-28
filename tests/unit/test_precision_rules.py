"""The rules behind tests/integration/test_precision.py, one by one, without models."""

from __future__ import annotations

import pytest

import docx_builder as fx
from fake_ner import FakeNerProvider
from src.anonymization.context import build_context
from src.anonymization.names import find_companies, find_persons
from src.anonymization.presidio_engine import DetectionEngine
from src.anonymization.service import AnonymizationService
from src.domain.entities import DetectedEntity, EntityType
from src.domain.replacement import PlaceholderMap
from src.docx.text_map import build_part_maps
from src.pdf.redactor import clear_of_neighbours


@pytest.fixture(scope="module")
def engine():
    return DetectionEngine()


def found(engine, text, entity_type):
    return [text[e.start : e.end] for e in engine.detect(text) if e.entity_type == entity_type]


def anonymized(settings, vocabulary, paragraphs):
    service = AnonymizationService(settings, ner_provider=FakeNerProvider(vocabulary))
    result = service.process(fx.simple_document(paragraphs))
    assert result.verified
    return "\n".join(fx.extract_all_part_texts(result.content).values())


# -- a model's mistake must not spread ----------------------------------------
@pytest.mark.parametrize(
    "word, entity_type",
    [
        ("Claim", "ORGANIZATION"), ("Losses", "PERSON"), ("Warranty", "ORGANIZATION"),
        ("Person", "ORGANIZATION"), ("USD", "ORGANIZATION"), ("IFRS", "ORGANIZATION"),
        ("Займодавец", "PERSON"), ("Неустойка", "ORGANIZATION"), ("НДС", "ORGANIZATION"),
        ("Majeure", "ORGANIZATION"),
    ],
)
def test_ordinary_word_tagged_by_the_model_stays(settings, word, entity_type):
    text = anonymized(settings, {word: entity_type}, [f"{word} (1).", f"См. {word} / see {word}."])
    assert text.count(word) == 3


def test_name_that_is_also_a_word_is_hidden_only_as_a_name(settings):
    text = anonymized(settings, {}, ["Арендодатель – ООО «Ромашка».", "Ромашка и букет: ромашка."])
    assert "Ромашка" not in text
    assert "букет: ромашка" in text


def test_acronym_is_swept_in_its_own_case_only(settings):
    text = anonymized(
        settings, {}, ["“ICE” means “Ilmari Cargo Express LLP”.", "ICE delivers no ice."]
    )
    assert "ICE" not in text
    assert "delivers no ice" in text


# -- the document's own definitions -------------------------------------------
def test_defined_short_names_are_told_from_defined_terms():
    context = build_context(
        [
            "“OC” means “Orlan Capital LLP”, a limited liability partnership.",
            "“SHA” means the shareholders’ agreement. “Fenwick” means Fenwick Shipping Limited.",
            "Orlan Trade Ltd (the “Buyer”)",
        ]
    )
    assert set(context.aliases) == {"OC", "Fenwick"}
    assert context.is_generic("SHA")


def test_company_and_person_anchors():
    text = "ООО «Вектор-Плюс» и Tervola Holding Ltd., директор Акимов Данияр Кайратович"
    assert {h.core for h in find_companies(text)} == {"Вектор-Плюс", "Tervola Holding"}
    assert [text[h.start : h.end] for h in find_persons(text)] == ["Акимов Данияр Кайратович"]
    assert find_companies("a private company limited by shares, Limited Liability Company") == []


# -- structured recognizers ---------------------------------------------------
def test_bic_is_not_any_long_word_near_a_bank(engine):
    assert found(engine, "SWIFT: DEUTDEFF500", EntityType.SWIFT_BIC) == ["DEUTDEFF500"]
    for text in ("the arabic version of TRANSFER", "bank property PROPERTY", "SWIFT payments"):
        assert found(engine, text, EntityType.SWIFT_BIC) == []


def test_heading_number_is_not_a_url(engine):
    for text in ("2.SALE AND PURCHASE", "1.DEFINITIONS", "notify the Buyer.In addition"):
        assert found(engine, text, EntityType.URL) == []
    assert found(engine, "see portal.example.com", EntityType.URL) == ["portal.example.com"]


@pytest.mark.parametrize(
    "text, date",
    [
        ("issued on 17.09.2024.", "17.09.2024"),
        ("due 31 December 2026 and", "31 December 2026"),
        ("as of March 3, 2026 between", "March 3, 2026"),
        ("this 1st day of June, 2026", "1st day of June, 2026"),
    ],
)
def test_dates(engine, text, date):
    assert found(engine, text, EntityType.DATE) == [date]


def test_registration_numbers(engine):
    kind = EntityType.REGISTRATION_NUMBER
    assert found(engine, "business identification number is 250340911327,", kind) == ["250340911327"]
    assert found(engine, "license №02.24.0017.M dated", kind) == ["02.24.0017.M"]
    assert found(engine, "Кадастровый номер 77:01:0001234:567.", kind) == ["77:01:0001234:567"]
    assert found(engine, "a licence for 2026 under Clause 4", kind) == []


def test_address_stops_where_the_sentence_goes_on(engine):
    text = (
        "having its registered office at Fjord avenue, building 50, Bergen, a microfinance "
        "organization carrying on microcredit activities"
    )
    assert max(found(engine, text, EntityType.ADDRESS), key=len) == "Fjord avenue, building 50, Bergen"


# -- Word text and PDF geometry -----------------------------------------------
def test_tab_and_line_break_are_part_of_the_text():
    from lxml import etree

    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    root = etree.fromstring(
        f'<w:body xmlns:w="{w}"><w:p><w:pPr><w:tabs><w:tab w:val="left"/></w:tabs></w:pPr>'
        "<w:r><w:t>2.</w:t><w:tab/><w:t>SALE</w:t><w:br/><w:t>x</w:t></w:r></w:p></w:body>"
    )
    assert [m.text for m in build_part_maps(root)] == ["2.\tSALE\nx"]


def test_redaction_box_does_not_touch_the_neighbouring_line():
    above, target, after = (56.0, 28.6, 160.0, 37.6), (58.9, 37.8, 79.4, 46.8), (81.6, 37.8, 99.4, 46.8)
    left, top, right, bottom = clear_of_neighbours(target, [above, after])
    assert top > above[3] and right < after[0]
    assert left < target[0] and bottom > target[3]
    # Overlapping line boxes: a strip through the middle is enough to delete the text.
    left, top, right, bottom = clear_of_neighbours(target, [(56.0, 30.0, 160.0, 39.5)])
    assert 39.5 < top < bottom


# -- placeholders -------------------------------------------------------------
def test_one_name_has_one_placeholder_whatever_its_type():
    placeholders = PlaceholderMap()

    def entity(kind, **extra):
        return DetectedEntity(0, 7, kind, 0.9, text="Tervola", **extra)

    first = placeholders.placeholder_for(entity(EntityType.ORGANIZATION))
    assert placeholders.placeholder_for(entity(EntityType.PERSON)) == first


def test_exact_values_are_checked_apart():
    placeholders = PlaceholderMap()
    placeholders.placeholder_for(
        DetectedEntity(0, 3, EntityType.ORGANIZATION, 0.9, text="ICE", exact=True)
    )
    assert placeholders.exact_values() == {"ICE"}
    assert placeholders.known_values() == set()
    assert placeholders.literal_pattern().findall("ICE ice Ice") == ["ICE"]


@pytest.mark.parametrize("space", ["  ", "\u00a0"])
def test_company_alias_uses_consistent_spacing(space):
    context = build_context([f"“Blue{space}Sky” means “Blue Sky Capital Inc.”."])
    assert context.company_behind("Blue Sky") == context.company_behind(f"Blue{space}Sky")


def test_aliases_are_checked_in_verification():
    placeholders = PlaceholderMap()
    placeholders.placeholder_for(
        DetectedEntity(0, 12, EntityType.PERSON, 0.9, text="Кравцов Олег", aliases=("Кравцов",))
    )
    assert "кравцов" in placeholders.known_values()
