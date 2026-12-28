"""Detection of content that cannot be guaranteed-anonymised.

The project's central principle is fail-closed: a false-negative privacy leak is
worse than a rejected document. Anything on this list therefore stops the job
in STRICT_MODE instead of producing a file that may still contain PII.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from src.docx import channels
from src.docx.reader import MAIN_PART, W, DocxPackage
from src.domain.errors import UnsupportedDocxFeatureError

INS = W + "ins"
DEL = W + "del"
MOVE_FROM = W + "moveFrom"
MOVE_TO = W + "moveTo"
VANISH = W + "vanish"
COMMENT_REF = W + "commentReference"


@dataclass(slots=True)
class ScanReport:
    tracked_changes: bool = False
    hidden_text: bool = False
    comments: bool = False
    custom_xml: bool = False
    embedded_objects: bool = False
    macros: bool = False
    alt_chunk: bool = False
    findings: list[str] = field(default_factory=list)

    @property
    def clean(self) -> bool:
        return not self.findings


def scan(package: DocxPackage) -> ScanReport:
    report = ScanReport()

    for name in package.names:
        lowered = name.lower()
        if lowered.startswith("customxml/"):
            report.custom_xml = True
        if lowered.startswith("word/embeddings/") or lowered.endswith(".oleobject.bin"):
            report.embedded_objects = True
        if lowered.endswith("vbaproject.bin") or lowered.endswith(".vbadata.xml"):
            report.macros = True
        if lowered == "word/comments.xml":
            report.comments = True

    for name in package.text_part_names():
        root = package.parse(name)
        for element in root.iter():
            tag = element.tag
            if not isinstance(tag, str):
                continue
            if tag in (INS, DEL, MOVE_FROM, MOVE_TO):
                report.tracked_changes = True
            elif tag == VANISH:
                # <w:vanish w:val="0"/> means "not hidden".
                if (element.get(W + "val") or "true").lower() not in ("0", "false", "none"):
                    report.hidden_text = True
            elif tag == COMMENT_REF:
                report.comments = True

    if package.has(MAIN_PART):
        raw = package.parts[MAIN_PART]
        if b"<o:OLEObject" in raw or b"w:object" in raw:
            report.embedded_objects = True

    report.alt_chunk = channels.has_alt_chunk(package)
    if report.alt_chunk:
        report.findings.append("alt_chunk")
    if report.tracked_changes:
        report.findings.append("tracked_changes")
    if report.hidden_text:
        report.findings.append("hidden_text")
    if report.embedded_objects:
        report.findings.append("embedded_objects")
    if report.macros:
        report.findings.append("macros")
    return report


def enforce_policy(
    report: ScanReport,
    strict_mode: bool,
    track_changes_policy: str = "reject",
    comments_policy: str = "redact",
) -> None:
    """Raise :class:`UnsupportedDocxFeatureError` when policy forbids the content."""
    if report.macros:
        raise UnsupportedDocxFeatureError(detail="macros")
    if report.tracked_changes and track_changes_policy == "reject":
        raise UnsupportedDocxFeatureError(detail="tracked_changes")
    if report.comments and comments_policy == "reject":
        raise UnsupportedDocxFeatureError(detail="comments")
    if strict_mode:
        for finding in ("hidden_text", "embedded_objects", "alt_chunk"):
            if finding in report.findings:
                raise UnsupportedDocxFeatureError(detail=finding)
