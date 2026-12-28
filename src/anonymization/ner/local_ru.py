"""Local Russian NER provider backed by `natasha` (fully offline).

The navec embeddings and the slovnet NER/morph weights ship *inside* the
``natasha`` wheel (``natasha/data/**``), so nothing is downloaded at runtime.
``NER_MODEL_PATH`` is honoured when it points at a directory containing the
same ``.tar`` archives (useful when vendoring models into the image), otherwise
the packaged ones are used.
"""

from __future__ import annotations

import os
import threading

from src.anonymization.ner.chunking import MAX_CHARS_PER_CALL, split_into_chunks
from src.domain.entities import DetectedEntity, Priority

# natasha tag -> our entity type
_TAG_MAP = {
    "PER": "PERSON",
    "ORG": "ORGANIZATION",
    "LOC": "LOCATION",
}

# natasha does not expose calibrated probabilities; a fixed, configurable-by-
# threshold confidence is used instead.
_NER_CONFIDENCE = 0.85

_lock = threading.Lock()
_pipeline = None


class _Pipeline:
    __slots__ = ("segmenter", "morph_vocab", "morph_tagger", "ner_tagger")

    def __init__(self, model_path: str | None) -> None:
        from natasha import (  # imported lazily: heavy module
            MorphVocab,
            NewsEmbedding,
            NewsMorphTagger,
            NewsNERTagger,
            Segmenter,
        )

        emb = _load_embedding(model_path, NewsEmbedding)
        self.segmenter = Segmenter()
        self.morph_vocab = MorphVocab()
        self.morph_tagger = NewsMorphTagger(emb)
        self.ner_tagger = NewsNERTagger(emb)


def _load_embedding(model_path: str | None, news_embedding_cls):
    """Use a vendored navec archive when present, otherwise the packaged one."""
    if model_path:
        candidate = os.path.join(model_path, "navec_news_v1_1B_250K_300d_100q.tar")
        if os.path.isfile(candidate):
            from navec import Navec

            return Navec.load(candidate)
    return news_embedding_cls()


def _get_pipeline(model_path: str | None) -> _Pipeline:
    global _pipeline
    if _pipeline is None:
        with _lock:
            if _pipeline is None:
                _pipeline = _Pipeline(model_path)
    return _pipeline


class RussianLocalNerProvider:
    """Detects PERSON / ORGANIZATION / LOCATION using natasha."""

    name = "local"

    def __init__(self, model_path: str | None = None) -> None:
        self._model_path = model_path or None

    def warmup(self) -> None:
        _get_pipeline(self._model_path)

    def analyze(self, text: str) -> list[DetectedEntity]:
        if not text or not text.strip():
            return []
        if len(text) > MAX_CHARS_PER_CALL:
            return self._analyze_chunked(text)
        return self._analyze_bounded(text)

    def _analyze_chunked(self, text: str) -> list[DetectedEntity]:
        entities: list[DetectedEntity] = []
        for offset, chunk in split_into_chunks(text, MAX_CHARS_PER_CALL):
            for entity in self._analyze_bounded(chunk):
                entity.start += offset
                entity.end += offset
                entities.append(entity)
        return entities

    def _analyze_bounded(self, text: str) -> list[DetectedEntity]:
        """Run the natasha pipeline on a single call-sized piece of text."""
        from natasha import Doc

        pipeline = _get_pipeline(self._model_path)
        doc = Doc(text)
        doc.segment(pipeline.segmenter)
        doc.tag_morph(pipeline.morph_tagger)
        for token in doc.tokens:
            token.lemmatize(pipeline.morph_vocab)
        doc.tag_ner(pipeline.ner_tagger)

        entities: list[DetectedEntity] = []
        for span in doc.spans:
            entity_type = _TAG_MAP.get(span.type)
            if entity_type is None:
                continue
            normalized = None
            try:
                span.normalize(pipeline.morph_vocab)
                normalized = span.normal
            except Exception:  # pragma: no cover - normalisation is best effort
                normalized = None
            entities.append(
                DetectedEntity(
                    start=span.start,
                    end=span.stop,
                    entity_type=entity_type,
                    score=_NER_CONFIDENCE,
                    text=span.text,
                    priority=Priority.NER,
                    normalized=normalized,
                    recognizer="natasha",
                )
            )
        return entities
