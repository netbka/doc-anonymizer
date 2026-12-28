"""End-to-end privacy regression over the whole zip, plus fail-closed checks."""

from __future__ import annotations

import io
import logging
import os
import zipfile

import pytest

import docx_builder as fx
from fake_ner import FakeNerProvider
from src.domain.errors import VerificationFailedError

PERSON = "Иванов Иван Петрович"
ORG = "ООО «Ромашка»"
SECRETS = {
    "person": PERSON,
    "org": ORG,
    "inn": "7707083893",
    "kpp": "773601001",
    "ogrn": "1027700132195",
    "snils": "112-233-445 95",
    "passport": "4509 123456",
    "account": "40702810900000012344",
    "bik": "044525225",
    "corr": "30101810400000000225",
    "email": "i.ivanov@romashka.ru",
    "phone": "+7 (495) 123-45-67",
    "address": "г. Москва, ул. Ленина, д. 5, кв. 10",
    "date": "14 сентября 2026 года",
    "url": "https://romashka.ru",
    "ip": "10.1.2.3",
}

BODY = [
    f"Договор № 45/2024 от {SECRETS['date']}.",
    f"{ORG}, ИНН {SECRETS['inn']}, КПП {SECRETS['kpp']}, ОГРН {SECRETS['ogrn']}.",
    f"Адрес: {SECRETS['address']}. Сайт {SECRETS['url']}, сервер {SECRETS['ip']}.",
    f"Директор {PERSON}, паспорт {SECRETS['passport']}, СНИЛС {SECRETS['snils']}.",
    f"Почта {SECRETS['email']}, телефон {SECRETS['phone']}.",
    f"БИК {SECRETS['bik']}, р/с {SECRETS['account']}, к/с {SECRETS['corr']}.",
]


def _ner() -> FakeNerProvider:
    return FakeNerProvider({PERSON: "PERSON", ORG: "ORGANIZATION"})


@pytest.fixture
def rich_document() -> bytes:
    return fx.document_with_header_footer(
        body="\n".join(BODY),
        header=f"{ORG}, ИНН {SECRETS['inn']}",
        footer=f"{PERSON}, {SECRETS['email']}",
    )


def test_no_source_pii_remains_in_any_zip_part(service_factory, rich_document):
    result = service_factory(ner=_ner()).process(rich_document)
    parts = fx.extract_all_part_texts(result.content)
    for name, content in parts.items():
        for label, literal in SECRETS.items():
            assert literal not in content, f"{label} leaked into {name}"


def test_placeholders_are_present(service_factory, rich_document):
    result = service_factory(ner=_ner()).process(rich_document)
    text = "\n".join(fx.extract_all_part_texts(result.content).values())
    for placeholder in ("[PERSON_1]", "[ORGANIZATION_1]", "[INN_1]", "[EMAIL_1]"):
        assert placeholder in text
    assert result.entity_count > 10


def test_result_is_a_valid_openable_docx(service_factory, rich_document):
    from docx import Document

    result = service_factory(ner=_ner()).process(rich_document)
    document = Document(io.BytesIO(result.content))
    assert len(document.paragraphs) > 0


def test_verification_fails_closed(service_factory, rich_document, monkeypatch):
    """With send_unverified_with_warning=False, a silent non-replacement blocks the file."""
    service = service_factory(ner=_ner(), send_unverified_with_warning=False)
    from src.docx import rewriter as rewriter_module

    monkeypatch.setattr(
        rewriter_module.ParagraphTextMap, "apply", lambda self, replacements: 0
    )
    with pytest.raises(VerificationFailedError):
        service.process(rich_document)


def test_unverified_result_is_sent_marked_by_default(service_factory, rich_document, monkeypatch):
    """The default: send anyway, but mark the result as unverified."""
    service = service_factory(ner=_ner())
    from src.docx import rewriter as rewriter_module

    monkeypatch.setattr(
        rewriter_module.ParagraphTextMap, "apply", lambda self, replacements: 0
    )
    result = service.process(rich_document)
    assert result.verified is False


def test_logs_never_contain_source_pii(service_factory, rich_document, caplog):
    import src.logging_config as logging_config

    logger = logging.getLogger("anonymizer.job")
    with caplog.at_level(logging.DEBUG):
        result = service_factory(ner=_ner()).process(rich_document)
        logging_config.job_log(
            logger,
            logging.INFO,
            "job",
            job="abcdef12",
            status="success",
            size=len(rich_document),
            entities=result.entity_count,
            entity_types=sorted(result.entity_types),
        )
    blob = "\n".join(record.getMessage() for record in caplog.records)
    for literal in SECRETS.values():
        assert literal not in blob


def test_nothing_is_written_to_the_tmp_root(service_factory, rich_document, settings):
    before = set(os.listdir(settings.tmp_root))
    service_factory(ner=_ner()).process(rich_document)
    after = set(os.listdir(settings.tmp_root))
    assert before == after


def test_placeholder_map_is_not_retained(service_factory, rich_document):
    service = service_factory(ner=_ner())
    service.process(rich_document)
    # the map is created per call and cleared in a finally block; nothing on the
    # service instance may hold detected values
    for attribute in vars(service).values():
        assert PERSON not in repr(attribute)


@pytest.fixture
def field_code_document() -> bytes:
    return fx.document_with_field_codes_and_hyperlink(
        body=f"Директор {PERSON}.",
        instruction=f"mailto:{SECRETS['email']}",
        merge_field=f"ИНН_{SECRETS['inn']}",
        target=f"mailto:{SECRETS['email']}",
    )


def test_field_codes_and_hyperlink_targets_are_anonymised(
    service_factory, field_code_document
):
    """PII in w:instrText and in external .rels Targets must not survive."""
    result = service_factory(ner=_ner()).process(field_code_document)
    parts = fx.extract_all_part_texts(result.content)
    for name, content in parts.items():
        for label in ("email", "inn", "person"):
            assert SECRETS[label] not in content, f"{label} leaked into {name}"
    rels = parts["word/_rels/document.xml.rels"]
    assert "[EMAIL_1]" in rels
    assert 'TargetMode="External"' in rels  # the link itself is not destroyed
    assert "[INN_1]" in parts["word/document.xml"]


def test_field_instruction_switches_are_left_alone(service_factory):
    """Field switches are machine syntax; NER must not be run over them."""
    source = fx.document_with_field_codes_and_hyperlink(
        body="Обычный текст.",
        instruction="https://example.org/doc",
        merge_field=r"Фамилия \* MERGEFORMAT",
        target="https://example.org/doc",
    )
    result = service_factory(ner=_ner()).process(source)
    document_xml = fx.extract_all_part_texts(result.content)["word/document.xml"]
    assert "MERGEFORMAT" in document_xml
    assert "MERGEFIELD" in document_xml


def test_uncompressed_size_limit_is_enforced(service_factory):
    source = fx.zip_bomb_docx(entry_size=8 * 1024 * 1024)
    from src.domain.errors import InvalidDocxError

    with pytest.raises(InvalidDocxError):
        service_factory(ner=_ner(), max_docx_uncompressed_mb=1).process(source)


def test_entry_count_limit_is_enforced(service_factory):
    base = fx.simple_document(["ok"])
    archive = zipfile.ZipFile(io.BytesIO(base))
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as out:
        for info in archive.infolist():
            out.writestr(info.filename, archive.read(info.filename))
        for index in range(50):
            out.writestr(f"word/extra{index}.xml", b"<a/>")
    from src.domain.errors import InvalidDocxError

    with pytest.raises(InvalidDocxError):
        service_factory(ner=_ner(), max_docx_entries=10).process(buffer.getvalue())
