"""Entrypoint: long-poll VK Teams and process DOCX/DOC/PDF attachments."""

from __future__ import annotations

import asyncio
import logging
import signal

from src.anonymization.service import AnonymizationService
from src.config import get_settings
from src.integrations.vkteams.client import VkTeamsClient
from src.integrations.vkteams.polling import EventPoller, touch_heartbeat
from src.jobs.processor import JobProcessor
from src.logging_config import configure_logging, get_logger, job_log

logger = get_logger()


async def run() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)

    if not settings.vk_teams_bot_token.get_secret_value():
        job_log(logger, logging.ERROR, "startup", status="failed", reason="missing_token")
        raise SystemExit(2)

    touch_heartbeat(settings.heartbeat_path)
    service = AnonymizationService(settings)
    job_log(logger, logging.INFO, "startup", status="loading_ner", provider=settings.ner_provider)
    await asyncio.to_thread(service.warmup)

    async with VkTeamsClient(settings) as client:
        poller = EventPoller(client, settings)
        processor = JobProcessor(settings, client, service)

        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, stop.set)
            except NotImplementedError:  # pragma: no cover - Windows
                pass

        job_log(logger, logging.INFO, "startup", status="ready")
        tasks: set[asyncio.Task] = set()
        try:
            async for message in poller.messages():
                if stop.is_set():
                    break
                task = asyncio.create_task(processor.handle(message))
                tasks.add(task)
                task.add_done_callback(tasks.discard)
        finally:
            poller.stop()
            for task in list(tasks):
                task.cancel()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
        job_log(logger, logging.INFO, "shutdown", status="stopped")


def main() -> None:
    try:
        asyncio.run(run())
    except KeyboardInterrupt:  # pragma: no cover
        pass


if __name__ == "__main__":
    main()
