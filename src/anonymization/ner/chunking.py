"""Shared call-size bounding for the local NER providers.

Both the natasha (Russian) and spaCy (English) pipelines degrade badly on
very long inputs (a whole multi-page contract squeezed into one <w:p> without
proper paragraph breaks can take minutes on a single call, pegging a CPU core
and starving the per-job timeout of any chance to fail fast). Every provider
caps the text handed to a single call and, above that, splits on sentence
boundaries (cheap, rule-based ``razdel`` - language-agnostic enough for
bounding purposes even though it is tuned for Russian) so worst-case latency
stays bounded regardless of how a document is laid out or which language it
is in.
"""

from __future__ import annotations

import os

MAX_CHARS_PER_CALL = int(os.environ.get("NER_MAX_CHARS_PER_CALL", "4000"))


def split_into_chunks(text: str, max_chars: int) -> list[tuple[int, str]]:
    """Greedily pack sentences into <= ``max_chars`` pieces.

    Splitting on sentence boundaries (rather than a blind character slice)
    avoids cutting a name or number in half at a chunk edge, which would
    otherwise let a span straddling the cut evade detection entirely.
    A single sentence longer than ``max_chars`` is still hard-sliced as a
    last resort so one degenerate sentence cannot defeat the whole cap.
    """
    from razdel import sentenize

    sentences = list(sentenize(text))
    if not sentences:
        return [(0, text)]

    chunks: list[tuple[int, str]] = []
    chunk_start = sentences[0].start
    chunk_end = chunk_start
    for sentence in sentences:
        if sentence.stop - chunk_start > max_chars and chunk_end > chunk_start:
            chunks.append((chunk_start, text[chunk_start:chunk_end]))
            chunk_start = sentence.start
        chunk_end = sentence.stop
        while sentence.stop - chunk_start > max_chars:
            # A single sentence alone exceeds the cap: hard-slice it.
            cut = chunk_start + max_chars
            chunks.append((chunk_start, text[chunk_start:cut]))
            chunk_start = cut
    chunks.append((chunk_start, text[chunk_start:chunk_end]))
    return [(start, piece) for start, piece in chunks if piece]
