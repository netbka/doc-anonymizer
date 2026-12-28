"""Long-polling loop over ``events/get``.

No webhooks, no inbound ports: the container only makes outbound requests.
A heartbeat file in tmpfs is touched on every successful poll so the Docker
HEALTHCHECK can assert liveness without exposing an HTTP server.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import AsyncIterator

from src.config import Settings
from src.integrations.vkteams.client import VkTeamsClient
from src.integrations.vkteams.models import IncomingMessage, parse_events
from src.logging_config import job_log

logger = logging.getLogger("anonymizer.poll")


def touch_heartbeat(path: str) -> None:
    try:
        directory = os.path.dirname(path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        with open(path, "w", encoding="ascii") as handle:
            handle.write(str(int(time.time())))
    except OSError:
        pass


class EventPoller:
    def __init__(self, client: VkTeamsClient, settings: Settings) -> None:
        self._client = client
        self._settings = settings
        self._last_event_id = 0
        self._stopped = asyncio.Event()

    @property
    def last_event_id(self) -> int:
        return self._last_event_id

    def stop(self) -> None:
        self._stopped.set()

    async def messages(self) -> AsyncIterator[IncomingMessage]:
        backoff = 1.0
        while not self._stopped.is_set():
            try:
                payload = await self._client.get_events(self._last_event_id)
                touch_heartbeat(self._settings.heartbeat_path)
                backoff = 1.0
            except asyncio.CancelledError:
                raise
            except Exception:
                job_log(logger, logging.WARNING, "poll_error")
                await asyncio.sleep(min(backoff, 30.0))
                backoff *= 2
                continue

            events = payload.get("events") or []
            for event in events:
                event_id = int(event.get("eventId") or 0)
                if event_id > self._last_event_id:
                    self._last_event_id = event_id
            for message in parse_events(payload):
                yield message
