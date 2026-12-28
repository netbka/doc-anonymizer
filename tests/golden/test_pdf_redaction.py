"""Golden tests for the PDF path: real PDFs in, really-redacted PDFs out."""

from __future__ import annotations

import pytest

pytest.importorskip("pymupdf", reason="PyMuPDF (the optional pdf extra) is not installed")

import pdf_builder as pfx  # noqa: E402
from fake_ner import FakeNerProvider
from src.anonymization.service import AnonymizationService
from src.domain.errors import (
    EncryptedPdfError,
    InvalidPdfError,
    ScannedPdfError,
    VerificationFailedError,
)

PERSON = "Ivanov Ivan"
OTHER = "Petrova Anna"


@pytest.fixture
def pdf_service(settings):
    def factory(vocabulary=None, **overrides):
        local = settings.model_copy(update=overrides)
        return AnonymizationService(
            local, ner_provider=FakeNerProvider(vocabulary or {PERSON: "PERSON"})
        )

    return factory


def test_person_on_a_single_page_is_removed(pdf_service):
    source = pfx.simple_pdf([[f"Director {PERSON} signed the contract."]])
    result = pdf_service().process_pdf(source)

    assert result.verified
    assert result.entity_count >= 1
    assert "PERSON" in result.entity_types
    assert PERSON not in pfx.extracted_text(result.content)
    # Surrounding text is kept: this is redaction, not deletion of the page.
    assert "contract" in pfx.extracted_text(result.content)


def test_redacted_text_is_gone_from_the_raw_bytes_not_just_hidden(pdf_service):
    source = pfx.simple_pdf([[f"Contact {PERSON} today."]])
    result = pdf_service().process_pdf(source)
    # The whole point of add_redact_annot + apply_redactions + garbage=4: the
    # glyphs are removed from the file, not covered by an opaque rectangle.
    assert b"Ivanov" not in result.content
    assert b"Ivan" not in result.content


def test_the_same_person_is_removed_from_every_page(pdf_service):
    source = pfx.simple_pdf(
        [
            [f"Page one mentions {PERSON}."],
            ["An unrelated middle page."],
            [f"Page three mentions {PERSON} again."],
        ]
    )
    result = pdf_service().process_pdf(source)
    text = pfx.extracted_text(result.content)
    assert result.verified
    assert PERSON not in text
    assert pfx.page_count(result.content) == 3
    assert "unrelated" in text


def test_a_value_found_once_is_swept_from_pages_that_missed_it(pdf_service):
    """The PDF equivalent of the DOCX residual-literal sweep.

    The NER double only claims the surface inside a sentence shape it knows;
    the bare repeat on page two is never *detected* there. It must still be
    redacted, because the value is already known to the job.
    """
    source = pfx.simple_pdf(
        [
            [f"Director {PERSON} signed the contract."],
            [f"{PERSON}"],
        ]
    )
    result = pdf_service().process_pdf(source)
    assert PERSON not in pfx.extracted_text(result.content)


def test_structured_identifiers_are_redacted_without_any_ner(pdf_service):
    source = pfx.simple_pdf([["Write to sales.dept@example.com for details."]])
    result = pdf_service({}).process_pdf(source)
    text = pfx.extracted_text(result.content)
    assert "sales.dept@example.com" not in text
    assert b"sales.dept@example.com" not in result.content


@pytest.mark.skipif(
    pfx.cyrillic_font_path() is None, reason="no Cyrillic-capable TTF available"
)
def test_russian_text_is_redacted(pdf_service):
    person = "Иванов Иван Петрович"
    source = pfx.cyrillic_pdf(
        [
            [f"Директор {person} подписал договор.", "ИНН 7707083893"],
            [person],
        ]
    )
    result = pdf_service({person: "PERSON"}).process_pdf(source)
    text = pfx.extracted_text(result.content)
    assert result.verified
    assert person not in text
    assert "7707083893" not in text
    assert "договор" in text


