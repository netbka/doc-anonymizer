"""Per-message job orchestration: concurrency, timeout, error mapping, replies."""

from __future__ import annotations

import asyncio
import logging
import shutil
import time
import uuid
from pathlib import Path

from src.anonymization.service import AnonymizationService
from src.config import Settings
from src.docx.validator import check_filename, check_size
from src.domain.errors import (
    AnonymizerError,
    ErrorCode,
    FileTooLargeError,
    UnsupportedFileError,
    VkUploadError,
    user_message,
)
from src.domain.formats import SourceFormat
from src.integrations.vkteams.client import VkTeamsClient
from src.integrations.vkteams.models import IncomingMessage
from src.logging_config import hash_chat_id, job_log

logger = logging.getLogger("anonymizer.job")

ACK_TEXT = "Обрабатываю документ..."
RESULT_CAPTION = "Документ обезличен."
# Reachable whenever the fail-closed verification pass finds something it
# cannot confirm is safe and settings.send_unverified_with_warning is true
# (the default) - see AnonymizationService.process / PdfRedactor.process.
UNVERIFIED_CAPTION = (
    "Внимание: не удалось подтвердить, что все конфиденциальные данные "
    "удалены. В документе возможны остаточные данные — проверьте вручную "
    "перед использованием."
)


def build_result_name(
    original: str,
    job_id: str,
    preserve: bool,
    source_format: SourceFormat = SourceFormat.DOCX,
) -> str:
    """The original name may itself contain PII, so it is dropped by default.

    The extension follows the *output* format, not the input one: a ``.doc`` is
    converted and comes back as ``.docx``, a ``.pdf`` stays a ``.pdf``. Keeping
    the original name is therefore only possible when the extension already
    matches what is being sent back.
    """
    extension = source_format.output_extension
    if preserve and original.lower().endswith(extension):
        safe = Path(original).name.replace("\\", "_").replace("/", "_")
        return safe or f"anonymized_{job_id}{extension}"
    return f"anonymized_{job_id}{extension}"


class JobProcessor:
    def __init__(
        self,
        settings: Settings,
        client: VkTeamsClient,
        service: AnonymizationService,
    ) -> None:
        self._settings = settings
        self._client = client
        self._service = service
        self._semaphore = asyncio.Semaphore(settings.max_concurrent_jobs)

    async def handle(self, message: IncomingMessage) -> None:
        if not message.has_file or message.chat_type not in ("", "private"):
            return
        job_id = uuid.uuid4().hex[:8]
        chat_hash = hash_chat_id(message.chat_id)
        started = time.monotonic()
        try:
            async with self._semaphore:
                await asyncio.wait_for(
                    self._run(job_id, message), timeout=self._settings.job_timeout_seconds
                )
        except asyncio.TimeoutError:
            await self._fail(job_id, chat_hash, message.chat_id, ErrorCode.INTERNAL_ERROR, started)
        except AnonymizerError as exc:
            await self._fail(
                job_id, chat_hash, message.chat_id, exc.code, started, detail=exc.detail
            )
        except Exception:
            await self._fail(job_id, chat_hash, message.chat_id, ErrorCode.INTERNAL_ERROR, started)

    # -- pipeline -----------------------------------------------------------
    async def _run(self, job_id: str, message: IncomingMessage) -> None:
        chat_hash = hash_chat_id(message.chat_id)
        started = time.monotonic()
        attachment = message.attachments[0]

        info = await self._client.get_file_info(attachment.file_id)
        try:
            check_filename(info.filename)
        except UnsupportedFileError:
            await self._client.send_text(message.chat_id, user_message(ErrorCode.UNSUPPORTED_FILE))
            job_log(
                logger, logging.INFO, "job", job=job_id, chat=chat_hash,
                status="rejected", error_code=ErrorCode.UNSUPPORTED_FILE,
            )
            return
        try:
            check_size(info.size, self._settings.max_file_size_bytes)
        except FileTooLargeError:
            await self._client.send_text(
                message.chat_id,
                user_message(ErrorCode.FILE_TOO_LARGE, max_mb=self._settings.max_file_size_mb),
            )
            job_log(
                logger, logging.INFO, "job", job=job_id, chat=chat_hash,
                status="rejected", error_code=ErrorCode.FILE_TOO_LARGE,
            )
            return

        await self._client.send_text(message.chat_id, ACK_TEXT)

        source = await self._client.download_file(info.url, self._settings.max_file_size_bytes)
        check_size(len(source), self._settings.max_file_size_bytes)

        job_dir = Path(self._settings.tmp_root) / f"job-{job_id}"
        try:
            # The real format is decided from the bytes, not from the name, and
            # it selects the pipeline: DOCX, DOC (converted first) or PDF.
            source_format, result = await asyncio.to_thread(
                self._service.process_document, source
            )
            filename = build_result_name(
                info.filename, job_id, self._settings.preserve_filename, source_format
            )
            caption = RESULT_CAPTION if result.verified else UNVERIFIED_CAPTION
            try:
                await self._client.send_file(
                    chat_id=message.chat_id,
                    filename=filename,
                    content=result.content,
                    caption=caption,
                )
            except VkUploadError:
                raise
            job_log(
                logger,
                logging.INFO,
                "job",
                job=job_id,
                chat=chat_hash,
                status="success",
                verified=result.verified,
                size=len(source),
                entities=result.entity_count,
                entity_types=sorted(result.entity_types),
                parts=result.parts_processed,
                # Structural only: "docx"/"doc"/"pdf" in, and what went back.
                source_format=source_format.value,
                format=source_format.output_extension.lstrip("."),
                durationMs=int((time.monotonic() - started) * 1000),
            )
        finally:
            # Nothing is written there by design, but the guarantee is enforced.
            shutil.rmtree(job_dir, ignore_errors=True)
            source = b""
            result = None  # type: ignore[assignment]

    async def _fail(
        self,
        job_id: str,
        chat_hash: str,
        chat_id: str,
        code: str,
        started: float,
        detail: str = "",
    ) -> None:
        job_log(
            logger,
            logging.WARNING,
            "job",
            job=job_id,
            chat=chat_hash,
            status="failed",
            error_code=code,
            # ``detail`` is a fixed, content-free technical category (e.g.
            # "residual_value"), never document text - see AnonymizerError.
            detail=detail,
            durationMs=int((time.monotonic() - started) * 1000),
        )
        try:
            await self._client.send_text(
                chat_id, user_message(code, max_mb=self._settings.max_file_size_mb)
            )
        except Exception:
            job_log(logger, logging.WARNING, "reply_failed", job=job_id, chat=chat_hash)
