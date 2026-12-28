"""Pure routing logic for MultilingualNerProvider - no model loading needed."""

from __future__ import annotations

from src.anonymization.ner.multilingual import routing_decision, script_counts


def test_pure_russian_text_routes_to_russian_only():
    use_ru, use_en = routing_decision("Директор Иванов Иван Иванович подписал договор.")
    assert use_ru is True
    assert use_en is False


def test_pure_english_text_routes_to_english_only():
    use_ru, use_en = routing_decision(
        "This Agreement is made between Mr. John Smith and Acme Corporation Ltd."
    )
    assert use_ru is False
    assert use_en is True


def test_mixed_language_paragraph_routes_to_both():
    text = "Директор Mr. John Smith and ООО Ромашка entered into an Agreement dated today."
    use_ru, use_en = routing_decision(text)
    assert use_ru is True
    assert use_en is True


def test_short_latin_acronym_alone_triggers_neither_model():
    # A stray unit/acronym is not enough context for a general NER model.
    use_ru, use_en = routing_decision("15 kg")
    assert use_ru is False
    assert use_en is False


def test_script_counts_ignores_digits_and_punctuation():
    cyrillic, latin = script_counts("ИНН 7707083893, IBAN GB82...")
    assert cyrillic == 3  # "ИНН"
    assert latin == 6  # "IBAN" + "GB"
