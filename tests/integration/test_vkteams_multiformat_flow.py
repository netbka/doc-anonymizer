"""End-to-end VK Teams flow for the two new formats, over a mocked transport.

The DOCX equivalent lives in ``test_vkteams_flow.py``; this file checks that a
``.doc`` and a ``.pdf`` attachment reach :class:`JobProcessor`, take the right
pipeline, and come back with the right name, MIME type and content.
"""

from __future__ import annotations

import os

import httpx
import pytest

import doc_builder as dfx
try:
    import pdf_builder as pfx
except ImportError:  # PyMuPDF (the optional pdf extra) is not installed
    pfx = None
from fake_ner import FakeNerProvider
from src.anonymization.service import AnonymizationService
from src.domain.formats import SourceFormat
from src.integrations.vkteams.client import VkTeamsClient, _content_type_for
from src.integrations.vkteams.models import parse_events
from src.jobs.processor import JobProcessor, build_result_name

needs_pymupdf = pytest.mark.skipif(
    pfx is None, reason="PyMuPDF (the optional pdf extra) is not installed"
)

CHAT_ID = "team.chat@company.local"
FILE_ID = "FILEID123"
DOWNLOAD_URL = "https://files.teams.test.local/get/FILEID123"

PERSON_RU = "Иванов Иван Петрович"
PERSON_EN = "Ivanov Ivan"


def _events_payload() -> dict:
    return {
        "ok": True,
        "events": [
            {
                "eventId": 7,
                "type": "newMessage",
                "payload": {
                    "msgId": "msg-1",
                    "chat": {"chatId": CHAT_ID, "type": "private"},
                    "from": {"userId": "user-1"},
                    "text": "",
                    "parts": [
                        {"type": "file", "payload": {"fileId": FILE_ID, "type": "document"}}
                    ],
                },
            }
        ],
    }


class Recorder:
    def __init__(self, document: bytes, filename: str) -> None:
        self.document = document
        self.filename = filename
        self.sent_text: list[str] = []
        self.sent_file: bytes | None = None

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/files/getInfo"):
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "type": "document",
                    "size": len(self.document),
                    "filename": self.filename,
                    "url": DOWNLOAD_URL,
                },
            )
        if str(request.url) == DOWNLOAD_URL:
            return httpx.Response(200, content=self.document)
        if path.endswith("/messages/sendText"):
            self.sent_text.append(request.url.params["text"])
            return httpx.Response(200, json={"ok": True})
        if path.endswith("/messages/sendFile"):
            self.sent_file = request.content
            return httpx.Response(200, json={"ok": True, "fileId": "OUT1"})
        return httpx.Response(404, json={"ok": False})


async def _run(settings, document: bytes, filename: str, vocabulary: dict) -> Recorder:
    recorder = Recorder(document, filename)
    client = VkTeamsClient(settings, transport=httpx.MockTransport(recorder.handler))
    service = AnonymizationService(settings, ner_provider=FakeNerProvider(vocabulary))
    processor = JobProcessor(settings, client, service)
    await processor.handle(parse_events(_events_payload())[0])
    await client.aclose()
    return recorder


# -- PDF ---------------------------------------------------------------------
@needs_pymupdf
async def test_pdf_attachment_comes_back_as_a_redacted_pdf(settings):
    document = pfx.simple_pdf([[f"Director {PERSON_EN} signed the contract."]])
    recorder = await _run(settings, document, "scan.pdf", {PERSON_EN: "PERSON"})

    assert recorder.sent_text and recorder.sent_text[0] == "Обрабатываю документ..."
    body = recorder.sent_file
    assert body is not None
    assert b"anonymized_" in body and b".pdf" in body
    assert b"application/pdf" in body
    assert "Документ обезличен.".encode("utf-8") in body
    # The PII must not survive anywhere in the multipart payload.
    assert PERSON_EN.encode("utf-8") not in body
    # ... and the source bytes must not be echoed back untouched.
    assert document not in body


