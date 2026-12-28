"""Minimal VK Teams Bot API data model (only what the bot actually needs)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class FileAttachment:
    file_id: str
    part_type: str = "file"
    caption: str = ""


@dataclass(slots=True)
class FileInfo:
    file_id: str
    url: str
    size: int = 0
    filename: str = ""
    file_type: str = ""


@dataclass(slots=True)
class IncomingMessage:
    event_id: int
    msg_id: str
    chat_id: str
    chat_type: str = ""
    from_user_id: str = ""
    text: str = ""
    attachments: list[FileAttachment] = field(default_factory=list)

    @property
    def has_file(self) -> bool:
        return bool(self.attachments)


def _collect_file_attachments(parts: list[Any]) -> list[FileAttachment]:
    """Follow the shared VK attachment contract: forwards are input, replies are references."""
    attachments: dict[str, FileAttachment] = {}
    pending: list[Any] = [parts]
    visited: set[int] = set()
    for current in pending:
        if not isinstance(current, list) or id(current) in visited:
            continue
        visited.add(id(current))
        for part in current:
            if not isinstance(part, dict):
                continue
            part_type = str(part.get("type") or "").lower()
            part_payload = part.get("payload")
            if not isinstance(part_payload, dict):
                continue
            if part_type in ("file", "voice"):
                raw_id = part_payload.get("fileId")
                if raw_id is None:
                    raw_id = part_payload.get("id", "")
                file_id = str(raw_id if raw_id is not None else "").strip()
                if file_id and file_id not in attachments:
                    attachments[file_id] = FileAttachment(
                        file_id=file_id,
                        part_type=part_type,
                        caption=str(part_payload.get("caption") or ""),
                    )
            elif part_type == "forward":
                nested = part_payload.get("message")
                if nested is None:
                    nested = part_payload.get("messages")
                if nested is None:
                    nested = part_payload.get("forwardedMessage")
                if nested is None:
                    nested = part_payload
                for message in nested if isinstance(nested, list) else [nested]:
                    if isinstance(message, dict):
                        pending.append(message.get("parts"))
    return list(attachments.values())


def parse_events(payload: dict[str, Any]) -> list[IncomingMessage]:
    messages: list[IncomingMessage] = []
    for event in payload.get("events") or []:
        if event.get("type") != "newMessage":
            continue
        body = event.get("payload") or {}
        chat = body.get("chat") or {}
        chat_id = str(chat.get("chatId") or "")
        if not chat_id:
            continue
        attachments = _collect_file_attachments(body.get("parts") or [])
        messages.append(
            IncomingMessage(
                event_id=int(event.get("eventId") or 0),
                msg_id=str(body.get("msgId") or ""),
                chat_id=chat_id,
                chat_type=str(chat.get("type") or ""),
                from_user_id=str((body.get("from") or {}).get("userId") or ""),
                text=str(body.get("text") or ""),
                attachments=attachments,
            )
        )
    return messages


def parse_file_info(file_id: str, payload: dict[str, Any]) -> FileInfo:
    return FileInfo(
        file_id=file_id,
        url=str(payload.get("url") or ""),
        size=int(payload.get("size") or 0),
        filename=str(payload.get("filename") or ""),
        file_type=str(payload.get("type") or ""),
    )
