"""Single import point for PyMuPDF.

The package is distributed as ``pymupdf`` and has historically been imported as
``fitz``; recent releases ship both names and the legacy alias is on its way
out. Importing it in exactly one place keeps the pin-bump blast radius to this
file.
"""

from __future__ import annotations

try:  # PyMuPDF >= 1.24 preferred spelling
    import pymupdf as fitz
except ImportError:  # pragma: no cover - older wheels expose only ``fitz``
    import fitz  # type: ignore[no-redef]

__all__ = ["fitz"]
