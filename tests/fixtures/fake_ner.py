"""Deterministic stand-in for the natasha NER provider (no model needed)."""

from __future__ import annotations

from src.domain.entities import DetectedEntity, Priority


class FakeNerProvider:
    """Matches a fixed vocabulary of surfaces; mirrors :class:`NerProvider`."""

    name = "fake"

    def __init__(
        self,
        vocabulary: dict[str, str] | None = None,
        normals: dict[str, str] | None = None,
    ) -> None:
        self.vocabulary = vocabulary or {}
        self.normals = normals or {}

    def warmup(self) -> None:
        return None

    def analyze(self, text: str) -> list[DetectedEntity]:
        found: list[DetectedEntity] = []
        for surface, entity_type in self.vocabulary.items():
            start = 0
            while True:
                index = text.find(surface, start)
                if index < 0:
                    break
                found.append(
                    DetectedEntity(
                        start=index,
                        end=index + len(surface),
                        entity_type=entity_type,
                        score=0.9,
                        text=surface,
                        priority=Priority.NER,
                        normalized=self.normals.get(surface, surface),
                        recognizer="fake",
                    )
                )
                start = index + len(surface)
        return found
