"""English NER provider backed by spaCy's ``en_core_web_sm`` (fully offline).

The model wheel is a pinned, direct pip dependency (see pyproject.toml) that
is installed at Docker *build* time, exactly like natasha's bundled navec/
slovnet weights - nothing is fetched at runtime.
"""

from __future__ import annotations

import threading

from src.anonymization.ner.chunking import MAX_CHARS_PER_CALL, split_into_chunks
from src.domain.entities import DetectedEntity, Priority

# spaCy's small English model does not expose calibrated per-entity scores.
_NER_CONFIDENCE = 0.82

_TAG_MAP = {
    "PERSON": "PERSON",
    "ORG": "ORGANIZATION",
    "GPE": "LOCATION",
    "LOC": "LOCATION",
    "FAC": "LOCATION",
}

_lock = threading.Lock()
_nlp = None


def _get_pipeline():
    global _nlp
    if _nlp is None:
        with _lock:
            if _nlp is None:
                import spacy

                # Only the NER component is needed; disabling the rest (parser,
                # lemmatizer, tagger, attribute_ruler) is a large speedup on
                # long documents and they are never used here.
                nlp = spacy.load(
                    "en_core_web_sm",
                    disable=["parser", "lemmatizer", "tagger", "attribute_ruler"],
                )
                _nlp = nlp
    return _nlp


class EnglishLocalNerProvider:
    """Detects PERSON / ORGANIZATION / LOCATION using spaCy."""

    name = "local_en"

    def warmup(self) -> None:
        _get_pipeline()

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
        nlp = _get_pipeline()
        doc = nlp(text)
        entities: list[DetectedEntity] = []
        for ent in doc.ents:
            entity_type = _TAG_MAP.get(ent.label_)
            if entity_type is None:
                continue
            entities.append(
                DetectedEntity(
                    start=ent.start_char,
                    end=ent.end_char,
                    entity_type=entity_type,
                    score=_NER_CONFIDENCE,
                    text=ent.text,
                    priority=Priority.NER,
                    recognizer="spacy",
                )
            )
        return entities
