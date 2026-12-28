"""The PDF offset<->geometry map: the PDF analogue of ``test_text_map.py``."""

from __future__ import annotations

import pytest

pytest.importorskip("pymupdf", reason="PyMuPDF (the optional pdf extra) is not installed")

import pdf_builder as pfx  # noqa: E402
from src.pdf._fitz import fitz  # noqa: E402
from src.pdf.text_map import build_page_map  # noqa: E402


def _map_of(lines: list[str]):
    data = pfx.simple_pdf([lines])
    document = fitz.open(stream=data, filetype="pdf")
    try:
        return build_page_map(document[0])
    finally:
        document.close()


def test_every_word_span_indexes_back_to_itself():
    page_map = _map_of(["Alpha beta gamma", "delta epsilon"])
    for word in page_map.words:
        assert page_map.text[word.start : word.end].strip()
        assert " " not in page_map.text[word.start : word.end]


def test_words_are_joined_in_reading_order():
    page_map = _map_of(["Alpha beta gamma"])
    assert "Alpha beta gamma" in page_map.text


def test_lines_are_separated_so_sentences_do_not_run_together():
    page_map = _map_of(["First line", "Second line"])
    assert "\n" in page_map.text
    assert "lineSecond" not in page_map.text


def test_rects_for_covers_exactly_the_overlapping_words():
    page_map = _map_of(["Alpha beta gamma"])
    index = page_map.text.index("beta")
    rects = page_map.rects_for(index, index + len("beta"))
    assert len(rects) == 1

    # A span covering two words yields both boxes - which is what makes a
    # multi-word PERSON match black out all of its words.
    start = page_map.text.index("Alpha")
    rects = page_map.rects_for(start, start + len("Alpha beta"))
    assert len(rects) == 2


def test_rects_for_ignores_empty_and_inverted_spans():
    page_map = _map_of(["Alpha beta"])
    assert page_map.rects_for(3, 3) == []
    assert page_map.rects_for(5, 2) == []


def test_an_empty_page_maps_to_an_empty_string():
    document = fitz.open()
    document.new_page()
    try:
        page_map = build_page_map(document[0])
    finally:
        document.close()
    assert page_map.text == ""
    assert page_map.char_count == 0
    assert page_map.rects_for(0, 10) == []


def test_a_wrapped_line_is_not_a_new_paragraph():
    full = "The Supplier delivers the goods to the warehouse of Blue"
    page_map = _map_of([full, "Sky Capital Inc. in Oslo.", "Short heading", "Another paragraph"])
    assert "of Blue\nSky Capital" in page_map.text
    assert "in Oslo.\n\nShort heading\n\nAnother" in page_map.text
