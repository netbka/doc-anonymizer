"""Logs must never contain document content."""

from __future__ import annotations

import logging

from src.logging_config import (
    PiiRedactionFilter,
    hash_chat_id,
    job_log,
    redact,
    register_secret,
)

PERSON = "Иванов Иван Петрович"
INN = "7707083893"
EMAIL = "i.ivanov@corp.ru"
PHONE = "+74951234567"


def test_redact_removes_pii_literals():
    text = f"Found PERSON {PERSON} with INN {INN}, mail {EMAIL}, phone {PHONE}"
    cleaned = redact(text)
    for literal in (PERSON, INN, EMAIL):
        assert literal not in cleaned


def test_job_log_only_emits_whitelisted_scalar_fields(caplog):
    logger = logging.getLogger("anonymizer.test.joblog")
    with caplog.at_level(logging.INFO):
        job_log(
            logger,
            logging.INFO,
            "job",
            job="550e8400",
            chat=hash_chat_id("chat@company.local"),
            status="success",
            size=184223,
            entities=17,
            durationMs=812,
            entity_types=["PERSON", "INN"],
            # not whitelisted -> dropped entirely
            filename=f"{PERSON}.docx",
        )
    line = caplog.records[0].getMessage()
    assert "job=550e8400" in line
    assert "status=success" in line
    assert "entities=17" in line
    assert PERSON not in line
    assert "filename" not in line


def test_non_ascii_values_are_replaced(caplog):
    logger = logging.getLogger("anonymizer.test.values")
    with caplog.at_level(logging.INFO):
        job_log(logger, logging.INFO, "job", status=PERSON, error_code=INN)
    line = caplog.records[0].getMessage()
    assert PERSON not in line
    assert "<redacted>" in line


def test_filter_scrubs_third_party_records():
    record = logging.LogRecord(
        name="httpx",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="POST body contained %s and %s",
        args=(PERSON, INN),
        exc_info=None,
    )
    assert PiiRedactionFilter().filter(record) is True
    message = record.getMessage()
    assert PERSON not in message and INN not in message


def test_filter_drops_tracebacks():
    try:
        raise ValueError(PERSON)
    except ValueError:
        import sys

        record = logging.LogRecord(
            name="anonymizer",
            level=logging.ERROR,
            pathname=__file__,
            lineno=1,
            msg="boom",
            args=(),
            exc_info=sys.exc_info(),
        )
    PiiRedactionFilter().filter(record)
    assert record.exc_info is None


def test_registered_secret_never_appears():
    register_secret("super-secret-bot-token")
    assert "super-secret-bot-token" not in redact("token=super-secret-bot-token")


def test_chat_id_is_hashed():
    assert hash_chat_id("chat-123") != "chat-123"
    assert len(hash_chat_id("chat-123")) == 12
