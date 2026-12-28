"""PDF anonymisation by *true* redaction.

This is a parallel pipeline to :mod:`src.anonymization.service`, not a variant
of it: a PDF has no runs, paragraphs or relationship parts, so none of the
OOXML machinery applies. What *is* shared, deliberately and without forking,
is everything that decides *what* is confidential - the same
:class:`~src.anonymization.presidio_engine.DetectionEngine` (multilingual NER
plus every structured recognizer), the same
:class:`~src.domain.replacement.PlaceholderMap` bookkeeping, the same
chunking bounds, and the same fail-closed verification philosophy.

The one conceptual difference: DOCX *substitutes* ``[PERSON_1]`` for a value,
PDF *deletes* it. ``page.add_redact_annot(rect, fill=(0, 0, 0))`` followed by
``page.apply_redactions()`` removes the covered text objects from the content
stream rather than drawing an opaque box over them, and saving with
``garbage=4`` purges the now-orphaned objects, so the text cannot be selected,
copied or recovered from the file. The PlaceholderMap is therefore used only
for its consistency role: a value detected once anywhere is blacked out
*everywhere*, including pages where per-page detection missed the repeat.

Order of operations matters. All pages are read and detected first, the
residual sweep runs second (it needs the complete set of literals), and only
then are the redactions applied - applying them per page as they are found
would destroy the text the sweep still has to search.
"""

from __future__ import annotations

import io
import re
import time
from dataclasses import dataclass, field

from src.anonymization.entity_resolver import resolve
from src.anonymization.ner.chunking import MAX_CHARS_PER_CALL, split_into_chunks
from src.anonymization.presidio_engine import DetectionEngine
from src.anonymization.context import DocumentContext
from src.anonymization.residual import (
    build_exact_pattern,
    build_residual_pattern,
    survives,
    survives_exactly,
)
from src.config import Settings
from src.domain.entities import DetectedEntity
from src.domain.errors import (
    AnonymizationFailedError,
    AnonymizerError,
    EncryptedPdfError,
    InvalidPdfError,
    ScannedPdfError,
    UnsupportedPdfFeatureError,
    VerificationFailedError,
)
from src.domain.replacement import PlaceholderMap
from src.pdf.text_map import PageTextMap, Rect, build_page_map, strip_invisible

# Points of slack added to every redaction rectangle on each side (see the
# comment at the call site) - small enough to never bleed into a neighbouring
# word at normal body-text sizes, large enough to cover typical kerning/
# rotation slop between get_text("words")'s tight bounding box and the
# rendered glyph.
_REDACT_MARGIN = (-1.5, -1.5, 1.5, 1.5)
_GAP = 0.05

# The only Info-dictionary keys that may remain (all are blanked, see below).
_STANDARD_INFO_KEYS = frozenset(
    {"Title", "Author", "Subject", "Keywords", "Creator", "Producer",
     "CreationDate", "ModDate", "Trapped"}
)

# Info-dictionary keys PyMuPDF round-trips. Blanked wholesale unless the
# title-ish ones are explicitly kept (SANITIZE_METADATA_TITLES=false).
_METADATA_IDENTITY_KEYS = ("author", "creator", "producer", "creationDate", "modDate")
_METADATA_CONTENT_KEYS = ("title", "subject", "keywords")


@dataclass(slots=True)
class _PageWork:
    index: int
    map: PageTextMap
    rects: list[Rect] = field(default_factory=list)

    def add(self, rects: list[Rect]) -> None:
        self.rects.extend(rects)


