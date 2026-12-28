"""Long-polling loop, heartbeat file and the Docker healthcheck helper."""

from __future__ import annotations

import os

import httpx

from src.healthcheck import main as healthcheck_main
from src.integrations.vkteams.client import VkTeamsClient
from src.integrations.vkteams.polling import EventPoller

EVENTS = {
    "ok": True,
    "events": [
        {
            "eventId": 11,
            "type": "newMessage",
            "payload": {
                "msgId": "m1",
                "chat": {"chatId": "c1", "type": "private"},
                "parts": [{"type": "file", "payload": {"fileId": "F1"}}],
            },
        },
        {"eventId": 12, "type": "editedMessage", "payload": {}},
    ],
}


async def test_poller_tracks_last_event_id_and_touches_heartbeat(settings):
    seen_params: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_params.append(request.url.params.get("lastEventId"))
        return httpx.Response(200, json=EVENTS)

    client = VkTeamsClient(settings, transport=httpx.MockTransport(handler))
    poller = EventPoller(client, settings)
    messages = []
    async for message in poller.messages():
        messages.append(message)
        if len(messages) >= 2:
            poller.stop()
            break
    await client.aclose()

    assert seen_params[0] == "0"
    assert poller.last_event_id == 12
    assert messages[0].chat_id == "c1" and messages[0].has_file
    assert os.path.exists(settings.heartbeat_path)


async def test_poller_survives_transport_failures(settings, monkeypatch):
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] <= 1:
            raise httpx.ConnectError("down", request=request)
        return httpx.Response(200, json=EVENTS)

    import src.integrations.vkteams.polling as polling_module

    async def no_sleep(_seconds):
        return None

    monkeypatch.setattr(polling_module.asyncio, "sleep", no_sleep)
    local = settings.model_copy(update={"vk_retry_base_seconds": 0.0})
    client = VkTeamsClient(local, transport=httpx.MockTransport(handler))
    poller = EventPoller(client, local)
    async for message in poller.messages():
        assert message.chat_id == "c1"
        poller.stop()
        break
    await client.aclose()
    assert calls["n"] > 1


def test_healthcheck_reports_fresh_and_stale(tmp_path, monkeypatch):
    path = tmp_path / "hb"
    monkeypatch.setenv("HEARTBEAT_PATH", str(path))
    monkeypatch.setenv("HEARTBEAT_MAX_AGE_SECONDS", "60")
    assert healthcheck_main() == 1  # missing file
    path.write_text("1")
    assert healthcheck_main() == 0
    os.utime(path, (0, 0))
    assert healthcheck_main() == 1


def test_settings_never_default_to_disabled_tls(settings):
    assert settings.httpx_verify() is True
    with_bundle = settings.model_copy(update={"ssl_ca_bundle": "/certs/ca.pem"})
    assert with_bundle.httpx_verify() == "/certs/ca.pem"


def test_token_is_a_secret(settings):
    assert "test-token-value" not in repr(settings)
    assert "test-token-value" not in str(settings.vk_teams_bot_token)
