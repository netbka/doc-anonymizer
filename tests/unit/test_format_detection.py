"""Format is decided by content, never by the name the sender chose."""

from __future__ import annotations

import pytest

import docx_builder as fx
from src.docx.validator import check_filename
from src.domain.errors import UnsupportedFileError
from src.domain.formats import SourceFormat, detect_format

OLE2 = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64


def test_docx_bytes_are_detected_regardless_of_name():
    assert detect_format(fx.simple_document(["ok"])) is SourceFormat.DOCX


def test_ole2_is_detected_as_doc():
    assert detect_format(OLE2) is SourceFormat.DOC


def test_pdf_magic_is_detected():
    assert detect_format(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n") is SourceFormat.PDF


def test_a_doc_renamed_to_docx_still_routes_to_the_doc_pipeline():
    # The filename says docx; the bytes say OLE2. The bytes win.
    check_filename("quarterly-report.docx")
    assert detect_format(OLE2) is SourceFormat.DOC


@pytest.mark.parametrize("payload", [b"", b"GIF89a....", b"\x00\x01\x02\x03", b"{}"])
def test_unknown_payloads_are_rejected(payload):
    with pytest.raises(UnsupportedFileError):
        detect_format(payload)


@pytest.mark.parametrize("name", ["a.docx", "a.doc", "a.pdf", "A.PDF", "x.DOCX"])
def test_supported_extensions_pass_the_cheap_precheck(name):
    check_filename(name)


@pytest.mark.parametrize("name", ["a.docm", "a.rtf", "a.png", "a.xlsx", "noext", ""])
def test_unsupported_extensions_are_rejected_early(name):
    with pytest.raises(UnsupportedFileError):
        check_filename(name)


def test_output_extension_mapping():
    assert SourceFormat.DOCX.output_extension == ".docx"
    # A .doc is always returned as a .docx - there is no reliable binary writer.
    assert SourceFormat.DOC.output_extension == ".docx"
    assert SourceFormat.PDF.output_extension == ".pdf"
