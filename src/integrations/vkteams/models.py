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
    """Collect file/voice attachments, unwrapping forward/reply/mention wrappers.

    VK Teams wraps a forwarded or replied-to message inside a part whose
    payload carries a nested message (with its own ``parts``), rather than
    listing the file at the top level. Without recursing into those wrapper
    parts, forwarded documents are silently invisible to the bot.
    """
    attachments: list[FileAttachment] = []
    for part in parts or []:
        part_type = part.get("type")
        part_payload = part.get("payload") or {}
        if part_type in ("file", "voice"):
            file_id = str(part_payload.get("fileId") or "")
            if file_id:
                attachments.append(
                    FileAttachment(
                        file_id=file_id,
                        part_type=str(part_type),
                        caption=str(part_payload.get("caption") or ""),
                    )
                )
        elif part_type in ("forward", "reply", "mention"):
            nested_messages = (
                part_payload.get("message")
                or part_payload.get("messages")
                or part_payload.get("forwardedMessage")
            )
            if isinstance(nested_messages, dict):
                nested_messages = [nested_messages]
            for nested in nested_messages or []:
                if not isinstance(nested, dict):
                    continue
                attachments.extend(_collect_file_attachments(nested.get("parts") or []))
            # Some gateways flatten the nested message's parts directly onto the wrapper payload.
            if not nested_messages and part_payload.get("parts"):
                attachments.extend(_collect_file_attachments(part_payload.get("parts") or []))
    return attachments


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
