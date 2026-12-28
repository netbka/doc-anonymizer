"""Golden tests over real generated .docx files."""

from __future__ import annotations

import io
import zipfile

import pytest
from docx import Document

import docx_builder as fx
from fake_ner import FakeNerProvider
from src.domain.errors import (
    InvalidDocxError,
    UnsupportedDocxFeatureError,
    UnsupportedFileError,
)

PERSON_A = "Иванов Иван Петрович"
PERSON_B = "Петрова Мария Сергеевна"
ORG = "ООО «Ромашка»"
INN = "7707083893"


def ner(**extra) -> FakeNerProvider:
    vocabulary = {PERSON_A: "PERSON", PERSON_B: "PERSON", ORG: "ORGANIZATION"}
    vocabulary.update(extra)
    return FakeNerProvider(vocabulary)


def body_text(data: bytes) -> str:
    document = Document(io.BytesIO(data))
    parts = [p.text for p in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            parts.extend(cell.text for cell in row.cells)
    return "\n".join(parts)


def all_text(data: bytes) -> str:
    return "\n".join(fx.extract_all_part_texts(data).values())


# --------------------------------------------------------------------------
def test_single_run_person(service_factory):
    source = fx.simple_document([f"Директор {PERSON_A} подписал акт."])
    result = service_factory(ner=ner()).process(source)
    assert "[PERSON_1]" in body_text(result.content)
    assert PERSON_A not in all_text(result.content)


def test_person_split_across_runs(service_factory):
    source = fx.document_with_split_runs(["Ива", "нов Иван", " Петрович", " подписал"])
    result = service_factory(ner=ner()).process(source)
    assert "[PERSON_1]" in body_text(result.content)
    assert PERSON_A not in all_text(result.content)
    # every original run is still present
    document = Document(io.BytesIO(result.content))
    assert len(document.paragraphs[0].runs) == 4


def test_person_in_table_cell(service_factory):
    source = fx.document_with_table([["ФИО", "Должность"], [PERSON_A, "Директор"]])
    result = service_factory(ner=ner()).process(source)
    document = Document(io.BytesIO(result.content))
    table = document.tables[0]
    assert len(table.rows) == 2 and len(table.columns) == 2
    assert table.cell(1, 0).text == "[PERSON_1]"


def test_inn_in_header_and_org_in_footer(service_factory):
    source = fx.document_with_header_footer(
        body="Основной текст договора.", header=f"ИНН {INN}", footer=f"{ORG}, 2024"
    )
    result = service_factory(ner=ner()).process(source)
    text = all_text(result.content)
    assert INN not in text
    assert ORG not in text
    assert "[INN_1]" in text and "[ORGANIZATION_1]" in text


def test_repeated_person_gets_identical_placeholder(service_factory):
    source = fx.simple_document([f"{PERSON_A} и снова {PERSON_A}.", f"Опять {PERSON_A}."])
    result = service_factory(ner=ner()).process(source)
    text = body_text(result.content)
    assert text.count("[PERSON_1]") == 3
    assert "[PERSON_2]" not in text


def test_two_persons_get_distinct_placeholders(service_factory):
    source = fx.simple_document([f"{PERSON_A} и {PERSON_B} заключили договор."])
    result = service_factory(ner=ner()).process(source)
    text = body_text(result.content)
    assert "[PERSON_1]" in text and "[PERSON_2]" in text


class _PartialNerProvider(FakeNerProvider):
    """Only tags a surface in paragraphs containing ``visible_in``.

    Real NER is context-dependent: it can tag a name in one sentence and
    miss the exact same literal text elsewhere (different surrounding
    words, a heading, a table cell). This stub reproduces that gap on
    purpose so the residual-literal sweep (PartRewriter.
    sweep_residual_literals) has something real to catch.
    """

    def __init__(self, vocabulary: dict[str, str], visible_in: str) -> None:
        super().__init__(vocabulary)
        self._visible_in = visible_in

    def analyze(self, text):
        if self._visible_in not in text:
            return []
        return super().analyze(text)


def test_ner_gap_across_paragraphs_is_closed_by_residual_sweep(service_factory):
    """NER only tags PERSON_A in the first paragraph; it repeats, untagged, in the second."""
    source = fx.simple_document(
        [f"Директор {PERSON_A} подписал акт.", f"Также присутствовал {PERSON_A}."]
    )
    stub = _PartialNerProvider({PERSON_A: "PERSON"}, visible_in="подписал акт")
    result = service_factory(ner=stub).process(source)
    text = body_text(result.content)
    assert PERSON_A not in text
    assert text.count("[PERSON_1]") == 2


def test_image_survives_processing(service_factory):
    source = fx.document_with_image(f"Подписал {PERSON_A}.")
    result = service_factory(ner=ner()).process(source)
    names = zipfile.ZipFile(io.BytesIO(result.content)).namelist()
    assert any(n.startswith("word/media/") for n in names)
    assert "[PERSON_1]" in body_text(result.content)


def test_bold_italic_survives(service_factory):
    source = fx.document_with_formatting(PERSON_A)
    result = service_factory(ner=ner()).process(source)
    run = Document(io.BytesIO(result.content)).paragraphs[0].runs[0]
    assert run.bold and run.italic and run.underline
    assert run.text == "[PERSON_1]"


def test_textbox_content_is_processed(service_factory):
    source = fx.document_with_textbox("Основной текст.", PERSON_A)
    result = service_factory(ner=ner()).process(source)
    text = all_text(result.content)
    assert PERSON_A not in text
    assert "[PERSON_1]" in text


def test_metadata_is_cleared(service_factory):
    source = fx.document_with_metadata("Текст", creator=PERSON_A, company=ORG)
    result = service_factory(ner=ner()).process(source)
    parts = fx.extract_all_part_texts(result.content)
    assert PERSON_A not in parts["docProps/core.xml"]
    assert ORG not in parts.get("docProps/app.xml", "")


def test_tracked_changes_rejected_in_strict_mode(service_factory):
    source = fx.document_with_tracked_changes("Текст договора")
    with pytest.raises(UnsupportedDocxFeatureError):
        service_factory(ner=ner()).process(source)


def test_hidden_text_rejected_in_strict_mode(service_factory):
    source = fx.document_with_hidden_text("Текст", PERSON_A)
    with pytest.raises(UnsupportedDocxFeatureError):
        service_factory(ner=ner()).process(source)


def test_malformed_docx_rejected(service_factory):
    with pytest.raises(InvalidDocxError):
        service_factory(ner=ner()).process(b"not a docx at all")


def test_truncated_zip_rejected(service_factory):
    source = fx.simple_document(["Текст"])[:200]
    with pytest.raises(InvalidDocxError):
        service_factory(ner=ner()).process(source)


def test_zip_bomb_rejected(service_factory):
    source = fx.zip_bomb_docx()
    with pytest.raises(InvalidDocxError):
        service_factory(ner=ner()).process(source)


def test_zip_slip_rejected(service_factory):
    with pytest.raises(InvalidDocxError):
        service_factory(ner=ner()).process(fx.zip_slip_docx())


def test_macro_enabled_document_rejected(service_factory):
    source = fx.simple_document(["Текст"])
    archive = zipfile.ZipFile(io.BytesIO(source))
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as out:
        for info in archive.infolist():
            payload = archive.read(info.filename)
            if info.filename == "[Content_Types].xml":
                payload = payload.replace(
                    b"wordprocessingml.document.main+xml",
                    b"ms-word.document.macroEnabled.main+xml",
                )
            out.writestr(info.filename, payload)
        out.writestr("word/vbaProject.bin", b"MZ")
    with pytest.raises(UnsupportedFileError):
        service_factory(ner=ner()).process(buffer.getvalue())


def test_structure_is_preserved(service_factory):
    source = fx.document_with_table([["A", PERSON_A], ["B", PERSON_B]])
    keep = lambda names: [n for n in names if not n.lower().startswith("customxml/")]
    before = keep(zipfile.ZipFile(io.BytesIO(source)).namelist())
    result = service_factory(ner=ner()).process(source)
    after = keep(zipfile.ZipFile(io.BytesIO(result.content)).namelist())
    assert before == after


def test_custom_xml_parts_are_stripped(service_factory):
    source = fx.simple_document([f"Подписал {PERSON_A}."])
    assert any(
        n.lower().startswith("customxml/")
        for n in zipfile.ZipFile(io.BytesIO(source)).namelist()
    )
    result = service_factory(ner=ner()).process(source)
    names = zipfile.ZipFile(io.BytesIO(result.content)).namelist()
    assert not any(n.lower().startswith("customxml/") for n in names)
    # the produced package still opens as a valid Word document
    assert "[PERSON_1]" in body_text(result.content)
