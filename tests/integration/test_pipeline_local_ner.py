"""Whole pipeline driven by the real (offline) natasha NER provider."""

from __future__ import annotations

import pytest

pytest.importorskip("natasha")

import docx_builder as fx  # noqa: E402
from src.anonymization.ner.base import build_ner_provider  # noqa: E402
from src.anonymization.service import AnonymizationService  # noqa: E402

PERSON = "Иванов Иван Петрович"
ORG = "ООО «Ромашка»"
INN = "7707083893"


@pytest.fixture(scope="module")
def provider():
    instance = build_ner_provider("local", "")
    instance.warmup()
    return instance


def test_real_ner_pipeline(settings, provider):
    source = fx.simple_document(
        [
            f"Договор заключён между {ORG} и гражданином {PERSON}.",
            f"ИНН организации {INN}.",
            f"Со стороны заказчика выступает {PERSON}.",
        ]
    )
    service = AnonymizationService(settings, ner_provider=provider)
    result = service.process(source)
    text = "\n".join(fx.extract_all_part_texts(result.content).values())
    assert PERSON not in text
    assert INN not in text
    assert "Ромашка" not in text
    assert "[PERSON_1]" in text and "[ORGANIZATION_1]" in text and "[INN_1]" in text


CONTRACT = [
    "ДОГОВОР ПОСТАВКИ № 45/2024",
    "г. Москва, 14 сентября 2026 года",
    "Общество с ограниченной ответственностью «Ромашка», ИНН 7707083893, "
    "КПП 773601001, ОГРН 1027700132195, в лице генерального директора "
    "Иванова Ивана Петровича, действующего на основании Устава.",
    "Реквизиты: р/с 40702810900000012344 в АО «Банк Василёк», БИК 044525225, "
    "к/с 30101810400000000225.",
    "Контакты: i.ivanov@romashka.ru, +7 (495) 123-45-67, https://romashka.ru",
    "Паспорт 4509 123456, СНИЛС 112-233-445 95.",
]

CONTRACT_LITERALS = [
    "Иванов", "Иванова", "Ромашка", "7707083893", "1027700132195",
    "40702810900000012344", "30101810400000000225", "i.ivanov@romashka.ru",
    "4509 123456", "112-233-445 95",
]


def test_realistic_contract_is_not_rejected_by_verification(settings, provider):
    """Regression: NER is not stable under substitution.

    Re-running NER over the *rewritten* text made natasha tag
    "ДОГОВОР ПОСТАВКИ № [CONTRACT_NUMBER_1]" as an ORGANIZATION (it does not tag
    the original heading), so the fail-closed verification rejected an entirely
    ordinary contract. Verification must assert replacement integrity instead.
    """
    service = AnonymizationService(settings, ner_provider=provider)
    result = service.process(fx.simple_document(CONTRACT))
    parts = fx.extract_all_part_texts(result.content)
    for name, content in parts.items():
        for literal in CONTRACT_LITERALS:
            assert literal not in content, f"{literal} leaked into {name}"
    body = parts["word/document.xml"]
    assert "ДОГОВОР ПОСТАВКИ" in body  # the heading itself is not destroyed
    assert result.entity_count >= 10


REALISTIC_DOCUMENTS = {
    "act": [
        "АКТ приёма-передачи выполненных работ",
        "Исполнитель: ИП Петров Сергей Николаевич, ОГРНИП 321770000012340.",
        "Заказчик: АО «Василёк», КПП 773601001.",
    ],
    "letter": [
        "Уважаемый Иван Петрович!",
        "Направляем Вам документы по договору № 12/АБ-2024.",
        "С уважением, Сидорова Анна Владимировна, тел. +7 (495) 123-45-67.",
    ],
    "invoice": [
        "СЧЁТ НА ОПЛАТУ № 777 от 01.03.2026",
        "Получатель: ООО «Ромашка», р/с 40702810900000012344, БИК 044525225.",
    ],
    "power_of_attorney": [
        "ДОВЕРЕННОСТЬ",
        "Я, Иванов Иван Петрович, паспорт 4509 123456, СНИЛС 112-233-445 95,",
        "проживающий по адресу: г. Москва, ул. Ленина, д. 5, кв. 10,",
        "уполномочиваю Петрова Сергея Николаевича представлять мои интересы.",
    ],
    "no_pii": [
        "Настоящий документ не содержит персональных данных.",
        "Раздел 1. Общие положения.",
    ],
}


@pytest.mark.parametrize("name", sorted(REALISTIC_DOCUMENTS))
def test_ordinary_documents_are_never_rejected(settings, provider, name):
    """Fail-closed must not mean "fails on everything real"."""
    service = AnonymizationService(settings, ner_provider=provider)
    result = service.process(fx.simple_document(REALISTIC_DOCUMENTS[name]))
    assert result.content


def test_comment_bearing_document_is_processed(settings, provider):
    service = AnonymizationService(settings, ner_provider=provider)
    source = fx.document_with_comment("Договор с ООО «Ромашка».", "Уточнить у Иванова И. И.")
    result = service.process(source)
    text = "\n".join(fx.extract_all_part_texts(result.content).values())
    assert "Ромашка" not in text
    assert "Иванов" not in text
