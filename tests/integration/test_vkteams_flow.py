"""Full VK Teams flow against a mocked HTTP transport."""

from __future__ import annotations

import os

import httpx
import pytest

import docx_builder as fx
from fake_ner import FakeNerProvider
from src.anonymization.service import AnonymizationService
from src.integrations.vkteams.client import GroupWriteBlockedError, VkTeamsClient
from src.integrations.vkteams.models import parse_events
from src.jobs.processor import JobProcessor, build_result_name

PERSON = "Иванов Иван Петрович"
CHAT_ID = "team.chat@company.local"
FILE_ID = "FILEID123"
DOWNLOAD_URL = "https://files.teams.test.local/get/FILEID123"
SOURCE_NAME = "Договор с Ивановым И.И.docx"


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
    def __init__(self, document: bytes) -> None:
        self.document = document
        self.calls: list[tuple[str, str]] = []
        self.sent_text: list[str] = []
        self.sent_file: dict | None = None

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.calls.append((request.method, path))
        if path.endswith("/events/get"):
            return httpx.Response(200, json=_events_payload())
        if path.endswith("/files/getInfo"):
            assert request.url.params["fileId"] == FILE_ID
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "type": "document",
                    "size": len(self.document),
                    "filename": SOURCE_NAME,
                    "url": DOWNLOAD_URL,
                },
            )
        if str(request.url) == DOWNLOAD_URL:
            return httpx.Response(200, content=self.document)
        if path.endswith("/messages/sendText"):
            self.sent_text.append(request.url.params["text"])
            return httpx.Response(200, json={"ok": True})
        if path.endswith("/messages/sendFile"):
            body = request.content
            self.sent_file = {
                "body": body,
                "chat_id": CHAT_ID if CHAT_ID.encode() in body else None,
            }
            return httpx.Response(200, json={"ok": True, "fileId": "OUT1"})
        return httpx.Response(404, json={"ok": False})


@pytest.fixture
def document() -> bytes:
    return fx.simple_document([f"Директор {PERSON} подписал договор."])


@pytest.fixture
def recorder(document: bytes) -> Recorder:
    return Recorder(document)


@pytest.fixture
def client(settings, recorder) -> VkTeamsClient:
    return VkTeamsClient(settings, transport=httpx.MockTransport(recorder.handler))


async def test_full_incoming_message_flow(settings, client, recorder, document):
    service = AnonymizationService(
        settings, ner_provider=FakeNerProvider({PERSON: "PERSON"})
    )
    processor = JobProcessor(settings, client, service)

    payload = await client.get_events(0)
    messages = parse_events(payload)
    assert len(messages) == 1 and messages[0].chat_id == CHAT_ID

    await processor.handle(messages[0])
    await client.aclose()

    paths = [path for _, path in recorder.calls]
    assert "/bot/v1/files/getInfo" in paths
    assert "/bot/v1/messages/sendFile" in paths

    assert recorder.sent_text and recorder.sent_text[0] == "Обрабатываю документ..."
    assert recorder.sent_file is not None
    body = recorder.sent_file["body"]
    assert CHAT_ID.encode() in body
    assert b"anonymized_" in body and b".docx" in body
    # the original (PII-bearing) filename must not be reused
    assert SOURCE_NAME.encode("utf-8") not in body
    assert "Документ обезличен.".encode("utf-8") in body
    # the source document bytes must not be echoed back
    assert document not in body


async def test_unsupported_format_is_rejected(settings, client, recorder, document):
    recorder_filename = "scan.png"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/files/getInfo"):
            return httpx.Response(
                200,
                json={"ok": True, "size": 10, "filename": recorder_filename, "url": DOWNLOAD_URL},
            )
        return recorder.handler(request)

    local = VkTeamsClient(settings, transport=httpx.MockTransport(handler))
    service = AnonymizationService(settings, ner_provider=FakeNerProvider())
    processor = JobProcessor(settings, local, service)
    messages = parse_events(_events_payload())
    await processor.handle(messages[0])
    await local.aclose()
    assert recorder.sent_text == ["Поддерживаются только документы DOCX, DOC и PDF."]
    assert recorder.sent_file is None


