"""Legacy ``.doc``: converted by LibreOffice, then through the DOCX pipeline.

These tests need a real ``soffice``. They skip on a bare developer machine and
**run for real in the container**, which is where this project's test results
are taken from.
"""

from __future__ import annotations

import os

import pytest

import doc_builder as dfx
from fake_ner import FakeNerProvider
from src.anonymization.service import AnonymizationService
from src.domain.errors import DocConversionError
from src.domain.formats import SourceFormat

pytestmark = pytest.mark.skipif(
    not dfx.libreoffice_available(), reason="LibreOffice (soffice) is not installed"
)

PERSON = "Иванов Иван Петрович"


@pytest.fixture(scope="module")
def doc_bytes() -> bytes:
    return dfx.make_doc([f"Директор {PERSON} подписал договор.", "ИНН 7707083893."])


def _service(settings, **overrides) -> AnonymizationService:
    return AnonymizationService(
        settings.model_copy(update=overrides),
        ner_provider=FakeNerProvider({PERSON: "PERSON"}),
    )


def test_a_doc_is_converted_and_anonymized(settings, doc_bytes):
    source_format, result = _service(settings).process_document(doc_bytes)

    assert source_format is SourceFormat.DOC
    assert result.verified
    # The user always gets OOXML back, never a .doc.
    assert result.content.startswith(b"PK")
    assert PERSON.encode("utf-8") not in result.content
    assert b"7707083893" not in result.content


def test_conversion_leaves_nothing_behind_on_success(settings, doc_bytes):
    before = set(os.listdir(settings.tmp_root))
    _service(settings).process_document(doc_bytes)
    after = set(os.listdir(settings.tmp_root))
    assert after == before
    assert not [name for name in after if name.startswith("doc-")]


def test_conversion_leaves_nothing_behind_on_failure(settings):
    """A timeout of zero forces the failure path; cleanup must still happen."""
    service = _service(settings, libreoffice_timeout_seconds=0)
    before = set(os.listdir(settings.tmp_root))
    with pytest.raises(DocConversionError):
        service.process_doc(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 4096)
    after = set(os.listdir(settings.tmp_root))
    assert after == before


def test_a_garbage_ole2_payload_never_reaches_the_user_as_itself(settings):
    """Documents the *measured* behaviour, which is not what one might assume.

    OLE2 also covers ``.xls``/``.ppt`` and plain garbage. LibreOffice's Word
    97 import filter is tolerant rather than strict: instead of failing, it
    silently produces an essentially empty ``.docx``. That is acceptable
    (nonsense in, nonsense out) *provided* the raw input never comes back and
    the result still goes through the full pipeline, including verification -
    which is exactly what is asserted here. Whichever way it goes, no unchecked
    bytes reach the user.
    """
    blob = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + os.urandom(2048)
    try:
        result = _service(settings).process_doc(blob)
    except DocConversionError:
        return
    assert result.verified
    assert result.content.startswith(b"PK")
    assert blob[8:] not in result.content


def test_missing_soffice_is_a_clean_error_not_a_traceback(settings):
    service = _service(settings, libreoffice_binary="soffice-does-not-exist")
    with pytest.raises(DocConversionError) as excinfo:
        service.process_doc(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 512)
    assert excinfo.value.detail == "soffice_missing"
