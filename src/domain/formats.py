"""Source format detection by *content*, not by the name the sender chose.

A filename is attacker-controlled metadata: ``report.docx`` may well be a
binary ``.doc``, and ``scan.pdf`` may be a zip. The extension is only used as
a cheap pre-download reject (``check_filename``); the authoritative decision
that picks a processing pipeline is made here, on the first bytes of the
downloaded payload - the same precedent the DOCX validator already sets when
it distinguishes a macro-enabled package from a plain one by inspecting
``[Content_Types].xml`` rather than trusting ``.docx`` vs ``.docm``.
"""

from __future__ import annotations

from enum import Enum

from src.domain.errors import UnsupportedFileError

# OLE2 Compound File Binary header - legacy binary Word (.doc), but also .xls,
# .ppt and a few others. Narrowing it further would mean parsing the OLE
# directory; instead the conversion step fails closed on anything LibreOffice
# Writer cannot turn into a wordprocessing document.
OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
ZIP_MAGIC = b"PK\x03\x04"
PDF_MAGIC = b"%PDF-"

# The PDF spec tolerates junk before ``%PDF-``; real-world readers scan the
# first KiB. Anything further in is not a PDF for our purposes.
_PDF_HEADER_WINDOW = 1024


class SourceFormat(str, Enum):
    DOCX = "docx"
    DOC = "doc"
    PDF = "pdf"

    @property
    def output_extension(self) -> str:
        """``.doc`` is always returned as ``.docx`` - see README."""
        return ".pdf" if self is SourceFormat.PDF else ".docx"


# Extensions accepted before the file is downloaded. Content still decides.
SUPPORTED_EXTENSIONS = (".docx", ".doc", ".pdf")


def detect_format(data: bytes) -> SourceFormat:
    """Classify the payload or reject it. Never raises on short/garbage input."""
    if not data:
        raise UnsupportedFileError(detail="empty")
    head = data[:_PDF_HEADER_WINDOW]
    if head.startswith(PDF_MAGIC) or PDF_MAGIC in head:
        return SourceFormat.PDF
    if data.startswith(OLE2_MAGIC):
        return SourceFormat.DOC
    if data.startswith(ZIP_MAGIC):
        # Structure/content types are verified later by the DOCX validator.
        return SourceFormat.DOCX
    raise UnsupportedFileError(detail="magic")