def test_a_page_longer_than_the_ner_call_cap_is_chunked_not_truncated(
    pdf_service, monkeypatch
):
    """A long page is split, and detections past the first chunk still land.

    The cap is lowered instead of writing a 4000-character page, because a PDF
    page is a fixed rectangle: text past its bottom edge is simply not drawn,
    so a genuinely oversized page cannot be built this way. What matters is the
    wiring - that ``_detect_page`` splits, offsets the spans back, and redacts
    a value that only appears in a later chunk.
    """
    from src.pdf import redactor as redactor_module

    calls: list[int] = []
    original = redactor_module.split_into_chunks

    def counting_split(text, max_chars):
        chunks = original(text, max_chars)
        calls.append(len(chunks))
        return chunks

    monkeypatch.setattr(redactor_module, "MAX_CHARS_PER_CALL", 120)
    monkeypatch.setattr(redactor_module, "split_into_chunks", counting_split)

    filler = ["The quick brown fox jumps over the lazy dog."] * 6
    source = pfx.simple_pdf([[*filler, f"Finally, {PERSON} approved it."]])

    result = pdf_service().process_pdf(source)
    assert calls and calls[0] > 1, "the page was not actually split"
    assert result.verified
    # PERSON sits in the last chunk: a wrong offset shift would leave it intact.
    assert PERSON not in pfx.extracted_text(result.content)
    assert "quick brown fox" in pfx.extracted_text(result.content)


def test_encrypted_pdf_is_rejected_and_never_guessed(pdf_service):
    with pytest.raises(EncryptedPdfError):
        pdf_service().process_pdf(pfx.encrypted_pdf())


def test_image_only_pdf_is_rejected_in_strict_mode(pdf_service):
    with pytest.raises(ScannedPdfError):
        pdf_service().process_pdf(pfx.image_only_pdf())


def test_image_only_pdf_passes_when_strict_mode_is_off(pdf_service):
    result = pdf_service(strict_mode=False).process_pdf(pfx.image_only_pdf())
    assert result.verified


def test_pdf_with_a_form_field_is_rejected_in_strict_mode(pdf_service):
    # A form field's value is invisible to get_text(): neither the redaction
    # pass nor the verification re-scan would ever see PII placed there.
    from src.domain.errors import UnsupportedPdfFeatureError

    with pytest.raises(UnsupportedPdfFeatureError):
        pdf_service().process_pdf(pfx.form_pdf())


def test_pdf_with_an_embedded_file_is_rejected_in_strict_mode(pdf_service):
    from src.domain.errors import UnsupportedPdfFeatureError

    with pytest.raises(UnsupportedPdfFeatureError):
        pdf_service().process_pdf(pfx.embedded_file_pdf())


def test_page_limit_is_enforced_before_heavy_work(pdf_service):
    source = pfx.simple_pdf([["a"], ["b"], ["c"]])
    with pytest.raises(InvalidPdfError):
        pdf_service(max_pdf_pages=2).process_pdf(source)


def test_garbage_bytes_are_rejected(pdf_service):
    with pytest.raises(InvalidPdfError):
        pdf_service().process_pdf(b"%PDF-1.4\nnot really a pdf at all")


def test_metadata_is_sanitized(pdf_service):
    from src.pdf._fitz import fitz

    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), "Nothing to see", fontname="helv", fontsize=12)
    document.set_metadata({"author": "Ivanov Ivan", "title": "Case 42", "producer": "Acme"})
    source = document.tobytes()
    document.close()

    result = pdf_service().process_pdf(source)
    out = fitz.open(stream=result.content, filetype="pdf")
    try:
        meta = out.metadata or {}
    finally:
        out.close()
    assert not meta.get("author")
    assert not meta.get("title")
    assert b"Ivanov Ivan" not in result.content


def test_strict_verification_failure_is_fail_closed(pdf_service, monkeypatch):
    """With send_unverified_with_warning=False, an unverifiable result is never sent."""
    from src.pdf.redactor import PdfRedactor

    monkeypatch.setattr(PdfRedactor, "_serialize", lambda self, doc: _unredacted())
    service = pdf_service(send_unverified_with_warning=False)
    with pytest.raises(VerificationFailedError):
        service.process_pdf(pfx.simple_pdf([[f"Director {PERSON} signed."]]))


def test_unverified_result_is_sent_marked_by_default(pdf_service, monkeypatch):
    """The default: send anyway, but the caller must see result.verified is False."""
    from src.pdf.redactor import PdfRedactor

    monkeypatch.setattr(PdfRedactor, "_serialize", lambda self, doc: _unredacted())
    service = pdf_service()
    result = service.process_pdf(pfx.simple_pdf([[f"Director {PERSON} signed."]]))
    assert result.verified is False


def _unredacted() -> bytes:
    return pfx.simple_pdf([[f"Director {PERSON} signed."]])
