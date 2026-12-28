"""docProps sanitisation."""

from __future__ import annotations

from lxml import etree

from src.docx.reader import SAFE_PARSER, DocxPackage

CORE_PART = "docProps/core.xml"
APP_PART = "docProps/app.xml"
CUSTOM_PART = "docProps/custom.xml"

DC = "{http://purl.org/dc/elements/1.1/}"
CP = "{http://schemas.openxmlformats.org/package/2006/metadata/core-properties}"
DCTERMS = "{http://purl.org/dc/terms/}"
EP = "{http://schemas.openxmlformats.org/officeDocument/2006/extended-properties}"

# Always scrubbed: they carry author identity.
CORE_IDENTITY_TAGS = (DC + "creator", CP + "lastModifiedBy", CP + "lastPrinted")
# Scrubbed when SANITIZE_METADATA_TITLES is on: may contain client/case names.
CORE_CONTENT_TAGS = (
    DC + "title",
    DC + "subject",
    DC + "description",
    CP + "keywords",
    CP + "category",
    CP + "contentStatus",
)
APP_TAGS = (EP + "Company", EP + "Manager")


def sanitize(package: DocxPackage, scrub_titles: bool = True) -> int:
    """Blank out identifying metadata. Returns the number of scrubbed fields."""
    scrubbed = 0
    scrubbed += _scrub_core(package, scrub_titles)
    scrubbed += _scrub_app(package)
    scrubbed += _scrub_custom(package)
    return scrubbed


def _scrub_core(package: DocxPackage, scrub_titles: bool) -> int:
    if not package.has(CORE_PART):
        return 0
    root = etree.fromstring(package.parts[CORE_PART], parser=SAFE_PARSER)
    tags = set(CORE_IDENTITY_TAGS)
    if scrub_titles:
        tags |= set(CORE_CONTENT_TAGS)
    count = 0
    for element in list(root):
        if element.tag in tags and (element.text or ""):
            element.text = ""
            count += 1
    package.replace_xml(CORE_PART, root)
    return count


def _scrub_app(package: DocxPackage) -> int:
    if not package.has(APP_PART):
        return 0
    root = etree.fromstring(package.parts[APP_PART], parser=SAFE_PARSER)
    count = 0
    for element in list(root):
        if element.tag in APP_TAGS and (element.text or ""):
            element.text = ""
            count += 1
    package.replace_xml(APP_PART, root)
    return count


def _scrub_custom(package: DocxPackage) -> int:
    """Custom document properties are dropped entirely (arbitrary user data)."""
    if not package.has(CUSTOM_PART):
        return 0
    root = etree.fromstring(package.parts[CUSTOM_PART], parser=SAFE_PARSER)
    count = 0
    for element in list(root):
        root.remove(element)
        count += 1
    package.replace_xml(CUSTOM_PART, root)
    return count
