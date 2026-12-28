"""Ordinary words stay, identities go - on whole contracts with the real models.

The bot used to black out "Claim", "Losses", "loan" or "Person" hundreds of times
in an English contract, because one mistaken NER hit was swept document-wide.
"""

from __future__ import annotations

import re
import textwrap

import pytest

pytest.importorskip("natasha")
pytest.importorskip("spacy")

import docx_builder as fx  # noqa: E402
from contracts import SAMPLES  # noqa: E402
from src.anonymization.ner.base import build_ner_provider  # noqa: E402
from src.anonymization.service import AnonymizationService  # noqa: E402


@pytest.fixture(scope="module")
def provider():
    instance = build_ner_provider("local_multilingual", "")
    instance.warmup()
    return instance


@pytest.fixture
def service(settings, provider):
    return AnonymizationService(settings, ner_provider=provider)


def survives(value: str, text: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(value)}(?!\w)", text) is not None


@pytest.mark.parametrize("sample", SAMPLES, ids=lambda s: s.name)
def test_contract_keeps_its_language_and_loses_its_identities(service, sample):
    result = service.process(fx.simple_document(sample.paragraphs))
    text = "\n".join(fx.extract_all_part_texts(result.content).values())

    assert result.verified
    assert [v for v in sample.hide if survives(v, text)] == []
    assert [v for v in sample.keep if v not in text] == []


def test_one_person_keeps_one_placeholder_in_every_case_form(service):
    result = service.process(
        fx.simple_document(
            [
                "Доверенность выдана Кравцову Олегу Дмитриевичу.",
                "Кравцов обязан представить отчет. Подпись Кравцова удостоверяется печатью.",
                "Кравцов Олег Дмитриевич",
            ]
        )
    )
    text = "\n".join(fx.extract_all_part_texts(result.content).values())
    assert set(re.findall(r"\[PERSON_\d+\]", text)) == {"[PERSON_1]"}
    assert text.count("[PERSON_1]") == 4


@pytest.mark.parametrize("sample", SAMPLES, ids=lambda s: s.name)
def test_wrapped_pdf_keeps_its_language_and_loses_its_identities(service, sample):
    pytest.importorskip("pymupdf")
    import pdf_builder as pfx
    if pfx.cyrillic_font_path() is None:
        pytest.skip("no Cyrillic font")
    lines = []
    for paragraph in sample.paragraphs:
        lines.extend(textwrap.wrap(paragraph.replace("\t", "   "), 70))
    pages = [lines[i : i + 34] for i in range(0, len(lines), 34)]
    result = service.process_pdf(pfx.cyrillic_pdf(pages))
    # The font hands its hyphen back as a soft one.
    text = " ".join(pfx.extracted_text(result.content).replace("\u00ad", "-").split())

    assert result.verified
    assert [v for v in sample.hide if survives(v, text)] == []
    # A whole PDF word goes with the name inside it, so only the sentences that
    # never touch a name are compared.
    kept = [v for v in sample.keep if "“" not in v and "«" not in v]
    assert [v for v in kept if v not in text] == []
