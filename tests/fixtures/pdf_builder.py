"""Real PDF fixtures, built in memory with PyMuPDF itself.

No binary fixture files are checked in: every PDF a test needs is synthesised
here, so the fixtures stay readable, reviewable and impossible to confuse with
a real document.
"""

from __future__ import annotations

from src.pdf._fitz import fitz

PNG_1PX = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010802000000907753de"
    "0000000c49444154789c63f8cfc0000003010100c9fe92ef0000000049454e44ae426082"
)

# PyMuPDF's built-in base-14 fonts are Latin-1 only, so Cyrillic fixtures need
# a real TTF. DejaVu is installed in the runtime image (fonts-dejavu-core);
# tests that need Russian text skip when it is absent.
_CYRILLIC_TTF_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed.ttf",
    "C:/Windows/Fonts/arial.ttf",
)


def cyrillic_font_path() -> str | None:
    import os

    for candidate in _CYRILLIC_TTF_CANDIDATES:
        if os.path.isfile(candidate):
            return candidate
    return None


def _insert(page, lines: list[str], font: str, size: int = 12, fontfile: str | None = None) -> None:
    y = 72
    for line in lines:
        page.insert_text((72, y), line, fontname=font, fontsize=size, fontfile=fontfile)
        y += size + 8


def simple_pdf(
    pages: list[list[str]], font: str = "helv", fontfile: str | None = None
) -> bytes:
    """One page per entry, each a list of text lines."""
    document = fitz.open()
    for lines in pages:
        page = document.new_page()
        _insert(page, lines, font, fontfile=fontfile)
    data = document.tobytes()
    document.close()
    return data


def cyrillic_pdf(pages: list[list[str]]) -> bytes:
    """Requires a Cyrillic-capable TTF; callers must skip when there is none."""
    path = cyrillic_font_path()
    if path is None:  # pragma: no cover - guarded by the caller
        raise RuntimeError("no cyrillic font available")
    return simple_pdf(pages, font="cyr", fontfile=path)


def image_only_pdf() -> bytes:
    """A page with an image and no extractable text - i.e. what a scan looks like."""
    document = fitz.open()
    page = document.new_page()
    page.insert_image(fitz.Rect(72, 72, 272, 272), stream=PNG_1PX)
    data = document.tobytes()
    document.close()
    return data


def form_pdf(text: str = "Cover text", field_value: str = "Ivanov Ivan") -> bytes:
    """A page with an AcroForm text field - its value is invisible to get_text()."""
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), text, fontname="helv", fontsize=12)
    widget = fitz.Widget()
    widget.field_name = "hidden_field"
    widget.field_type = fitz.PDF_WIDGET_TYPE_TEXT
    widget.rect = fitz.Rect(72, 200, 300, 220)
    widget.field_value = field_value
    page.add_widget(widget)
    data = document.tobytes()
    document.close()
    return data


def embedded_file_pdf(text: str = "Cover text") -> bytes:
    """A page plus an attached file - its payload is invisible to get_text()."""
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), text, fontname="helv", fontsize=12)
    document.embfile_add("attachment.txt", b"Ivanov Ivan, secret data", filename="attachment.txt")
    data = document.tobytes()
    document.close()
    return data


def encrypted_pdf(text: str = "secret", password: str = "s3cr3t") -> bytes:
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), text, fontname="helv", fontsize=12)
    data = document.tobytes(
        encryption=fitz.PDF_ENCRYPT_AES_256,
        owner_pw=password,
        user_pw=password,
    )
    document.close()
    return data


def extracted_text(data: bytes) -> str:
    """All pages' text of a produced PDF, for assertions."""
    document = fitz.open(stream=data, filetype="pdf")
    try:
        return "\n".join(document[i].get_text("text") or "" for i in range(document.page_count))
    finally:
        document.close()


def page_count(data: bytes) -> int:
    document = fitz.open(stream=data, filetype="pdf")
    try:
        return document.page_count
    finally:
        document.close()
