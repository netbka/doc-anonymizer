"""Overlap resolution between recognizer hits.

Priority order (highest first):
    validated structured > custom structured > NER > generic.
Within the same priority the longest span wins, then the highest score.
"""

from __future__ import annotations

from src.domain.entities import DetectedEntity

def resolve(entities: list[DetectedEntity]) -> list[DetectedEntity]:
    if not entities:
        return []

    deduped: dict[tuple[int, int, str], DetectedEntity] = {}
    for entity in entities:
        key = (entity.start, entity.end, entity.entity_type)
        current = deduped.get(key)
        if current is None or (entity.priority, entity.score) > (current.priority, current.score):
            deduped[key] = entity

    ordered = sorted(
        deduped.values(),
        key=lambda e: (-int(e.priority), -(e.end - e.start), -e.score, e.start),
    )

    accepted: list[DetectedEntity] = []
    for entity in ordered:
        if any(entity.start < kept.end and kept.start < entity.end for kept in accepted):
            continue
        accepted.append(entity)

    accepted.sort(key=lambda e: e.start)
    return accepted
