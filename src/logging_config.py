"""Structured, PII-safe logging.

Design: log records are *structurally* prevented from carrying document content.

1. ``job_log()`` is the only logging helper used by the pipeline. It accepts a
   fixed set of key/value pairs and coerces every value through
   :func:`_safe_value`, which allows numbers, booleans, and a narrow ASCII
   identifier alphabet only.
2. On top of that, :class:`PiiRedactionFilter` is installed on the root handler
   as a belt-and-braces guard: it rewrites *every* record (including third party
   library records and exception text) removing non-ASCII runs (all Russian PII
   is non-ASCII), digit runs of length >= 6 (INN/SNILS/OGRN/accounts/passport),
   e-mail addresses and the bot token.
"""

from __future__ import annotations

import hashlib
import logging
import re
import sys
from typing import Any, Iterable, TextIO

LOGGER_NAME = "anonymizer"

_NON_ASCII = re.compile(r"[^\x00-\x7F]+")
_LONG_DIGITS = re.compile(r"\d{6,}")
_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_ALLOWED_VALUE = re.compile(r"^[A-Za-z0-9_.:,\-/+]*$")

_SECRETS: list[str] = []


def register_secret(secret: str) -> None:
    """Register a value (e.g. the bot token) that must never reach the logs."""
    if secret and secret not in _SECRETS:
        _SECRETS.append(secret)


class PiiRedactionFilter(logging.Filter):
    """Rewrites every log record so raw PII cannot survive in the output."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:  # pragma: no cover - broken % formatting
            message = str(record.msg)
        record.msg = redact(message)
        record.args = ()
        if record.exc_info:
            # Tracebacks may embed document fragments -> drop them entirely.
            record.exc_text = None
            record.exc_info = None
        if getattr(record, "stack_info", None):
            record.stack_info = None
        return True


def redact(text: str) -> str:
    for secret in _SECRETS:
        text = text.replace(secret, "<token>")
    text = _EMAIL.sub("<email>", text)
    text = _NON_ASCII.sub("<redacted>", text)
    text = _LONG_DIGITS.sub("<num>", text)
    return text


def configure_logging(level: str = "INFO", stream: TextIO | None = None) -> None:
    root = logging.getLogger()
    root.setLevel(level.upper())
    for handler in list(root.handlers):
        root.removeHandler(handler)
    handler = logging.StreamHandler(stream=stream or sys.stdout)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    handler.addFilter(PiiRedactionFilter())
    root.addHandler(handler)
    # Third-party libraries must not chat about payloads.
    for noisy in ("httpx", "httpcore", "presidio-analyzer", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def get_logger(name: str = LOGGER_NAME) -> logging.Logger:
    return logging.getLogger(name)


def hash_chat_id(chat_id: str) -> str:
    return hashlib.sha256(chat_id.encode("utf-8")).hexdigest()[:12]


def _safe_value(value: Any) -> str:
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, (list, tuple, set, frozenset)):
        return "|".join(sorted(_safe_value(v) for v in value)) or "-"
    text = str(value)
    if not _ALLOWED_VALUE.match(text):
        # Anything outside the identifier alphabet is assumed to be content.
        return "<redacted>"
    return text


ALLOWED_FIELDS = frozenset(
    {
        "job",
        "chat",
        "status",
        "size",
        "entities",
        "entity_types",
        "durationMs",
        "error_code",
        "parts",
        # Structural only: one of "docx" / "doc" / "pdf". ``source_format`` is
        # what arrived, ``format`` is what is sent back (a .doc job logs
        # source_format=doc format=docx).
        "format",
        "source_format",
        "provider",
        "event",
        "count",
        "reason",
        "attempt",
        "http_status",
        "detail",
        "verified",
    }
)


def job_log(
    logger: logging.Logger,
    level: int,
    event: str,
    /,
    **fields: Any,
) -> None:
    """Emit a structured log line built only from whitelisted, scalar fields."""
    unknown: Iterable[str] = set(fields) - ALLOWED_FIELDS
    for key in unknown:
        fields.pop(key, None)
    parts = [_safe_value(event)]
    for key in sorted(fields):
        parts.append(f"{key}={_safe_value(fields[key])}")
    logger.log(level, " ".join(parts))
