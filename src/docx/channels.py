"""Attribute-level channels that can carry personal data outside the ``w:t`` text.

Word keeps free text and identifiers in many attributes: picture file names,
bookmark names and the references to them, legacy form-field defaults and
help texts, drop-down entries, and so on. This module only *finds* them (the
rewriter changes them, the verification re-checks them); it is deliberately a
list of known places, not a promise that every attribute of a DOCX is covered
(see README, *Known limitations*).
"""

from __future__ import annotations

import posixpath
import re

from lxml import etree

from src.docx.reader import SAFE_PARSER, W, DocxPackage

REL_NS = "{http://schemas.openxmlformats.org/package/2006/relationships}"
RELATIONSHIP = REL_NS + "Relationship"

OFFICE_NS = "urn:schemas-microsoft-com:office:office"
O_TITLE = "{%s}title" % OFFICE_NS
VML_NS = "urn:schemas-microsoft-com:vml"

BOOKMARK_START = W + "bookmarkStart"
HYPERLINK = W + "hyperlink"
ANCHOR = W + "anchor"
BOOKMARK_NAME = W + "name"
ALT_CHUNK = W + "altChunk"
FF_DATA = W + "ffData"
ALT_CHUNK_REL_SUFFIX = "/afchunk"

# Bookmarks Word generates itself (table of contents, cross references,
# hyperlink anchors, "go back" marker). Their numbers are random, not personal
# data, and renaming them would break the references Word keeps to them.
AUTO_BOOKMARK = re.compile(r"^_(Toc|Ref|Hlk|Hlt|GoBack|Bm)", re.IGNORECASE)

# Where legacy form fields and content controls keep free text.
FORM_TEXT_ATTRIBUTES = {
    W + "default": (W + "val",),
    W + "helpText": (W + "val",),
    W + "statusText": (W + "val",),
    W + "listEntry": (W + "val",),
    W + "listItem": (W + "displayText", W + "value"),
}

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
GENERIC_NAME = re.compile(r"^Object \d+$")


def is_auto_bookmark(name: str) -> bool:
    return bool(AUTO_BOOKMARK.match(name))


def iter_object_names(root: etree._Element) -> list[etree._Element]:
    """``wp:docPr`` / ``cNvPr`` elements with a ``name`` (often a picture file name)."""
    found = []
    for element in root.iter():
        if not isinstance(element.tag, str):
            continue
        qname = etree.QName(element)
        if qname.localname in ("docPr", "cNvPr") and qname.namespace in _DRAWING_NS:
            if element.get("name") is not None:
                found.append(element)
    return found


def iter_vml_titles(root: etree._Element) -> list[etree._Element]:
    """VML elements carrying ``o:title`` (the original file name of a picture)."""
    return [el for el in root.iter() if isinstance(el.tag, str) and el.get(O_TITLE) is not None]


def iter_form_text_attributes(root: etree._Element) -> list[tuple[etree._Element, str]]:
    found = []
    for element in root.iter():
        if not isinstance(element.tag, str):
            continue
        for attr in FORM_TEXT_ATTRIBUTES.get(element.tag, ()):
            if (element.get(attr) or "").strip():
                found.append((element, attr))
    return found


def iter_form_names(root: etree._Element) -> list[etree._Element]:
    """``w:name`` inside ``w:ffData`` (the legacy form field's own name)."""
    return [
        el
        for el in root.iter(BOOKMARK_NAME)
        if el.getparent() is not None
        and el.getparent().tag == FF_DATA
        and (el.get(W + "val") or "").strip()
    ]


def iter_bookmark_names(root: etree._Element) -> list[str]:
    """Names of non-automatic bookmarks and hyperlink anchors in this part."""
    names = []
    for element in root.iter(BOOKMARK_START):
        names.append(element.get(BOOKMARK_NAME) or "")
    for element in root.iter(HYPERLINK):
        names.append(element.get(ANCHOR) or "")
    return [n for n in names if n.strip() and not is_auto_bookmark(n)]


_AUTO_NAME_IN_TEXT = re.compile(r"_(?:Toc|Ref|Hlk|Hlt|GoBack|Bm)\w*", re.IGNORECASE)


def without_auto_bookmark_entities(text: str, entities: list) -> list:
    """Drop detections that lie inside a Word-generated bookmark name.

    ``PAGEREF _Toc7707083893`` holds a random bookmark number that may happen
    to pass a checksum; it is not personal data and must stay in step with the
    (unrenamed) bookmark.
    """
    spans = [(m.start(), m.end()) for m in _AUTO_NAME_IN_TEXT.finditer(text)]
    if not spans:
        return entities
    return [
        e for e in entities if not any(start <= e.start and e.end <= end for start, end in spans)
    ]


def replace_names_in_instruction(instruction: str, mapping: dict[str, str]) -> str:
    """Rename bookmark references inside a field code (``REF``, ``PAGEREF`` ...)."""
    for old, new in mapping.items():
        if old in instruction:
            instruction = re.sub(
                r"(?<![\w])" + re.escape(old) + r"(?![\w])", lambda _m, n=new: n, instruction
            )
    return instruction


def has_alt_chunk(package: DocxPackage) -> bool:
    for name in package.text_part_names():
        if package.parse(name).find(".//" + ALT_CHUNK) is not None:
            return True
    return bool(_alt_chunk_targets(package))


def _alt_chunk_targets(package: DocxPackage) -> list[tuple[str, str, str]]:
    """``(rels part, relationship id, target part)`` of every aFChunk relationship."""
    found = []
    for name in [n for n in package.parts if n.lower().endswith(".rels")]:
        try:
            root = etree.fromstring(package.parts[name], parser=SAFE_PARSER)
        except etree.XMLSyntaxError:
            continue
        base = posixpath.dirname(posixpath.dirname(name))  # word/_rels/x.rels -> word
        for element in root.iter(RELATIONSHIP):
            if (element.get("Type") or "").lower().endswith(ALT_CHUNK_REL_SUFFIX):
                target = element.get("Target") or ""
                if element.get("TargetMode") == "External":
                    continue
                path = target.lstrip("/") if target.startswith("/") else posixpath.normpath(
                    posixpath.join(base, target)
                )
                found.append((name, element.get("Id") or "", path))
    return found


def remove_alt_chunks(package: DocxPackage) -> int:
    """Remove ``w:altChunk`` elements, their relationships and their parts.

    The merged content (usually HTML) is *lost*; it is never read, so it could
    not be anonymized. Returns how many items were removed.
    """
    removed = 0
    for name in package.text_part_names():
        root = package.parse(name)
        elements = list(root.iter(ALT_CHUNK))
        if not elements:
            continue
        for element in elements:
            element.getparent().remove(element)
            removed += 1
        package.replace_xml(name, root)

    targets = _alt_chunk_targets(package)
    for rels_name, rel_id, part in targets:
        package.parts.pop(part, None)
        package.order = [n for n in package.order if n != part]
        root = etree.fromstring(package.parts[rels_name], parser=SAFE_PARSER)
        for element in list(root.iter(RELATIONSHIP)):
            if element.get("Id") == rel_id:
                root.remove(element)
        package.replace_xml(rels_name, root)
        removed += 1
    return removed
