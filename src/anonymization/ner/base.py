"""NER provider abstraction."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from src.domain.entities import DetectedEntity


@runtime_checkable
class NerProvider(Protocol):
    name: str

    def analyze(self, text: str) -> list[DetectedEntity]: ...


def build_ner_provider(provider: str, model_path: str | None = None) -> NerProvider:
    """Factory selected by the ``NER_PROVIDER`` setting."""
    if provider == "local":
        from src.anonymization.ner.local_ru import RussianLocalNerProvider

        return RussianLocalNerProvider(model_path=model_path)
    if provider == "local_multilingual":
        from src.anonymization.ner.multilingual import MultilingualNerProvider

        return MultilingualNerProvider(model_path=model_path)
    raise ValueError(f"unsupported NER provider: {provider!r}")