class PdfRedactor:
    def __init__(self, settings: Settings, engine: DetectionEngine) -> None:
        self._settings = settings
        self._engine = engine

    # -- public API ---------------------------------------------------------
    def process(self, source: bytes):
        # Imported here rather than at module import time so the dependency is
        # only paid for by deployments that actually receive PDFs.
        from src.anonymization.service import AnonymizationResult
        from src.pdf._fitz import fitz

        started = time.monotonic()
        placeholders = PlaceholderMap()
        document = None
        context = None
        try:
            document = self._open(source)

            pages = self._read_pages(document)
            entity_types: set[str] = set()
            redactions = 0

            context = self._engine.build_context(work.map.text for work in pages)

            # Pass 1 - detect per page (chunked), remember what to black out.
            for work in pages:
                entities = self._detect_page(work.map.text, context)
                if not entities:
                    continue
                for entity in entities:
                    entity.with_text(work.map.text)
                resolved = resolve(entities)
                for entity in resolved:
                    # Allocating a placeholder is what registers the value for
                    # the residual sweep and for verification; the placeholder
                    # string itself is never rendered into the PDF.
                    placeholders.placeholder_for(entity)
                    work.add(work.map.rects_for(entity.start, entity.end))
                entity_types |= {e.entity_type for e in resolved}
                redactions += len(resolved)

            # Pass 2 - a value found once must disappear everywhere.
            pattern = placeholders.literal_pattern()
            if pattern is not None:
                for work in pages:
                    for match in pattern.finditer(work.map.text):
                        work.add(work.map.rects_for(match.start(), match.end()))

            # Pass 3 - only now is it safe to remove text from the pages.
            for work in pages:
                if not work.rects:
                    continue
                page = document[work.index]
                targets = _deduplicate(work.rects)
                hidden = set(targets)
                kept = [w.rect for w in work.map.words if w.rect not in hidden]
                for rect in targets:
                    # get_text("words") bounding boxes are tight around glyph
                    # ink; a signature stamp, rotated text or unusual kerning
                    # can leave a sliver of the word just outside the box,
                    # surviving the redaction. A small margin closes that gap,
                    # but it must stop at the neighbours: MuPDF deletes every
                    # character the rectangle touches, so on tight leading it
                    # used to take words out of the line above.
                    page.add_redact_annot(
                        fitz.Rect(*clear_of_neighbours(rect, kept)), fill=(0, 0, 0)
                    )
                page.apply_redactions()
                if pattern is not None:
                    self._redact_leftovers(page, pattern)

            # Annotations (sticky notes, comments, stamps ...) and links
            # (mailto: / URI targets) carry text and targets that neither the
            # redaction nor the re-scan of page text can see, so they are all
            # removed from the output. Bookmarks (outline titles) likewise.
            self._strip_annotations_and_links(document)
            self._strip_active_content_and_info(document)

            if self._settings.sanitize_metadata:
                self._sanitize_metadata(document)

            output = self._serialize(document)
            document.close()
            document = None

            verified = True
            try:
                self._verify(output, placeholders.known_values(), placeholders.exact_values())
            except VerificationFailedError:
                if not self._settings.send_unverified_with_warning:
                    raise
                verified = False

            return AnonymizationResult(
                content=output,
                entity_count=redactions,
                entity_types=entity_types,
                parts_processed=len(pages),
                duration_ms=int((time.monotonic() - started) * 1000),
                verified=verified,
            )
        except AnonymizerError:
            raise
        except Exception as exc:  # noqa: BLE001 - mapped, content never leaks
            raise AnonymizationFailedError(detail=type(exc).__name__) from None
        finally:
            if document is not None:
                try:
                    document.close()
                except Exception:  # pragma: no cover - already broken
                    pass
            placeholders.clear()
            if context is not None:
                context.clear()

    # -- internals ----------------------------------------------------------
    def _open(self, source: bytes):
        from src.pdf._fitz import fitz

        try:
            document = fitz.open(stream=source, filetype="pdf")
        except Exception:
            raise InvalidPdfError(detail="open") from None

        if document.is_encrypted:
            # An empty owner password is a common "permissions only" placeholder
            # and is legitimate to open. A real password is never guessed.
            if not document.authenticate(""):
                document.close()
                raise EncryptedPdfError(detail="password")

        if document.page_count <= 0:
            document.close()
            raise InvalidPdfError(detail="no_pages")
        if document.page_count > self._settings.max_pdf_pages:
            document.close()
            raise InvalidPdfError(detail="too_many_pages")

        if self._settings.strict_mode:
            # AcroForm field values and embedded-file payloads are invisible to
            # get_text() - a filled form field or an attachment can carry PII
            # that neither the redaction pass nor the verification re-scan
            # below would ever see. Rather than silently mis-declaring such a
            # document safe, it is rejected outright (see README/known
            # limitations for the non-strict-mode escape hatch).
            has_form_fields = bool(document.is_form_pdf)
            has_embedded_files = document.embfile_count() > 0
            if has_form_fields or has_embedded_files:
                document.close()
                raise UnsupportedPdfFeatureError(
                    detail="form_fields" if has_form_fields else "embedded_files"
                )
        return document

    def _read_pages(self, document) -> list[_PageWork]:
        pages: list[_PageWork] = []
        for index in range(document.page_count):
            page = document[index]
            page_map = build_page_map(page)
            if page_map.char_count < self._settings.pdf_min_chars_per_page:
                # No usable text. If the page nonetheless carries an image, it
                # is almost certainly a scan: the PII is baked into pixels this
                # system cannot read (OCR is out of scope), so passing it
                # through would mean shipping unredacted personal data.
                if page.get_images(full=True) and self._settings.strict_mode:
                    raise ScannedPdfError(detail="image_only_page")
            pages.append(_PageWork(index=index, map=page_map))
        return pages

    def _detect_page(
        self, text: str, context: DocumentContext | None = None
    ) -> list[DetectedEntity]:
        """Detection bounded by the same per-call cap the NER providers use.

        A single PDF page can hold far more text than a Word paragraph, and a
        whole document concatenated into one call is exactly the pathological
        input ``chunking`` exists to prevent, so long pages are split on
        sentence boundaries and the spans are shifted back afterwards.
        """
        if not text.strip():
            return []
        if len(text) <= MAX_CHARS_PER_CALL:
            return self._engine.detect(text, use_ner=True, context=context)
        found: list[DetectedEntity] = []
        for offset, chunk in split_into_chunks(text, MAX_CHARS_PER_CALL):
            for entity in self._engine.detect(chunk, use_ner=True, context=context):
                entity.with_text(chunk)
                entity.start += offset
                entity.end += offset
                found.append(entity)
        return found

    def _strip_annotations_and_links(self, document) -> None:
        for page in document:
            for annot in list(page.annots() or []):
                page.delete_annot(annot)
            for link in page.get_links():
                page.delete_link(link)
        if document.get_toc():
            document.set_toc([])

    def _strip_active_content_and_info(self, document) -> None:
        """Document-level JavaScript / actions and non-standard Info keys.

        ``/OpenAction``, ``/AA`` (catalog and pages) and the ``/Names``
        ``/JavaScript`` tree can run code or point at text this system never
        reads; custom Info keys (``/Company``, ``/Department`` ...) hold free
        text. All are removed regardless of SANITIZE_METADATA.
        """
        catalog = document.pdf_catalog()
        for key in ("OpenAction", "AA"):
            document.xref_set_key(catalog, key, "null")
        if document.xref_get_key(catalog, "Names")[0] != "null":
            document.xref_set_key(catalog, "Names/JavaScript", "null")
            kind, value = document.xref_get_key(catalog, "Names")
            if kind == "dict" and not re.search(r"/(?!JavaScript\b)\w+", value):
                # Nothing but the (now empty) JavaScript entry was left.
                document.xref_set_key(catalog, "Names", "null")
        for page in document:
            document.xref_set_key(page.xref, "AA", "null")
        info = document.xref_get_key(-1, "Info")
        if info[0] == "xref":
            info_xref = int(info[1].split()[0])
            if set(document.xref_get_keys(info_xref)) - _STANDARD_INFO_KEYS:
                # Rebuild the dictionary with the standard keys only (setting a
                # key to null would leave the key behind).
                kept = {
                    key: value
                    for key, value in (document.metadata or {}).items()
                    if key
                    in ("title", "author", "subject", "keywords", "creator", "producer",
                        "creationDate", "modDate", "trapped")
                }
                document.update_object(info_xref, "<<>>")
                document.set_metadata(kept)

    def _sanitize_metadata(self, document) -> None:
        current = document.metadata or {}
        blanked = {key: "" for key in _METADATA_IDENTITY_KEYS}
        for key in _METADATA_CONTENT_KEYS:
            blanked[key] = "" if self._settings.sanitize_metadata_titles else (
                current.get(key) or ""
            )
        blanked["trapped"] = ""
        document.set_metadata(blanked)
        # The info dictionary is not the only place a producer writes an author:
        # the XMP packet duplicates it (dc:creator, xmp:CreatorTool, ...) and
        # survives set_metadata untouched, so it is dropped outright.
        try:
            document.del_xml_metadata()
        except Exception:  # pragma: no cover - absent on older PyMuPDF
            pass

    def _serialize(self, document) -> bytes:
        from src.pdf._fitz import fitz

        buffer = io.BytesIO()
        document.save(
            buffer,
            # garbage=4 is what actually purges the objects the redaction
            # detached; without it they linger in the file, unreferenced but
            # perfectly recoverable.
            garbage=4,
            deflate=True,
            clean=True,
            encryption=fitz.PDF_ENCRYPT_NONE,
        )
        return buffer.getvalue()

    @staticmethod
    def _redact_leftovers(page, pattern) -> None:
        """Second try, with the full margin, for glyphs a trimmed rectangle missed."""
        from src.pdf._fitz import fitz

        page_map = build_page_map(page)
        rects = [
            rect
            for match in pattern.finditer(page_map.text)
            for rect in page_map.rects_for(match.start(), match.end())
        ]
        if not rects:
            return
        for rect in _deduplicate(rects):
            page.add_redact_annot(fitz.Rect(*rect) + _REDACT_MARGIN, fill=(0, 0, 0))
        page.apply_redactions()

    def _verify(
        self, output: bytes, source_values: set[str], exact_values: set[str] = frozenset()
    ) -> None:
        """Fail-closed re-scan of the produced PDF, mirroring the DOCX path.

        Two independent checks over the text re-extracted from the *output*:

        1. **Redaction integrity** - no value the detector claimed in the
           source may still be readable on any page. This is what catches a
           redaction whose rectangle missed the glyphs it was meant to cover.
        2. **Deterministic re-detection** - the structured, checksum-backed
           recognizers are run again over every page.

        As in the DOCX pipeline, NER is not re-run: check (1) already proves
        everything it found is gone, and re-running it over mutilated text only
        produces new false positives. Unlike the DOCX pipeline there are no
        inserted placeholders to exclude - redaction leaves nothing behind.
        """
        from src.pdf._fitz import fitz

        residual = build_residual_pattern(source_values)
        exact = build_exact_pattern(exact_values)
        try:
            document = fitz.open(stream=output, filetype="pdf")
        except Exception:
            raise VerificationFailedError(detail="reopen") from None
        try:
            if document.get_toc():
                raise VerificationFailedError(detail="outline")
            catalog = document.pdf_catalog()
            if any(document.xref_get_key(catalog, key)[0] != "null" for key in ("OpenAction", "AA")):
                raise VerificationFailedError(detail="active_content")
            if document.xref_get_key(catalog, "Names")[0] != "null" and (
                document.xref_get_key(catalog, "Names/JavaScript")[0] != "null"
            ):
                raise VerificationFailedError(detail="active_content")
            if any(document.xref_get_key(p.xref, "AA")[0] != "null" for p in document):
                raise VerificationFailedError(detail="active_content")
            info = document.xref_get_key(-1, "Info")
            if info[0] == "xref":
                info_xref = int(info[1].split()[0])
                extra = {
                    key
                    for key in document.xref_get_keys(info_xref)
                    if key not in _STANDARD_INFO_KEYS
                    and document.xref_get_key(info_xref, key)[0] != "null"
                }
                if extra:
                    raise VerificationFailedError(detail="info_key")
            for index in range(document.page_count):
                page = document[index]
                if list(page.annots() or []) or page.get_links():
                    raise VerificationFailedError(detail="annotation")
                text = strip_invisible(page.get_text("text") or "")
                if survives(text, residual) or survives_exactly(text, exact):
                    raise VerificationFailedError(detail="residual_value")
                if self._engine.detect_structured_only(text):
                    raise VerificationFailedError(detail="pdf_page")
        finally:
            document.close()


