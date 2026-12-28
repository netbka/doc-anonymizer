"""Content that lives outside the visible text must not survive either.

DOCX: image alt text / titles and ``w:fldSimple`` field instructions.
PDF: annotations (sticky notes), links and bookmarks.
Every case checks the *decompressed* package / the raw PDF bytes, not only the
extracted text, and that the fail-closed verification covers the channel.
"""

from __future__ import annotations

import re
import zlib

import docx_builder as fx
import pytest
from fake_ner import FakeNerProvider
from src.anonymization.service import AnonymizationService
from src.domain.errors import VerificationFailedError

PERSON = "Кузнецова Ольга Дмитриевна"
INN = "7707083893"
EMAIL = "o.kuznetsova@example.com"
PHONE = "+7 (495) 765-43-21"


def everything(data: bytes) -> str:
    return "\n".join(fx.extract_all_part_texts(data).values())


def make_service(settings, **overrides) -> AnonymizationService:
    return AnonymizationService(
        settings.model_copy(update=overrides),
        ner_provider=FakeNerProvider({PERSON: "PERSON"}),
    )


# -- DOCX alt text ---------------------------------------------------------------
ALT_DESCR = f"Паспорт {PERSON}, ИНН {INN}"


@pytest.mark.parametrize("sanitize", [True, False])
def test_image_alt_text_is_cleared_or_anonymized(settings, sanitize):
    source = fx.document_with_alt_text("Фото приложено.", ALT_DESCR, EMAIL)
    assert EMAIL in everything(source) and INN in everything(source)  # the fixture is real

    result = make_service(settings, sanitize_metadata=sanitize).process(source)

    text = everything(result.content)
    assert result.verified
    for value in (INN, EMAIL, "Кузнецов", "Ольга"):
        assert value not in text
    if sanitize:
        assert 'descr=""' in text and 'title=""' in text
    else:
        assert "[INN_" in text or "[PERSON_" in text


def test_surviving_alt_text_is_caught_by_verification(settings):
    """If a value the detector claimed is still in an alt attribute, verification fails."""
    service = make_service(settings, sanitize_metadata=False, send_unverified_with_warning=False)
    leaky = fx.document_with_alt_text("Фото.", "ничего", "ничего")
    result = service.process(leaky)
    # Re-inject the INN into the *output* alt text, then re-run the verification.
    tampered = fx._mutate_document_xml(  # noqa: SLF001
        result.content, lambda xml: xml.replace('descr="ничего"', f'descr="ИНН {INN}"')
    )
    with pytest.raises(VerificationFailedError):
        service._verify(tampered, set())  # noqa: SLF001


def test_exact_alias_in_hidden_fields_is_checked_case_sensitively(settings):
    service = make_service(settings, sanitize_metadata=False)
    for value in ("ICE", "ice"):
        files = [
            fx.document_with_simple_field("Contract", f'MERGEFIELD "{value}"'),
            service.process(fx.document_with_alt_text("Contract", value, "label")).content,
        ]
        for data in files:
            if value == "ICE":
                with pytest.raises(VerificationFailedError):
                    service._verify(data, set(), {"ICE"})
            else:
                service._verify(data, set(), {"ICE"})


def test_registration_number_in_a_field_is_redacted_and_verified(settings):
    service = make_service(settings)
    value = "77:01:0001234:567"
    source = fx.document_with_simple_field("Contract", f'MERGEFIELD "{value}"')
    with pytest.raises(VerificationFailedError):
        service._verify(source, set())
    result = service.process(source)
    assert result.verified
    assert value not in everything(result.content)


def test_defined_alias_is_also_redacted_in_a_field(settings):
    source = fx.document_with_simple_field(
        "“ICE” means “Ilmari Cargo Express LLP”.", 'MERGEFIELD "ICE"'
    )
    result = make_service(settings).process(source)
    assert result.verified
    assert "ICE" not in everything(result.content)


# -- DOCX fldSimple ----------------------------------------------------------------
@pytest.mark.parametrize(
    "instruction",
    [f'HYPERLINK "mailto:{EMAIL}"', f'MERGEFIELD "{PHONE}"'],
)
def test_fldsimple_instruction_is_anonymized(settings, instruction):
    source = fx.document_with_simple_field("Контакты ниже.", instruction)
    assert "w:instr=" in everything(source)

    result = make_service(settings).process(source)

    text = everything(result.content)
    assert result.verified
    assert EMAIL not in text and "765-43-21" not in text


