"""Logical text <-> OOXML run offset mapping.

Word splits one logical phrase across many ``<w:r>`` runs (spell-check state,
rsids, formatting). To detect entities reliably we build a single logical
string per paragraph, remember which ``<w:t>`` node each character came from,
and later write replacements back into those same nodes — so every run keeps its
own ``<w:rPr>``, hyperlinks stay intact and nothing is rebuilt from scratch.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from lxml import etree

from src.docx.reader import W
from src.domain.entities import Replacement

XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"

T = W + "t"
P = W + "p"
TXBX = W + "txbxContent"
DEL_TEXT = W + "delText"
_PARAGRAPH_PROPERTIES = W + "pPr"
INSTR_TEXT = W + "instrText"

# Separators Word draws between runs. They are part of what the reader sees, so
# without them "2." + tab + "SALE" reads as the host name "2.SALE".
_SEPARATORS = {W + "tab": "\t", W + "ptab": "\t", W + "br": "\n", W + "cr": "\n"}


@dataclass(slots=True)
class Segment:
    node: etree._Element
    start: int
    end: int


@dataclass(slots=True)
class ParagraphTextMap:
    """Logical text of a single paragraph plus the offsets of its ``w:t`` nodes."""

    paragraph: etree._Element
    text: str = ""
    segments: list[Segment] = field(default_factory=list)

    def apply(self, replacements: list[Replacement]) -> int:
        """Write ``replacements`` (sorted, non-overlapping) back into the runs.

        A replacement spanning several runs is collapsed into the first affected
        run (keeping that run's formatting); the covered text is removed from the
        following runs, but the runs themselves are never deleted so run-level
        ``rPr`` / hyperlink structure stays valid.
        """
        if not replacements:
            return 0
        replacements = sorted(replacements, key=lambda r: r.start)
        applied = 0
        written: set[int] = set()
        for segment in self.segments:
            overlapping = [
                r for r in replacements if r.start < segment.end and segment.start < r.end
            ]
            if not overlapping:
                continue
            pieces: list[str] = []
            cursor = segment.start
            for replacement in overlapping:
                begin = max(replacement.start, segment.start)
                if begin > cursor:
                    pieces.append(self.text[cursor:begin])
                if id(replacement) not in written:
                    pieces.append(replacement.value)
                    written.add(id(replacement))
                    applied += 1
                cursor = min(replacement.end, segment.end)
            if cursor < segment.end:
                pieces.append(self.text[cursor : segment.end])
            new_text = "".join(pieces)
            segment.node.text = new_text
            segment.node.set(XML_SPACE, "preserve")
        return applied


def _own_text_nodes(paragraph: etree._Element) -> list[etree._Element]:
    """``w:t`` and separator nodes belonging to this paragraph, not to a nested one.

    Nested paragraphs live inside ``w:txbxContent`` (text boxes) and table cells;
    they are visited separately by :func:`iter_paragraphs`.
    """
    nodes: list[etree._Element] = []

    def walk(element: etree._Element) -> None:
        for child in element:
            tag = child.tag
            if not isinstance(tag, str):
                continue  # comments / processing instructions
            if tag == P or tag == TXBX:
                continue
            if tag == T or tag in _SEPARATORS:
                nodes.append(child)
                continue
            if tag == _PARAGRAPH_PROPERTIES:
                continue  # w:tabs/w:tab there are tab *stops*, not characters
            walk(child)

    walk(paragraph)
    return nodes


def iter_paragraphs(root: etree._Element) -> list[etree._Element]:
    """Every ``w:p`` in the part, including table cells, nested tables, text boxes."""
    return [el for el in root.iter(P)]


def build_paragraph_map(paragraph: etree._Element) -> ParagraphTextMap:
    nodes = _own_text_nodes(paragraph)
    chunks: list[str] = []
    segments: list[Segment] = []
    cursor = 0
    for node in nodes:
        separator = _SEPARATORS.get(node.tag)
        if separator is not None:
            chunks.append(separator)
            cursor += len(separator)
            continue
        value = node.text or ""
        segments.append(Segment(node=node, start=cursor, end=cursor + len(value)))
        chunks.append(value)
        cursor += len(value)
    return ParagraphTextMap(paragraph=paragraph, text="".join(chunks), segments=segments)


def build_part_maps(root: etree._Element) -> list[ParagraphTextMap]:
    maps = [build_paragraph_map(p) for p in iter_paragraphs(root)]
    return [m for m in maps if m.segments and m.text.strip()]


def part_logical_texts(root: etree._Element) -> list[str]:
    """Logical text per paragraph — used by the verification pass."""
    return [m.text for m in build_part_maps(root)]


def iter_instruction_nodes(root: etree._Element) -> list[etree._Element]:
    """``w:instrText`` nodes (Word field codes).

    Field instructions are *not* part of the paragraph's visible text, but they
    routinely embed real data — ``HYPERLINK "mailto:ivanov@..."``,
    ``MERGEFIELD``, ``DOCPROPERTY`` — so they are anonymised separately instead
    of being merged into the ``w:t`` offset map (which would corrupt the mapping
    between visible text and runs).
    """
    return [el for el in root.iter(INSTR_TEXT) if (el.text or "").strip()]


FLD_SIMPLE = W + "fldSimple"
FLD_INSTR_ATTR = W + "instr"

# Drawing / VML properties whose attributes hold free text that Word shows as
# alt text, titles or tooltips. They are not part of the w:t paragraph text.
_DRAWING_NS = (
    "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
    "http://schemas.openxmlformats.org/drawingml/2006/picture",
    "http://schemas.openxmlformats.org/drawingml/2006/main",
    "http://schemas.microsoft.com/office/word/2010/wordprocessingShape",
    "http://schemas.microsoft.com/office/word/2010/wordprocessingGroup",
    "http://schemas.microsoft.com/office/word/2010/wordprocessingCanvas",
    "http://schemas.microsoft.com/office/drawing/2010/main",
    "http://schemas.openxmlformats.org/drawingml/2006/chartDrawing",
    "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing",
)
_DRAWING_ELEMENTS = {"docPr", "cNvPr"}
_DRAWING_ATTRS = ("descr", "title")
_VML_NS = "urn:schemas-microsoft-com:vml"
_VML_ATTRS = ("alt", "title")
_TOOLTIP_ELEMENTS = {"hlinkClick", "hlinkHover"}


def iter_alt_text_attributes(root: etree._Element) -> list[tuple[etree._Element, str]]:
    """``(element, attribute)`` pairs holding alt text / titles / tooltips.

    ``wp:docPr`` and ``pic:cNvPr`` (and every other drawing ``cNvPr``) carry
    ``descr`` and ``title``; VML shapes carry ``alt`` and ``title``; DrawingML
    hyperlinks carry ``tooltip``; ``w:hyperlink`` carries ``w:tooltip``.
    Only non-empty values are returned.
    """
    found: list[tuple[etree._Element, str]] = []
    for element in root.iter():
        if not isinstance(element.tag, str):
            continue
        qname = etree.QName(element)
        local, ns = qname.localname, qname.namespace
        attrs: tuple[str, ...] = ()
        if local in _DRAWING_ELEMENTS and ns in _DRAWING_NS:
            attrs = _DRAWING_ATTRS
        elif ns == _VML_NS:
            attrs = _VML_ATTRS
        elif local in _TOOLTIP_ELEMENTS and ns in _DRAWING_NS:
            attrs = ("tooltip",)
        elif element.tag == W + "hyperlink":
            attrs = (W + "tooltip",)
        for attr in attrs:
            if (element.get(attr) or "").strip():
                found.append((element, attr))
    return found


def iter_field_instruction_attributes(root: etree._Element) -> list[etree._Element]:
    """``w:fldSimple`` elements with a non-empty ``w:instr`` attribute.

    Same content as ``w:instrText`` field codes, but kept in an attribute.
    """
    return [el for el in root.iter(FLD_SIMPLE) if (el.get(FLD_INSTR_ATTR) or "").strip()]


# Attributes that hold identifiers or free labels rather than layout values:
# bookmark names, document variables, content-control aliases and tags. They are
# anonymised with the pattern-only recognizers (and re-checked by verification).
_NAME_ATTRIBUTES = {
    W + "docVar": (W + "name", W + "val"),
    W + "alias": (W + "val",),
    W + "tag": (W + "val",),
}


def iter_label_attributes(root: etree._Element) -> list[tuple[etree._Element, str]]:
    """``(element, attribute)`` pairs for bookmark names, docVars, sdt alias/tag."""
    found: list[tuple[etree._Element, str]] = []
    for element in root.iter():
        if not isinstance(element.tag, str):
            continue
        for attr in _NAME_ATTRIBUTES.get(element.tag, ()):
            if (element.get(attr) or "").strip():
                found.append((element, attr))
    return found