@needs_pymupdf
async def test_encrypted_pdf_is_reported_not_processed(settings):
    recorder = await _run(settings, pfx.encrypted_pdf(), "locked.pdf", {})
    assert recorder.sent_file is None
    assert any("паролем" in text for text in recorder.sent_text)


@needs_pymupdf
async def test_scanned_pdf_is_reported_not_processed(settings):
    recorder = await _run(settings, pfx.image_only_pdf(), "scan.pdf", {})
    assert recorder.sent_file is None
    assert any("скан" in text for text in recorder.sent_text)


# -- DOC ---------------------------------------------------------------------
@pytest.mark.skipif(
    not dfx.libreoffice_available(), reason="LibreOffice (soffice) is not installed"
)
async def test_doc_attachment_comes_back_as_a_docx(settings):
    document = dfx.make_doc([f"Директор {PERSON_RU} подписал договор."])
    recorder = await _run(settings, document, "старый.doc", {PERSON_RU: "PERSON"})

    body = recorder.sent_file
    assert body is not None
    assert b"anonymized_" in body and b".docx" in body
    assert b".doc\r\n" not in body  # not returned as a legacy .doc
    assert b"wordprocessingml.document" in body
    assert PERSON_RU.encode("utf-8") not in body


@pytest.mark.skipif(
    not dfx.libreoffice_available(), reason="LibreOffice (soffice) is not installed"
)
async def test_nothing_persists_after_a_doc_job(settings):
    document = dfx.make_doc([f"Директор {PERSON_RU} подписал договор."])
    before = set(os.listdir(settings.tmp_root))
    await _run(settings, document, "старый.doc", {PERSON_RU: "PERSON"})
    after = {name for name in os.listdir(settings.tmp_root) if not name.startswith("hb")}
    assert after <= before
    assert not [n for n in after if n.startswith(("doc-", "job-"))]


@pytest.mark.skipif(
    not dfx.libreoffice_available(), reason="LibreOffice (soffice) is not installed"
)
async def test_nothing_persists_after_a_failed_doc_job(settings):
    """The conversion failure path must clean up exactly like the success path.

    A zero timeout is used to force a *guaranteed* failure: LibreOffice's Word
    import filter is tolerant enough that malformed OLE2 input usually still
    converts (see ``test_doc_conversion.py``), which would not exercise this.
    """
    failing = settings.model_copy(update={"libreoffice_timeout_seconds": 0})
    broken = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + os.urandom(4096)
    before = set(os.listdir(failing.tmp_root))
    recorder = await _run(failing, broken, "broken.doc", {})
    after = {name for name in os.listdir(failing.tmp_root) if not name.startswith("hb")}
    assert recorder.sent_file is None
    assert any("DOC" in text for text in recorder.sent_text)
    assert after <= before
    assert not [n for n in after if n.startswith(("doc-", "job-"))]


# -- naming / MIME -----------------------------------------------------------
def test_result_names_follow_the_output_format():
    assert build_result_name("x.doc", "abcd", False, SourceFormat.DOC) == "anonymized_abcd.docx"
    assert build_result_name("x.pdf", "abcd", False, SourceFormat.PDF) == "anonymized_abcd.pdf"
    # preserve_filename can only keep a name whose extension matches the output
    assert build_result_name("x.doc", "abcd", True, SourceFormat.DOC) == "anonymized_abcd.docx"
    assert build_result_name("x.pdf", "abcd", True, SourceFormat.PDF) == "x.pdf"


def test_content_type_follows_the_output_extension():
    assert _content_type_for("anonymized_1.pdf") == "application/pdf"
    assert "wordprocessingml" in _content_type_for("anonymized_1.docx")


async def test_pdf_without_pymupdf_gets_a_clear_reply(settings, no_pymupdf):
    document = b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"
    recorder = await _run(settings, document, "report.pdf", {})
    assert recorder.sent_file is None
    assert any("PyMuPDF" in text and "PDF" in text for text in recorder.sent_text)
    # The generic internal-error text must not be what the user sees.
    assert not any(text.startswith("Внутренняя ошибка") for text in recorder.sent_text)