def test_surviving_fldsimple_is_caught_by_verification(settings):
    service = make_service(settings, send_unverified_with_warning=False)
    clean = service.process(fx.document_with_simple_field("Контакты.", "PAGE")).content
    tampered = fx._mutate_document_xml(  # noqa: SLF001
        clean, lambda xml: xml.replace("w:instr='PAGE'", f"w:instr='MERGEFIELD {EMAIL}'")
    ) if "w:instr='PAGE'" in everything(clean) else None
    if tampered is None:  # the serializer may have switched the quote style
        tampered = fx._mutate_document_xml(  # noqa: SLF001
            clean, lambda xml: xml.replace('w:instr="PAGE"', f'w:instr="MERGEFIELD {EMAIL}"')
        )
    with pytest.raises(VerificationFailedError):
        service._verify(tampered, set())  # noqa: SLF001


# -- PDF annotations, links, bookmarks ---------------------------------------------
def _pdf_blobs(data: bytes) -> list[str]:
    blobs = [data.decode("latin-1")]
    for match in re.finditer(rb"stream\r?\n(.*?)endstream", data, re.S):
        try:
            blobs.append(zlib.decompress(match.group(1)).decode("latin-1"))
        except zlib.error:
            pass
    return blobs


def test_pdf_annotations_links_and_bookmarks_are_removed(settings):
    pymupdf = pytest.importorskip("pymupdf", reason="PyMuPDF (the optional pdf extra) is not installed")
    import pdf_builder as pfx

    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), "Quarterly report, see the note.", fontname="helv", fontsize=12)
    page.insert_text((72, 120), "Contact the office.", fontname="helv", fontsize=12)
    note = page.add_text_annot((400, 72), f"Reviewed by John Smith, john.smith@example.com, INN {INN}")
    note.set_info(title="John Smith")
    note.update()
    page.insert_link(
        {
            "kind": pymupdf.LINK_URI,
            "from": pymupdf.Rect(72, 108, 200, 124),
            "uri": "mailto:john.smith@example.com",
        }
    )
    document.set_toc([[1, "Report for John Smith", 1]])
    source = document.tobytes()
    document.close()
    assert b"john.smith@example.com" in source or any(
        "john.smith@example.com" in blob for blob in _pdf_blobs(source)
    )

    service = AnonymizationService(settings, ner_provider=FakeNerProvider({"John Smith": "PERSON"}))
    result = service.process_pdf(source)

    assert result.verified
    assert "Quarterly report" in pfx.extracted_text(result.content)  # the page text is kept
    for blob in _pdf_blobs(result.content):
        for value in ("john.smith@example.com", "John Smith", INN, "Smith"):
            assert value not in blob
    out = pymupdf.open(stream=result.content, filetype="pdf")
    try:
        assert not list(out[0].annots() or [])
        assert out[0].get_links() == []
        assert out.get_toc() == []
    finally:
        out.close()


def test_pdf_verification_rejects_a_leftover_annotation(settings):
    pymupdf = pytest.importorskip("pymupdf", reason="PyMuPDF (the optional pdf extra) is not installed")
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), "Plain text", fontname="helv", fontsize=12)
    page.add_text_annot((300, 72), "note")
    leftover = document.tobytes()
    document.close()

    service = AnonymizationService(settings, ner_provider=FakeNerProvider())
    from src.pdf.redactor import PdfRedactor

    redactor = PdfRedactor(settings, service._engine)  # noqa: SLF001
    with pytest.raises(VerificationFailedError):
        redactor._verify(leftover, set())  # noqa: SLF001


# -- DOCX bookmark names -------------------------------------------------------------
def test_bookmark_name_with_a_value_is_anonymized(settings):
    source = fx.document_with_bookmark("Закладка ниже.", f"b{INN}")
    assert f"b{INN}" in everything(source)

    result = make_service(settings).process(source)

    assert result.verified
    text = everything(result.content)
    assert INN not in text
    assert "w:bookmarkStart" in text  # the bookmark itself is kept


# -- PDF: soft hyphens inside a value --------------------------------------------------
class _FakePage:
    """Stands in for a PyMuPDF page: ``get_text("words")`` tuples only."""

    def __init__(self, words):
        self._words = words

    def get_text(self, kind):
        assert kind == "words"
        return self._words


def test_soft_hyphens_and_zero_width_characters_do_not_hide_a_value(settings):
    from src.anonymization.presidio_engine import DetectionEngine
    from src.pdf.text_map import build_page_map

    soft, zwsp = chr(0xAD), chr(0x200B)
    words = [
        (72, 72, 120, 84, "SNILS", 0, 0, 0),
        (124, 72, 160, 84, f"112-233{soft}-445", 0, 0, 1),
        (164, 72, 180, 84, f"95{zwsp}", 0, 0, 2),
    ]
    page_map = build_page_map(_FakePage(words))

    assert soft not in page_map.text and zwsp not in page_map.text
    hits = DetectionEngine(ner_provider=None).detect(page_map.text, use_ner=False)
    assert any(hit.entity_type == "SNILS" for hit in hits)
    # the boxes of the words that carry the value are returned for redaction
    assert len(page_map.rects_for(6, len(page_map.text))) == 2
