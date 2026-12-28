from __future__ import annotations

import pytest

import docx_builder as fx
from fake_ner import FakeNerProvider
from src.docx import metadata as metadata_module
from src.docx import security_scan
from src.docx.reader import DocxPackage
from src.docx.validator import ZipLimits
from src.domain.errors import UnsupportedDocxFeatureError

PERSON = "Иванов Иван Петрович"
LIMITS = ZipLimits(max_uncompressed_bytes=100 * 1024 * 1024, max_entries=5000, max_compression_ratio=100)


def package(data: bytes) -> DocxPackage:
    return DocxPackage.from_bytes(data, LIMITS)


def test_clean_document_has_no_findings():
    report = security_scan.scan(package(fx.simple_document(["Обычный текст"])))
    assert report.findings == []


def test_tracked_changes_detected_and_rejected():
    report = security_scan.scan(package(fx.document_with_tracked_changes("Текст")))
    assert report.tracked_changes
    with pytest.raises(UnsupportedDocxFeatureError):
        security_scan.enforce_policy(report, strict_mode=True)


def test_tracked_changes_policy_is_configurable():
    report = security_scan.scan(package(fx.document_with_tracked_changes("Текст")))
    # a future "redact" policy would not raise here; "reject" is the default
    security_scan.enforce_policy(report, strict_mode=False, track_changes_policy="allow")


def test_hidden_text_detected():
    report = security_scan.scan(package(fx.document_with_hidden_text("Текст", PERSON)))
    assert report.hidden_text and "hidden_text" in report.findings


def test_hidden_text_allowed_when_strict_mode_is_off():
    report = security_scan.scan(package(fx.document_with_hidden_text("Текст", PERSON)))
    security_scan.enforce_policy(report, strict_mode=False)


def test_comments_policy_reject():
    report = security_scan.scan(package(fx.document_with_comment("Текст", PERSON)))
    assert report.comments
    with pytest.raises(UnsupportedDocxFeatureError):
        security_scan.enforce_policy(report, strict_mode=True, comments_policy="reject")


def test_comments_are_redacted_by_default(service_factory):
    source = fx.document_with_comment("Основной текст.", f"Проверил {PERSON}")
    result = service_factory(ner=FakeNerProvider({PERSON: "PERSON"})).process(source)
    parts = fx.extract_all_part_texts(result.content)
    assert "word/comments.xml" in parts
    assert PERSON not in parts["word/comments.xml"]
    assert "[PERSON_1]" in parts["word/comments.xml"]


def test_comment_author_attributes_are_scrubbed(service_factory):
    source = fx.document_with_comment("Основной текст.", "без имени")
    result = service_factory(ner=FakeNerProvider()).process(source)
    comments = fx.extract_all_part_texts(result.content)["word/comments.xml"]
    # the fixture's author is "a"/"a"; it must not survive verbatim
    assert 'w:author="a"' not in comments
    assert 'w:initials="a"' not in comments
    assert "[PERSON_" in comments


def test_metadata_scrubbing():
    data = fx.document_with_metadata("Текст", creator=PERSON, company="ООО «Ромашка»")
    pkg = package(data)
    scrubbed = metadata_module.sanitize(pkg, scrub_titles=True)
    assert scrubbed > 0
    core = pkg.parts["docProps/core.xml"].decode("utf-8")
    assert PERSON not in core


def test_metadata_titles_can_be_kept():
    data = fx.document_with_metadata("Текст", creator=PERSON, company="X")
    pkg = package(data)
    metadata_module.sanitize(pkg, scrub_titles=False)
    core = pkg.parts["docProps/core.xml"].decode("utf-8")
    assert "<dc:creator/>" in core or "<dc:creator></dc:creator>" in core


XXE_PAYLOAD = (
    b'<?xml version="1.0"?><!DOCTYPE a [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
    b"<a>&xxe;</a>"
)


def test_external_entities_are_never_resolved():
    from lxml import etree

    from src.docx.reader import SAFE_PARSER

    root = etree.fromstring(XXE_PAYLOAD, parser=SAFE_PARSER)
    # the entity stays unexpanded: no file content ever enters the tree
    assert root.text in (None, "")
    assert b"passwd" not in etree.tostring(root)


def test_parts_with_a_doctype_are_rejected():
    from src.domain.errors import InvalidDocxError

    data = fx.simple_document(["Текст"])
    pkg = package(data)
    pkg.parts["word/document.xml"] = XXE_PAYLOAD
    with pytest.raises(InvalidDocxError):
        pkg.parse("word/document.xml")


def test_extract_all_text_does_not_join_sibling_fragments():
    """Adjacent, unrelated short values must not be concatenated into a
    string that only coincidentally matches a structured pattern.

    docProps/app.xml commonly holds a table-of-contents as many short
    sibling elements (heading titles next to heading counts); naively
    joining a whole part's text into one string can accidentally assemble
    a phone-shaped digit sequence out of two unrelated numeric fragments
    that were never adjacent in any real field.
    """
    from src.docx.reader import extract_all_text

    data = fx.simple_document(["Текст"])
    pkg = package(data)
    app_xml = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        b'<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
        b"<TitlesOfParts><a>8375</a><b>70054</b></TitlesOfParts>"
        b"</Properties>"
    )
    pkg.parts["docProps/app.xml"] = app_xml
    fragments = extract_all_text(pkg.to_bytes(), LIMITS)["docProps/app.xml"]
    assert fragments == ["8375", "70054"]
    assert " ".join(fragments) != "".join(fragments)  # sanity: they are indeed separate strings
    # A phone-shaped regex over the naive join would find "8375 70054"; over
    # the actual fragments (each checked on its own) it must not.
    import re

    joined_looks_like_a_phone = re.search(r"8\d{3}\s?\d{5,6}", " ".join(fragments))
    assert joined_looks_like_a_phone is not None  # confirms the join *would* have been a false positive
    assert not any(re.fullmatch(r"8\d{3}\s?\d{5,6}", f) for f in fragments)
