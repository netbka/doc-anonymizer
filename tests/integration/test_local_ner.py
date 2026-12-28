"""Real natasha provider. Skipped automatically if the package is unavailable."""

from __future__ import annotations

import pytest

natasha = pytest.importorskip("natasha")

from src.anonymization.ner.base import build_ner_provider  # noqa: E402

TEXT = (
    "Договор заключён между ООО «Ромашка» и Ивановым Иваном Петровичем, "
    "проживающим в городе Москва."
)


@pytest.fixture(scope="module")
def provider():
    instance = build_ner_provider("local", "")
    instance.warmup()
    return instance


def test_detects_person_and_organization(provider):
    found = provider.analyze(TEXT)
    types = {e.entity_type for e in found}
    assert "PERSON" in types
    assert "ORGANIZATION" in types


def test_spans_point_at_the_right_substrings(provider):
    for entity in provider.analyze(TEXT):
        assert TEXT[entity.start : entity.end] == entity.text


def test_person_is_normalised_to_nominative(provider):
    persons = [e for e in provider.analyze(TEXT) if e.entity_type == "PERSON"]
    assert persons
    assert persons[0].normalized  # natasha lemmatised form, e.g. "Иванов Иван Петрович"


def test_declined_forms_share_one_placeholder(provider):
    from src.domain.replacement import PlaceholderMap

    text = "Иванов Иван Петрович. Передать Иванову Ивану Петровичу."
    persons = [e for e in provider.analyze(text) if e.entity_type == "PERSON"]
    assert len(persons) >= 2
    placeholders = PlaceholderMap()
    assert len({placeholders.placeholder_for(p) for p in persons}) == 1


def test_analyze_is_offline(provider, monkeypatch):
    """No socket may be opened while analysing (models are baked into the wheel)."""
    import socket

    def blocked(*args, **kwargs):  # pragma: no cover - only on failure
        raise AssertionError("network access attempted during NER analysis")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    assert provider.analyze(TEXT)
