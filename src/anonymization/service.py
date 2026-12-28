"""The anonymisation pipeline: bytes in -> anonymised bytes out.

    validate -> security scan -> detect -> replace (runs, field codes,
    identity attributes, relationship targets) -> sanitise metadata -> save
    -> re-open -> fail-closed verification
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from src.anonymization.ner.base import NerProvider, build_ner_provider
from src.anonymization.presidio_engine import DetectionEngine
from src.anonymization.residual import (  # noqa: F401 - re-exported, used by tests
    MIN_RESIDUAL_LENGTH,
    PLACEHOLDER_RE,
    build_exact_pattern,
    build_residual_pattern,
)
from src.anonymization.residual import outside_placeholders as _outside_placeholders
from src.anonymization.residual import survives as _survives
from src.anonymization.residual import survives_exactly as _survives_exactly
from src.config import Settings
from src.docx import channels
from src.docx import metadata as metadata_module
from src.docx import security_scan
from src.docx.reader import W, DocxPackage, extract_all_text
from src.docx.rewriter import RELATIONSHIP, PartRewriter
from src.docx.text_map import (
    FLD_INSTR_ATTR,
    iter_alt_text_attributes,
    iter_label_attributes,
    iter_field_instruction_attributes,
    iter_instruction_nodes,
    part_logical_texts,
)
from src.docx.validator import ZipLimits
from src.domain.entities import DetectedEntity
from src.domain.errors import (
    AnonymizationFailedError,
    AnonymizerError,
    PdfSupportNotInstalledError,
    VerificationFailedError,
)
from src.domain.formats import SourceFormat, detect_format
from src.domain.lexicon import warmup as warm_up_lexicon
from src.domain.replacement import PlaceholderMap


@dataclass(slots=True)
class AnonymizationResult:
    content: bytes
    entity_count: int = 0
    entity_types: set[str] = field(default_factory=set)
    parts_processed: int = 0
    duration_ms: int = 0
    verified: bool = True


class AnonymizationService:
    def __init__(self, settings: Settings, ner_provider: NerProvider | None = None) -> None:
        self._settings = settings
        self._ner = ner_provider if ner_provider is not None else build_ner_provider(
            settings.ner_provider, settings.ner_model_path
        )
        self._engine = DetectionEngine(
            ner_provider=self._ner,
            anonymize_dates=settings.anonymize_dates,
            pii_threshold=settings.pii_score_threshold,
            ner_threshold=settings.ner_score_threshold,
        )
        self._limits = ZipLimits(
            max_uncompressed_bytes=settings.max_uncompressed_bytes,
            max_entries=settings.max_docx_entries,
            max_compression_ratio=settings.max_compression_ratio,
        )
        self._pdf_redactor = None

    # -- public API ---------------------------------------------------------
    def warmup(self) -> None:
        warm = getattr(self._ner, "warmup", None)
        if callable(warm):
            warm()
        warm_up_lexicon()

    def process_document(self, source: bytes) -> tuple[SourceFormat, AnonymizationResult]:
        """Detect the real format from the bytes and run the matching pipeline.

        ``.docx`` -> the OOXML pipeline below, unchanged.
        ``.doc``  -> converted to ``.docx`` by headless LibreOffice, then the
                     *same* unchanged OOXML pipeline. The user gets a ``.docx``.
        ``.pdf``  -> the parallel true-redaction pipeline in :mod:`src.pdf`,
                     which shares this service's detection engine.
        """
        source_format = detect_format(source)
        if source_format is SourceFormat.PDF:
            return source_format, self.process_pdf(source)
        if source_format is SourceFormat.DOC:
            return source_format, self.process_doc(source)
        return source_format, self.process(source)

    def process_doc(self, source: bytes) -> AnonymizationResult:
        """Convert legacy binary Word to OOXML, then reuse the DOCX pipeline."""
        from src.doc.converter import convert_doc_to_docx

        converted = convert_doc_to_docx(source, self._settings)
        return self.process(converted)

    def process_pdf(self, source: bytes) -> AnonymizationResult:
        # Imported lazily so that ``import src.anonymization.service`` does not
        # drag PyMuPDF in for a deployment that only ever sees DOCX.
        if self._pdf_redactor is None:
            try:
                # The redactor itself imports PyMuPDF lazily, so probe it here.
                import src.pdf._fitz  # noqa: F401
                from src.pdf.redactor import PdfRedactor
            except ImportError:
                # PyMuPDF is the optional ``pdf`` extra (AGPL-3.0).
                raise PdfSupportNotInstalledError(detail="pymupdf") from None

            self._pdf_redactor = PdfRedactor(self._settings, self._engine)
        return self._pdf_redactor.process(source)

    def process(self, source: bytes) -> AnonymizationResult:
        started = time.monotonic()
        placeholders = PlaceholderMap()
        context = None
        try:
            package = DocxPackage.from_bytes(source, self._limits)

            report = security_scan.scan(package)
            security_scan.enforce_policy(
                report,
                strict_mode=self._settings.strict_mode,
                track_changes_policy=self._settings.track_changes_policy,
                comments_policy=self._settings.comments_policy,
            )

            # customXml parts hold arbitrary application data that cannot be
            # anonymised reliably -> removed entirely (see README).
            package.remove_parts_with_prefix("customxml/")
            # word/people.xml lists comment authors (name, account id, e-mail);
            # Word recreates it when needed, the names stay in comments.xml where
            # they are anonymised.
            package.remove_parts_with_prefix("word/people.xml")
            if report.alt_chunk:
                # Only reachable with STRICT_MODE=false (otherwise rejected above):
                # the merged HTML/RTF chunk is never read, so it is removed.
                channels.remove_alt_chunks(package)

            # The document's own vocabulary is read before anything is hidden:
            # which quoted terms are roles and which are short company names.
            part_names = package.text_part_names()
            context = self._engine.build_context(
                text for name in part_names for text in part_logical_texts(package.parse(name))
            )

            def detect(text: str) -> list[DetectedEntity]:
                return self._engine.detect(text, use_ner=True, context=context)

            rewriter = PartRewriter(
                detect,
                placeholders,
                detect_target=self._engine.detect_in_target,
                clear_alt_text=self._settings.sanitize_metadata,
            )
            entity_types: set[str] = set()
            replaced = 0
            # Bookmark names are decided up front: the bookmark, the anchors that
            # point to it and the field codes that reference it may sit in
            # different parts and must all get the same new name.
            for name in part_names:
                rewriter.collect_bookmarks(package.parse(name))
            for name in part_names:
                root = package.parse(name)
                stats = rewriter.rewrite_part(root)
                if stats.replacements:
                    package.replace_xml(name, root)
                replaced += stats.replacements
                entity_types |= stats.entity_types or set()

            rel_stats = rewriter.rewrite_relationship_targets(package)
            replaced += rel_stats.replacements
            entity_types |= rel_stats.entity_types or set()

            # Parts with no OOXML paragraph structure (docProps/*.xml and any
            # other XML part outside the normal text/relationship passes) can
            # still carry a stray, structurally-recognisable value (a phone
            # number or email in a custom document property, for instance).
            # The verification pass below re-checks exactly these parts with
            # detect_structured_only, so anything it could still find here
            # must be fixed here first, not just detected too late.
            covered = set(part_names) | {n for n in package.parts if n.lower().endswith(".rels")}
            for name in package.xml_part_names():
                if name in covered:
                    continue
                root = package.parse(name)
                generic_stats = rewriter.rewrite_generic_part(root)
                if generic_stats.replacements:
                    package.replace_xml(name, root)
                    replaced += generic_stats.replacements
                    entity_types |= generic_stats.entity_types or set()

            # Second pass, once every part's literals are known: catch a
            # repeat of an already-anonymised name/organisation that NER
            # missed on its first, per-paragraph pass elsewhere in the
            # document (see PartRewriter.sweep_residual_literals).
            for name in part_names:
                root = package.parse(name)
                sweep_stats = rewriter.sweep_residual_literals(root)
                if sweep_stats.replacements:
                    package.replace_xml(name, root)
                    replaced += sweep_stats.replacements

            if self._settings.sanitize_metadata:
                metadata_module.sanitize(
                    package, scrub_titles=self._settings.sanitize_metadata_titles
                )

            output = package.to_bytes()
            verified = True
            try:
                self._verify(output, placeholders.known_values(), placeholders.exact_values())
            except VerificationFailedError:
                if not self._settings.send_unverified_with_warning:
                    raise
                verified = False

            return AnonymizationResult(
                content=output,
                entity_count=replaced,
                entity_types=entity_types,
                parts_processed=len(part_names),
                duration_ms=int((time.monotonic() - started) * 1000),
                verified=verified,
            )
        except AnonymizerError:
            raise
        except Exception as exc:  # noqa: BLE001 - mapped, content never leaks
            raise AnonymizationFailedError(detail=type(exc).__name__) from None
        finally:
            # The value -> placeholder map lives only for the duration of a job.
            placeholders.clear()
            if context is not None:
                context.clear()

    # -- internals ----------------------------------------------------------
    def _verify(
        self, output: bytes, source_values: set[str], exact_values: set[str] = frozenset()
    ) -> None:
        """Fail-closed re-scan of the produced package.

        Two independent checks, both run over the *serialised* output:

        1. **Replacement integrity** — not one of the values the detector claimed
           in the source may still be readable anywhere the rewriter touched.
           This is what catches a replacement that silently did not happen.
        2. **Deterministic re-detection** — the structured, checksum-backed
           recognizers are run again over every part.

        NER is deliberately *not* re-run over the rewritten text. Its output is
        not stable under substitution: inserting ``[CONTRACT_NUMBER_1]`` into
        "ДОГОВОР ПОСТАВКИ № 45/2024" makes natasha tag the whole heading as an
        ORGANIZATION, which it does not do for the original sentence. Failing
        closed on that would reject ordinary documents while proving nothing —
        check (1) already guarantees that everything NER found in the source is
        gone.
        """
        residual = build_residual_pattern(source_values)
        exact = build_exact_pattern(exact_values)

        def still_visible(value: str) -> bool:
            return _survives(value, residual) or _survives_exactly(value, exact)

        package = DocxPackage.from_bytes(output, self._limits)
        text_parts = set(package.text_part_names())

        if package.has("word/people.xml"):
            raise VerificationFailedError(detail="people_part")
        if channels.has_alt_chunk(package):
            raise VerificationFailedError(detail="alt_chunk")

        for name in text_parts:
            root = package.parse(name)
            for text in part_logical_texts(root):
                if still_visible(text):
                    raise VerificationFailedError(detail="residual_value")
                if _outside_placeholders(text, self._engine.detect_structured_only(text)):
                    raise VerificationFailedError(detail="text_part")
            for node in iter_instruction_nodes(root):
                value = node.text or ""
                if still_visible(value):
                    raise VerificationFailedError(detail="residual_value")
                if _outside_placeholders(
                    value,
                    channels.without_auto_bookmark_entities(
                        value, self._engine.detect_in_target(value)
                    ),
                ):
                    raise VerificationFailedError(detail="field_instruction")
            for element in iter_field_instruction_attributes(root):
                value = element.get(FLD_INSTR_ATTR) or ""
                if still_visible(value):
                    raise VerificationFailedError(detail="residual_value")
                if _outside_placeholders(
                    value,
                    channels.without_auto_bookmark_entities(
                        value, self._engine.detect_in_target(value)
                    ),
                ):
                    raise VerificationFailedError(detail="field_instruction")

        # Alt text / titles / tooltips live in attributes of every XML part
        # (document, headers, footers, drawings, charts ...).
        for name in package.xml_part_names():
            root = package.parse(name)
            for element, attribute in iter_alt_text_attributes(root):
                value = element.get(attribute) or ""
                if self._settings.sanitize_metadata:
                    raise VerificationFailedError(detail="alt_text")
                if still_visible(value):
                    raise VerificationFailedError(detail="residual_value")
                if _outside_placeholders(value, self._engine.detect_in_target(value)):
                    raise VerificationFailedError(detail="alt_text")
            for element, attribute in iter_label_attributes(root):
                value = element.get(attribute) or ""
                if still_visible(value):
                    raise VerificationFailedError(detail="residual_value")
                if _outside_placeholders(value, self._engine.detect_in_target(value)):
                    raise VerificationFailedError(detail="label_attribute")
            for element in channels.iter_object_names(root):
                if not channels.GENERIC_NAME.match(element.get("name") or ""):
                    raise VerificationFailedError(detail="object_name")
            if channels.iter_vml_titles(root):
                raise VerificationFailedError(detail="vml_title")
            checks = [
                (element.get(attribute) or "")
                for element, attribute in channels.iter_form_text_attributes(root)
            ]
            checks += [(el.get(W + "val") or "") for el in channels.iter_form_names(root)]
            checks += channels.iter_bookmark_names(root)
            for value in checks:
                if still_visible(value):
                    raise VerificationFailedError(detail="residual_value")
                if _outside_placeholders(value, self._engine.detect_in_target(value)):
                    raise VerificationFailedError(detail="label_attribute")

        for name, fragments in extract_all_text(output, self._limits).items():
            if name in text_parts:
                continue
            for text in fragments:
                if _outside_placeholders(text, self._engine.detect_structured_only(text)):
                    raise VerificationFailedError(detail="other_part")

        # Attribute values are invisible to extract_all_text by design; external
        # relationship targets are the one place where they carry real data.
        for name in [n for n in package.parts if n.lower().endswith(".rels")]:
            root = package.parse(name)
            for element in root.iter(RELATIONSHIP):
                if (element.get("TargetMode") or "") != "External":
                    continue
                target = element.get("Target") or ""
                if still_visible(target):
                    raise VerificationFailedError(detail="residual_value")
                if _outside_placeholders(target, self._engine.detect_in_target(target)):
                    raise VerificationFailedError(detail="relationship_target")