async def test_oversized_file_is_rejected(settings, client, recorder):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/files/getInfo"):
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "size": 999 * 1024 * 1024,
                    "filename": "big.docx",
                    "url": DOWNLOAD_URL,
                },
            )
        return recorder.handler(request)

    local = VkTeamsClient(settings, transport=httpx.MockTransport(handler))
    service = AnonymizationService(settings, ner_provider=FakeNerProvider())
    processor = JobProcessor(settings, local, service)
    await processor.handle(parse_events(_events_payload())[0])
    await local.aclose()
    assert recorder.sent_text and "МБ" in recorder.sent_text[0]
    assert recorder.sent_file is None


async def test_transport_errors_are_retried(settings, recorder, document):
    attempts = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/files/getInfo"):
            attempts["count"] += 1
            if attempts["count"] < 3:
                return httpx.Response(503, json={"ok": False})
        return recorder.handler(request)

    local_settings = settings.model_copy(update={"vk_retry_base_seconds": 0.001})
    local = VkTeamsClient(local_settings, transport=httpx.MockTransport(handler))
    info = await local.get_file_info(FILE_ID)
    await local.aclose()
    assert attempts["count"] == 3
    assert info.url == DOWNLOAD_URL


async def test_business_errors_are_not_retried(settings, recorder):
    attempts = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        return httpx.Response(400, json={"ok": False})

    from src.domain.errors import VkDownloadError

    local = VkTeamsClient(settings, transport=httpx.MockTransport(handler))
    with pytest.raises(VkDownloadError):
        await local.get_file_info(FILE_ID)
    await local.aclose()
    assert attempts["count"] == 1


async def test_download_size_ceiling(settings, recorder):
    big = b"x" * (2 * 1024 * 1024)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=big)

    local = VkTeamsClient(settings, transport=httpx.MockTransport(handler))
    from src.domain.errors import VkDownloadError

    with pytest.raises(VkDownloadError):
        await local.download_file(DOWNLOAD_URL, max_bytes=1024)
    await local.aclose()


def test_result_filename_never_reuses_the_original():
    assert build_result_name(SOURCE_NAME, "abcd1234", preserve=False) == "anonymized_abcd1234.docx"
    assert build_result_name(SOURCE_NAME, "abcd1234", preserve=True) == SOURCE_NAME


def test_token_is_never_logged(settings, caplog):

    from src.logging_config import redact

    VkTeamsClient(settings, transport=httpx.MockTransport(lambda r: httpx.Response(200)))
    token = settings.vk_teams_bot_token.get_secret_value()
    assert token not in redact(f"GET /events/get?token={token}")


async def test_nothing_persisted_after_a_job(settings, client, recorder, document, tmp_path):
    service = AnonymizationService(settings, ner_provider=FakeNerProvider({PERSON: "PERSON"}))
    processor = JobProcessor(settings, client, service)
    before = set(os.listdir(settings.tmp_root))
    await processor.handle(parse_events(_events_payload())[0])
    await client.aclose()
    after = {name for name in os.listdir(settings.tmp_root) if not name.startswith("hb")}
    assert after <= before
    assert not [name for name in after if name.startswith("job-")]


async def test_nothing_is_written_to_a_group(settings, client, recorder):
    for chat_id in ("1@chat.agent", "1@CHAT.AGENT", "AbCdEfGhI-kLmN12oPq", ""):
        with pytest.raises(GroupWriteBlockedError):
            await client.send_text(chat_id, "t")
        with pytest.raises(GroupWriteBlockedError):
            await client.send_file(chat_id, "a.docx", b"x")
    assert recorder.calls == []


async def test_a_file_posted_in_a_group_is_ignored(settings, client, recorder):
    payload = _events_payload()
    payload["events"][0]["payload"]["chat"] = {"chatId": "1@chat.agent", "type": "group"}
    message = parse_events(payload)[0]
    await JobProcessor(settings, client, AnonymizationService(settings, ner_provider=FakeNerProvider())).handle(message)
    await client.aclose()
    assert recorder.calls == []



def test_only_forwarded_files_count_and_duplicates_are_ignored():
    payload = _events_payload()
    parts = payload["events"][0]["payload"]["parts"]
    forwarded = {"parts": [parts[0], {"type": "file", "payload": {"id": "new"}}]}
    quoted = {"parts": [{"type": "file", "payload": {"fileId": "quoted"}}]}
    parts.extend([
        {"type": "forward", "payload": {"messages": [forwarded]}},
        {"type": "reply", "payload": {"message": quoted}},
    ])
    assert [a.file_id for a in parse_events(payload)[0].attachments] == [FILE_ID, "new"]