def clear_of_neighbours(rect: Rect, kept: list[Rect]) -> Rect:
    """``rect`` with the safety margin, minus whatever would touch ``kept`` words."""
    x0, y0, x1, y1 = rect
    left, top, right, bottom = (a + b for a, b in zip(rect, _REDACT_MARGIN))
    height = y1 - y0
    # Touching a character is enough to delete it, so even a strip through the
    # middle of the line does the job when the neighbouring lines overlap it.
    highest, lowest = y0 + 0.4 * height, y1 - 0.4 * height
    for kx0, ky0, kx1, ky1 in kept:
        if kx0 >= right or kx1 <= left or ky0 >= bottom or ky1 <= top:
            continue
        shared = min(ky1, y1) - max(ky0, y0)
        if shared < 0.5 * min(ky1 - ky0, height):  # another line
            if ky0 + ky1 < y0 + y1:
                top = max(top, min(ky1 + _GAP, highest))
            else:
                bottom = min(bottom, max(ky0 - _GAP, lowest))
        elif kx0 + kx1 < x0 + x1:  # the same line, before
            left = max(left, min(kx1 + _GAP, x0))
        else:
            right = min(right, max(kx0 - _GAP, x1))
    return (left, top, right, bottom)


def _deduplicate(rects: list[Rect]) -> list[Rect]:
    """The same word is often hit by both detection and the residual sweep."""
    seen: set[Rect] = set()
    unique: list[Rect] = []
    for rect in rects:
        if rect in seen:
            continue
        seen.add(rect)
        unique.append(rect)
    return unique
