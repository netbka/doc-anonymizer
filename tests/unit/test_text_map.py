"""Offset mapping between the logical paragraph text and the w:r/w:t runs."""

from __future__ import annotations

from lxml import etree

from src.docx.text_map import build_part_maps
from src.domain.entities import Replacement

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _doc(*paragraph_runs: list[str]) -> etree._Element:
    body = "".join(
        "<w:p>" + "".join(f"<w:r><w:t>{run}</w:t></w:r>" for run in runs) + "</w:p>"
        for runs in paragraph_runs
    )
    return etree.fromstring(
        f'<w:document xmlns:w="{W_NS}"><w:body>{body}</w:body></w:document>'.encode()
    )


def test_logical_text_concatenates_runs():
    maps = build_part_maps(_doc(["Ива", "нов ", "Иван"]))
    assert maps[0].text == "Иванов Иван"
    assert [(s.start, s.end) for s in maps[0].segments] == [(0, 3), (3, 7), (7, 11)]


def test_replacement_inside_one_run():
    root = _doc(["Директор Иванов подписал"])
    text_map = build_part_maps(root)[0]
    text_map.apply([Replacement(9, 15, "[PERSON_1]")])
    assert text_map.segments[0].node.text == "Директор [PERSON_1] подписал"


def test_replacement_spanning_runs_collapses_into_first():
    root = _doc(["Ива", "нов ", "Иван", " подписал"])
    text_map = build_part_maps(root)[0]
    text_map.apply([Replacement(0, 11, "[PERSON_1]")])
    texts = [s.node.text for s in text_map.segments]
    assert texts == ["[PERSON_1]", "", "", " подписал"]
    # runs themselves survive, only their text changed
    assert len(root.findall(f".//{{{W_NS}}}r")) == 4


def test_multiple_replacements_in_one_paragraph():
    root = _doc(["Иванов и Петров"])
    text_map = build_part_maps(root)[0]
    text_map.apply([Replacement(0, 6, "[PERSON_1]"), Replacement(9, 15, "[PERSON_2]")])
    assert text_map.segments[0].node.text == "[PERSON_1] и [PERSON_2]"


def test_xml_space_preserve_is_set():
    root = _doc(["Иванов "])
    text_map = build_part_maps(root)[0]
    text_map.apply([Replacement(0, 6, "[PERSON_1]")])
    assert text_map.segments[0].node.get("{http://www.w3.org/XML/1998/namespace}space") == "preserve"
