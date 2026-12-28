from __future__ import annotations

from src.anonymization.entity_resolver import resolve
from src.domain.entities import DetectedEntity, EntityType, Priority
from src.domain.replacement import PlaceholderMap


def entity(start, end, entity_type, score, priority):
    return DetectedEntity(
        start=start, end=end, entity_type=entity_type, score=score, priority=priority
    )


def test_validated_structured_beats_ner():
    hits = [
        entity(0, 10, "NUMBER", 0.9, Priority.NER),
        entity(0, 10, EntityType.INN, 0.8, Priority.VALIDATED),
    ]
    resolved = resolve(hits)
    assert [e.entity_type for e in resolved] == [EntityType.INN]


def test_longest_span_wins_within_same_priority():
    hits = [
        entity(0, 5, EntityType.PERSON, 0.9, Priority.NER),
        entity(0, 20, EntityType.PERSON, 0.85, Priority.NER),
    ]
    assert [(e.start, e.end) for e in resolve(hits)] == [(0, 20)]


def test_non_overlapping_entities_all_kept():
    hits = [
        entity(0, 5, EntityType.PERSON, 0.9, Priority.NER),
        entity(10, 20, EntityType.INN, 0.9, Priority.VALIDATED),
    ]
    assert len(resolve(hits)) == 2


def test_results_sorted_by_position():
    hits = [
        entity(10, 20, EntityType.INN, 0.9, Priority.VALIDATED),
        entity(0, 5, EntityType.PERSON, 0.9, Priority.NER),
    ]
    assert [e.start for e in resolve(hits)] == [0, 10]


def test_duplicate_spans_are_deduped():
    hits = [
        entity(0, 5, EntityType.PERSON, 0.8, Priority.NER),
        entity(0, 5, EntityType.PERSON, 0.9, Priority.NER),
    ]
    assert len(resolve(hits)) == 1


# --- placeholder allocation ------------------------------------------------
def test_placeholders_are_stable_per_normalised_value():
    placeholders = PlaceholderMap()
    a = DetectedEntity(0, 5, EntityType.PERSON, 0.9, text="Иванов И. И.")
    b = DetectedEntity(9, 14, EntityType.PERSON, 0.9, text="  иванов   и. и. ")
    c = DetectedEntity(20, 25, EntityType.PERSON, 0.9, text="Петров")
    assert placeholders.placeholder_for(a) == "[PERSON_1]"
    assert placeholders.placeholder_for(b) == "[PERSON_1]"
    assert placeholders.placeholder_for(c) == "[PERSON_2]"


def test_placeholders_are_numbered_per_entity_type():
    placeholders = PlaceholderMap()
    person = DetectedEntity(0, 1, EntityType.PERSON, 0.9, text="A")
    org = DetectedEntity(0, 1, EntityType.ORGANIZATION, 0.9, text="B")
    assert placeholders.placeholder_for(person) == "[PERSON_1]"
    assert placeholders.placeholder_for(org) == "[ORGANIZATION_1]"


def test_normalised_form_drives_matching():
    placeholders = PlaceholderMap()
    a = DetectedEntity(0, 1, EntityType.PERSON, 0.9, text="Иванову", normalized="Иванов")
    b = DetectedEntity(5, 6, EntityType.PERSON, 0.9, text="Иванова", normalized="Иванов")
    assert placeholders.placeholder_for(a) == placeholders.placeholder_for(b)


def test_map_is_cleared_after_job():
    placeholders = PlaceholderMap()
    placeholders.placeholder_for(DetectedEntity(0, 1, EntityType.PERSON, 0.9, text="A"))
    assert len(placeholders) == 1
    placeholders.clear()
    assert len(placeholders) == 0


def test_plain_text_anonymisation_does_not_burn_placeholder_numbers():
    """AnonymizerEngine probes custom operators with a sample string.

    That probe must not allocate a placeholder, otherwise numbering drifts and
    the value -> placeholder map gets a bogus entry.
    """
    from src.domain.replacement import anonymize_plain_text

    placeholders = PlaceholderMap()
    entity = DetectedEntity(7, 27, EntityType.EMAIL, 1.0, text="i.ivanov@romashka.ru")
    result = anonymize_plain_text("mailto:i.ivanov@romashka.ru", [entity], placeholders)
    assert result == "mailto:[EMAIL_1]"
    assert len(placeholders) == 1


def test_plain_text_and_run_paths_share_one_placeholder():
    from src.domain.replacement import anonymize_plain_text

    placeholders = PlaceholderMap()
    body = DetectedEntity(0, 6, EntityType.PERSON, 0.9, text="Иванов")
    assert placeholders.placeholder_for(body) == "[PERSON_1]"
    attribute = DetectedEntity(0, 6, EntityType.PERSON, 1.0, text="Иванов")
    assert anonymize_plain_text("Иванов", [attribute], placeholders) == "[PERSON_1]"
    assert len(placeholders) == 1


def test_residual_pattern_matches_whole_words_only():
    """Short values must not match inside longer words or inside placeholders."""
    from src.anonymization.service import _survives, build_residual_pattern

    pattern = build_residual_pattern({"ип", "ооо \"ромашка", "петров сергей николаевич"})
    # "ип" is below the minimum length and is dropped, so "ОГРНИП" is not a hit
    assert not _survives("Исполнитель: [ORGANIZATION_1], ОГРНИП [OGRNIP_1].", pattern)
    assert not _survives("Договор с [ORGANIZATION_1].", pattern)
    assert _survives("Подписал Петров Сергей Николаевич.", pattern)


def test_residual_pattern_ignores_values_inside_our_own_placeholders():
    from src.anonymization.service import _survives, build_residual_pattern

    pattern = build_residual_pattern({"person", "organization"})
    assert not _survives("Текст [PERSON_1] и [ORGANIZATION_2].", pattern)
