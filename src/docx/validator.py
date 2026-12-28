"""Container-level DOCX/zip validation. Runs *before* any XML is parsed."""

from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass

from src.domain.errors import FileTooLargeError, InvalidDocxError, UnsupportedFileError
from src.domain.formats import SUPPORTED_EXTENSIONS

DOCX_EXTENSION = ".docx"
UNSUPPORTED_EXTENSIONS = (
    ".docm", ".dot", ".dotm", ".xls", ".xlsx", ".xlsm",
    ".ppt", ".pptx", ".rtf", ".odt", ".zip", ".rar", ".7z", ".txt",
    ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tiff", ".heic",
)

WORDPROCESSING_CT = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
)
MACRO_CT_MARKERS = (
    "application/vnd.ms-word.document.macroEnabled.main+xml",
    "application/vnd.ms-word.template.macroEnabledTemplate.main+xml",
    "application/vnd.ms-office.vbaProject",
)

REQUIRED_ENTRIES = ("[Content_Types].xml", "word/document.xml")


@dataclass(slots=True)
class ZipLimits:
    max_uncompressed_bytes: int
    max_entries: int
    max_compression_ratio: int


def check_filename(filename: str) -> None:
    """Cheap pre-download reject by extension.

    Only an optimisation and a courtesy to the sender: the real, authoritative
    decision is taken on the downloaded bytes by
    :func:`src.domain.formats.detect_format`, because a filename is
    attacker-controlled.
    """
    lowered = (filename or "").lower()
    if lowered.endswith(SUPPORTED_EXTENSIONS):
        return
    raise UnsupportedFileError(detail="extension")


def check_size(size: int, max_bytes: int) -> None:
    if size is None:
        return
    if size > max_bytes:
        raise FileTooLargeError(detail="size")


def validate_container(data: bytes, limits: ZipLimits) -> zipfile.ZipFile:
    """Validate the zip structure and return an open, safe ZipFile."""
    if len(data) < 22:  # smaller than an empty zip EOCD record
        raise InvalidDocxError(detail="too_small")
    if data[:2] != b"PK":
        raise InvalidDocxError(detail="not_zip")

    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise InvalidDocxError(detail="bad_zip") from exc

    infos = archive.infolist()
    if len(infos) > limits.max_entries:
        raise InvalidDocxError(detail="too_many_entries")

    total_uncompressed = 0
    for info in infos:
        name = info.filename
        if name.startswith("/") or name.startswith("\\") or ".." in name.replace("\\", "/").split("/"):
            raise InvalidDocxError(detail="zip_slip")
        if ":" in name[:3] and len(name) > 1 and name[1] == ":":
            raise InvalidDocxError(detail="zip_slip")
        total_uncompressed += info.file_size
        if total_uncompressed > limits.max_uncompressed_bytes:
            raise InvalidDocxError(detail="uncompressed_limit")
        if info.compress_size > 0:
            ratio = info.file_size / info.compress_size
            if ratio > limits.max_compression_ratio and info.file_size > 1024 * 1024:
                raise InvalidDocxError(detail="compression_ratio")

    names = set(archive.namelist())
    for required in REQUIRED_ENTRIES:
        if required not in names:
            raise InvalidDocxError(detail="missing_part")

    content_types = archive.read("[Content_Types].xml").decode("utf-8", "replace")
    if any(marker in content_types for marker in MACRO_CT_MARKERS):
        raise UnsupportedFileError(detail="macro_enabled")
    if WORDPROCESSING_CT not in content_types:
        raise UnsupportedFileError(detail="not_wordprocessing")
    if any(name.lower().endswith("vbaproject.bin") for name in names):
        raise UnsupportedFileError(detail="vba")

    return archive
