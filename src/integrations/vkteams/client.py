"""A small VK Teams Bot API client (long polling, two-stage file download).

Only transport-level failures are retried; business errors are never retried.
The bot token is passed as a request parameter and is never logged.
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any

import httpx

from src.config import Settings
from src.domain.errors import VkDownloadError, VkUploadError
from src.integrations.vkteams.models import FileInfo, parse_file_info
from src.logging_config import job_log, register_secret

logger = logging.getLogger("anonymizer.vk")

DOCX_CONTENT_TYPE = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
)
PDF_CONTENT_TYPE = "application/pdf"


def _content_type_for(filename: str) -> str:
    """Only two outputs exist: a .docx (also for a converted .doc) or a .pdf."""
    return PDF_CONTENT_TYPE if filename.lower().endswith(".pdf") else DOCX_CONTENT_TYPE


RETRY_STATUS = frozenset({502, 503, 504, 408, 429})
RETRY_EXCEPTIONS = (
    httpx.TimeoutException,
    httpx.ConnectError,
    httpx.ReadError,
    httpx.RemoteProtocolError,
    httpx.WriteError,
)


class GroupWriteBlockedError(Exception):
    """The bot only sends results to private chats."""


def _require_private(chat_id: str) -> None:
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", chat_id) or chat_id.lower().endswith("@chat.agent"):
        raise GroupWriteBlockedError("a private chat is required")


class VkTeamsClient:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._settings = settings
        self._token = settings.vk_teams_bot_token.get_secret_value()
        register_secret(self._token)
        self._base = settings.api_base
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(settings.vk_request_timeout_seconds),
            verify=settings.httpx_verify(),
            transport=transport,
            follow_redirects=True,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> "VkTeamsClient":
        return self

    async def __aexit__(self, *exc_info) -> None:
        await self.aclose()

    # -- API methods --------------------------------------------------------
    async def get_events(self, last_event_id: int, poll_time: int | None = None) -> dict[str, Any]:
        params = {
            "token": self._token,
            "lastEventId": last_event_id,
            "pollTime": poll_time if poll_time is not None else self._settings.vk_teams_poll_timeout,
        }
        response = await self._request("GET", "/events/get", params=params, timeout_extra=params["pollTime"])
        return _json(response)

    async def get_file_info(self, file_id: str) -> FileInfo:
        try:
            response = await self._request(
                "GET", "/files/getInfo", params={"token": self._token, "fileId": file_id}
            )
        except VkDownloadError:
            raise
        except Exception:
            raise VkDownloadError(detail="http") from None
        payload = _json(response)
        if not payload.get("ok", True) or not payload.get("url"):
            raise VkDownloadError(detail="no_url")
        return parse_file_info(file_id, payload)

    async def download_file(self, url: str, max_bytes: int) -> bytes:
        """Streamed download with a hard byte ceiling."""
        for attempt in range(1, self._settings.vk_max_retries + 1):
            try:
                chunks: list[bytes] = []
                total = 0
                async with self._client.stream("GET", url) as response:
                    if response.status_code in RETRY_STATUS:
                        raise httpx.HTTPStatusError(
                            "retryable", request=response.request, response=response
                        )
                    response.raise_for_status()
                    declared = response.headers.get("content-length")
                    if declared and declared.isdigit() and int(declared) > max_bytes:
                        raise VkDownloadError(detail="too_large")
                    async for chunk in response.aiter_bytes():
                        total += len(chunk)
                        if total > max_bytes:
                            raise VkDownloadError(detail="too_large")
                        chunks.append(chunk)
                return b"".join(chunks)
            except VkDownloadError:
                raise
            except (*RETRY_EXCEPTIONS, httpx.HTTPStatusError) as exc:
                if not _is_retryable(exc) or attempt >= self._settings.vk_max_retries:
                    raise VkDownloadError(detail="http") from None
                await self._backoff(attempt)
        raise VkDownloadError(detail="http")

    async def send_text(self, chat_id: str, text: str) -> dict[str, Any]:
        _require_private(chat_id)
        response = await self._request(
            "GET", "/messages/sendText", params={"token": self._token, "chatId": chat_id, "text": text}
        )
        return _json(response)

    async def send_file(
        self, chat_id: str, filename: str, content: bytes, caption: str = ""
    ) -> dict[str, Any]:
        _require_private(chat_id)
        data = {"token": self._token, "chatId": chat_id}
        if caption:
            data["caption"] = caption
        files = {"file": (filename, content, _content_type_for(filename))}
        try:
            response = await self._request("POST", "/messages/sendFile", data=data, files=files)
        except Exception:
            raise VkUploadError(detail="http") from None
        payload = _json(response)
        if payload.get("ok") is False:
            raise VkUploadError(detail="api")
        return payload

    # -- transport ----------------------------------------------------------
    async def _request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
        files: dict[str, Any] | None = None,
        timeout_extra: int = 0,
    ) -> httpx.Response:
        url = f"{self._base}{path}"
        timeout = httpx.Timeout(self._settings.vk_request_timeout_seconds + timeout_extra)
        last_error: Exception | None = None
        for attempt in range(1, self._settings.vk_max_retries + 1):
            try:
                response = await self._client.request(
                    method, url, params=params, data=data, files=files, timeout=timeout
                )
                if response.status_code in RETRY_STATUS:
                    raise httpx.HTTPStatusError(
                        "retryable", request=response.request, response=response
                    )
                response.raise_for_status()
                return response
            except (*RETRY_EXCEPTIONS, httpx.HTTPStatusError) as exc:
                last_error = exc
                if not _is_retryable(exc) or attempt >= self._settings.vk_max_retries:
                    break
                job_log(
                    logger,
                    logging.WARNING,
                    "vk_retry",
                    attempt=attempt,
                    http_status=getattr(getattr(exc, "response", None), "status_code", 0),
                )
                await self._backoff(attempt)
        raise last_error if last_error else RuntimeError("request failed")

    async def _backoff(self, attempt: int) -> None:
        await asyncio.sleep(self._settings.vk_retry_base_seconds * (2 ** (attempt - 1)))


def _is_retryable(exc: Exception) -> bool:
    if isinstance(exc, RETRY_EXCEPTIONS):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in RETRY_STATUS
    return False


def _json(response: httpx.Response) -> dict[str, Any]:
    try:
        payload = response.json()
    except ValueError:
        return {}
    return payload if isinstance(payload, dict) else {}
