"""In-memory DOCX package: safe XML parsing, part enumeration, repacking.

Everything stays in RAM (`bytes` / `BytesIO`); no temporary files are created.
"""

from __future__ import annotations

import io
import posixpath
import re
import zipfile
from dataclasses import dataclass, field

from lxml import etree

from src.docx.validator import ZipLimits, validate_container
from src.domain.errors import InvalidDocxError

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W = "{%s}" % W_NS
NSMAP = {"w": W_NS}

# XXE hardening: no entity resolution, no DTD loading, no network access.
SAFE_PARSER = etree.XMLParser(
    resolve_entities=False,
    no_network=True,
    load_dtd=False,
    dtd_validation=False,
    huge_tree=False,
    recover=False,
)

MAIN_PART = "word/document.xml"
_HEADER_RE = re.compile(r"^word/header\d*\.xml$")
_FOOTER_RE = re.compile(r"^word/footer\d*\.xml$")
_EXTRA_TEXT_PARTS = (
    "word/comments.xml",
    "word/commentsExtended.xml",
    "word/footnotes.xml",
    "word/endnotes.xml",
    "word/glossary/document.xml",
)


@dataclass(slots=True)
class DocxPackage:
    """A mutable, in-memory representation of a .docx package."""

    parts: dict[str, bytes]
    order: list[str] = field(default_factory=list)

    # -- construction -------------------------------------------------------
    @classmethod
    def from_bytes(cls, data: bytes, limits: ZipLimits) -> "DocxPackage":
        archive = validate_container(data, limits)
        parts: dict[str, bytes] = {}
        order: list[str] = []
        try:
            for info in archive.infolist():
                if info.is_dir():
                    continue
                parts[info.filename] = archive.read(info.filename)
                order.append(info.filename)
        except (zipfile.BadZipFile, RuntimeError, EOFError) as exc:
            raise InvalidDocxError(detail="read_failed") from exc
        finally:
            archive.close()
        return cls(parts=parts, order=order)

    # -- queries ------------------------------------------------------------
    @property
    def names(self) -> list[str]:
        return list(self.order)

    def has(self, name: str) -> bool:
        return name in self.parts

    def text_part_names(self) -> list[str]:
        """Parts whose w:t nodes must be anonymised."""
        names = [MAIN_PART]
        names += sorted(n for n in self.order if _HEADER_RE.match(n))
        names += sorted(n for n in self.order if _FOOTER_RE.match(n))
        names += [n for n in _EXTRA_TEXT_PARTS if n in self.parts]
        seen: set[str] = set()
        return [n for n in names if n in self.parts and not (n in seen or seen.add(n))]

    def xml_part_names(self) -> list[str]:
        return [n for n in self.order if n.lower().endswith(".xml")]

    def parse(self, name: str) -> etree._Element:
        # OOXML parts never carry a DTD; one being present means someone is
        # probing for XXE / billion-laughs, so the document is refused.
        if b"<!DOCTYPE" in self.parts.get(name, b""):
            raise InvalidDocxError(detail="doctype")
        try:
            return etree.fromstring(self.parts[name], parser=SAFE_PARSER)
        except (etree.XMLSyntaxError, KeyError, ValueError) as exc:
            raise InvalidDocxError(detail="xml_parse") from exc

    def replace_xml(self, name: str, root: etree._Element) -> None:
        self.parts[name] = etree.tostring(
            root, xml_declaration=True, encoding="UTF-8", standalone=True
        )

    # -- mutation -----------------------------------------------------------
    def remove_parts_with_prefix(self, prefix: str) -> list[str]:
        """Drop parts (and their relationships / content-type overrides).

        Used for ``customXml/``: those parts are an arbitrary application data
        store that cannot be anonymised reliably, so they are removed outright
        instead of rejecting every document that Word happens to create.
        """
        prefix = prefix.lower()
        removed = [name for name in list(self.parts) if name.lower().startswith(prefix)]
        if not removed:
            return []
        for name in removed:
            self.parts.pop(name, None)
        removed_set = set(removed)
        self.order = [name for name in self.order if name not in removed_set]
        self._prune_relationships(prefix)
        self._prune_content_types(removed)
        return removed

    def _prune_relationships(self, prefix: str) -> None:
        rel_ns = "{http://schemas.openxmlformats.org/package/2006/relationships}"
        for name in [n for n in self.parts if n.lower().endswith(".rels")]:
            try:
                root = etree.fromstring(self.parts[name], parser=SAFE_PARSER)
            except etree.XMLSyntaxError:
                continue
            changed = False
            for element in list(root):
                if element.tag != rel_ns + "Relationship":
                    continue
                raw_target = (element.get("Target") or "").replace("\\", "/")
                target = raw_target.lstrip("./").lower()
                # Targets are relative to the part that owns the .rels file.
                base = posixpath.dirname(posixpath.dirname(name))
                resolved = (
                    raw_target.lstrip("/")
                    if raw_target.startswith("/")
                    else posixpath.normpath(posixpath.join(base, raw_target))
                ).lower()
                if (
                    target.startswith(prefix)
                    or ("/" + prefix) in target
                    or resolved.startswith(prefix)
                ):
                    root.remove(element)
                    changed = True
            if changed:
                self.replace_xml(name, root)

    def _prune_content_types(self, removed: list[str]) -> None:
        name = "[Content_Types].xml"
        if name not in self.parts:
            return
        ct_ns = "{http://schemas.openxmlformats.org/package/2006/content-types}"
        try:
            root = etree.fromstring(self.parts[name], parser=SAFE_PARSER)
        except etree.XMLSyntaxError:
            return
        dropped = {"/" + part for part in removed}
        changed = False
        for element in list(root):
            if element.tag == ct_ns + "Override" and (element.get("PartName") or "") in dropped:
                root.remove(element)
                changed = True
        if changed:
            self.replace_xml(name, root)

    # -- serialisation ------------------------------------------------------
    def to_bytes(self) -> bytes:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as out:
            for name in self.order:
                if name in self.parts:
                    out.writestr(name, self.parts[name])
            for name in self.parts:
                if name not in self.order:
                    out.writestr(name, self.parts[name])
        return buffer.getvalue()


def extract_all_text(data: bytes, limits: ZipLimits) -> dict[str, list[str]]:
    """Return ``part name -> [each element's own text/tail]`` for every XML part.

    Used by the verification pass; attribute values are intentionally excluded
    (they carry ids/measurements, not visible document text). Fragments are
    kept *separate* rather than joined into one string per part: a property
    bag like ``docProps/app.xml`` can hold many short, unrelated numeric
    values side by side (e.g. a table-of-contents' heading count next to a
    heading title), and concatenating them can accidentally assemble a
    digit sequence that only coincidentally matches a structured pattern -
    joining would manufacture a leak that was never actually there.
    """
    package = DocxPackage.from_bytes(data, limits)
    out: dict[str, list[str]] = {}
    for name in package.xml_part_names():
        try:
            root = etree.fromstring(package.parts[name], parser=SAFE_PARSER)
        except etree.XMLSyntaxError:
            continue
        fragments: list[str] = []
        for element in root.iter():
            if element.text and element.text.strip():
                fragments.append(element.text)
            if element.tail and element.tail.strip():
                fragments.append(element.tail)
        out[name] = fragments
    return out
