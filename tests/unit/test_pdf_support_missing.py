"""PyMuPDF is the optional ``pdf`` extra: without it a PDF must fail cleanly.

These tests run with and without PyMuPDF installed: the ``no_pymupdf`` fixture
(tests/conftest.py) simulates its absence.
"""

from __future__ import annotations

import docx_builder as fx
import pytest
from fake_ner import FakeNerProvider
from src.anonymization.service import AnonymizationService
from src.domain.errors import (
    USER_MESSAGES,
    AnonymizerError,
    ErrorCode,
    PdfSupportNotInstalledError,
    user_message,
)
from src.domain.formats import SourceFormat

# Enough for format detection (``%PDF-``); never parsed because support is absent.
FAKE_PDF = b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"


def test_the_error_has_its_own_code_and_a_russian_user_message():
    error = PdfSupportNotInstalledError(detail="pymupdf")
    assert isinstance(error, AnonymizerError)
    assert error.code == ErrorCode.PDF_SUPPORT_NOT_INSTALLED == "PDF_SUPPORT_NOT_INSTALLED"
    assert ErrorCode.PDF_SUPPORT_NOT_INSTALLED in USER_MESSAGES
    message = user_message(error.code)
    assert "PDF" in message and "PyMuPDF" in message
    assert message != user_message(ErrorCode.INTERNAL_ERROR)


def test_process_pdf_raises_a_clean_error_without_pymupdf(settings, no_pymupdf):
    service = AnonymizationService(settings, ner_provider=FakeNerProvider())
    with pytest.raises(PdfSupportNotInstalledError) as raised:
        service.process_pdf(FAKE_PDF)
    assert raised.value.code == ErrorCode.PDF_SUPPORT_NOT_INSTALLED


def test_process_document_routes_a_pdf_to_the_same_error(settings, no_pymupdf):
    service = AnonymizationService(settings, ner_provider=FakeNerProvider())
    with pytest.raises(PdfSupportNotInstalledError):
        service.process_document(FAKE_PDF)


def test_docx_still_works_without_pymupdf(settings, no_pymupdf):
    person = "Иванов Иван Петрович"
    service = AnonymizationService(settings, ner_provider=FakeNerProvider({person: "PERSON"}))
    source_format, result = service.process_document(
        fx.simple_document([f"Директор {person} подписал акт."])
    )
    assert source_format is SourceFormat.DOCX
    assert result.verified
    assert person not in "\n".join(fx.extract_all_part_texts(result.content).values())


def test_the_service_retries_the_import_after_a_failed_attempt(settings, no_pymupdf):
    service = AnonymizationService(settings, ner_provider=FakeNerProvider())
    for _ in range(2):
        with pytest.raises(PdfSupportNotInstalledError):
            service.process_pdf(FAKE_PDF)
