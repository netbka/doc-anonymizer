"""Helpers that build real .docx fixtures in memory (python-docx + raw OOXML)."""

from __future__ import annotations

import io
import re
import zipfile

from docx import Document
from docx.shared import Pt

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W = "{%s}" % W_NS

PNG_1PX = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010802000000907753de"
    "0000000c49444154789c63f8cfc0000003010100c9fe92ef0000000049454e44ae426082"
)


def _save(document: Document) -> bytes:
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def simple_document(paragraphs: list[str]) -> bytes:
    document = Document()
    for text in paragraphs:
        document.add_paragraph(text)
    return _save(document)


def document_with_split_runs(chunks: list[str]) -> bytes:
    """One logical phrase deliberately split across several ``w:r`` runs."""
    document = Document()
    paragraph = document.add_paragraph()
    for index, chunk in enumerate(chunks):
        run = paragraph.add_run(chunk)
        run.bold = index % 2 == 0
        run.font.size = Pt(12)
    return _save(document)


def document_with_table(rows: list[list[str]]) -> bytes:
    document = Document()
    table = document.add_table(rows=len(rows), cols=len(rows[0]))
    table.style = "Table Grid"
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            table.cell(r, c).text = value
    return _save(document)


def document_with_header_footer(body: str, header: str, footer: str) -> bytes:
    document = Document()
    document.add_paragraph(body)
    section = document.sections[0]
    section.header.paragraphs[0].text = header
    section.footer.paragraphs[0].text = footer
    return _save(document)


def document_with_image(text: str) -> bytes:
    document = Document()
    document.add_paragraph(text)
    document.add_picture(io.BytesIO(PNG_1PX), width=Pt(20))
    return _save(document)


def document_with_formatting(text: str) -> bytes:
    document = Document()
    paragraph = document.add_paragraph()
    run = paragraph.add_run(text)
    run.bold = True
    run.italic = True
    run.underline = True
    return _save(document)


def document_with_metadata(text: str, creator: str, company: str) -> bytes:
    document = Document()
    document.add_paragraph(text)
    props = document.core_properties
    props.author = creator
    props.last_modified_by = creator
    props.title = creator
    data = _save(document)
    return _patch_app_xml(data, company)


def _patch_app_xml(data: bytes, company: str) -> bytes:
    source = zipfile.ZipFile(io.BytesIO(data))
    out_buffer = io.BytesIO()
    with zipfile.ZipFile(out_buffer, "w", zipfile.ZIP_DEFLATED) as out:
        for info in source.infolist():
            payload = source.read(info.filename)
            if info.filename == "docProps/app.xml":
                text = payload.decode("utf-8")
                marker = "<Company>"
                if marker in text:
                    text = text.replace("<Company></Company>", f"<Company>{company}</Company>")
                else:
                    text = text.replace("</Properties>", f"<Company>{company}</Company></Properties>")
                payload = text.encode("utf-8")
            out.writestr(info.filename, payload)
    return out_buffer.getvalue()


def document_with_tracked_changes(text: str) -> bytes:
    """Insert a ``<w:ins>`` block into an otherwise normal document."""
    data = simple_document([text])
    return _mutate_document_xml(
        data,
        lambda xml: xml.replace(
            "</w:body>",
            '<w:p><w:ins w:id="99" w:author="a" w:date="2024-01-01T00:00:00Z">'
            "<w:r><w:t>добавлено</w:t></w:r></w:ins></w:p></w:body>",
        ),
    )


def document_with_hidden_text(text: str, hidden: str) -> bytes:
    data = simple_document([text])
    return _mutate_document_xml(
        data,
        lambda xml: xml.replace(
            "</w:body>",
            f'<w:p><w:r><w:rPr><w:vanish/></w:rPr><w:t>{hidden}</w:t></w:r></w:p></w:body>',
        ),
    )


def document_with_textbox(text: str, boxed: str) -> bytes:
    data = simple_document([text])
    snippet = (
        "<w:p><w:r><w:pict><v:shape xmlns:v=\"urn:schemas-microsoft-com:vml\" "
        "id=\"tb1\" style=\"width:200pt;height:50pt\"><v:textbox><w:txbxContent>"
        f"<w:p><w:r><w:t>{boxed}</w:t></w:r></w:p>"
        "</w:txbxContent></v:textbox></v:shape></w:pict></w:r></w:p>"
    )
    return _mutate_document_xml(data, lambda xml: xml.replace("</w:body>", snippet + "</w:body>"))


def document_with_alt_text(text: str, descr: str, title: str) -> bytes:
    """An inline picture whose wp:docPr and pic:cNvPr alt text carry ``descr``/``title``."""
    data = document_with_image(text)

    def mutate(xml: str) -> str:
        xml = re.sub(
            r"<wp:docPr\b([^>]*?)\s*/>",
            lambda m: f'<wp:docPr{m.group(1)} descr="{descr}" title="{title}"/>',
            xml,
            count=1,
        )
        return re.sub(
            r"<pic:cNvPr\b([^>]*?)\s*/>",
            lambda m: f'<pic:cNvPr{m.group(1)} descr="{descr}" title="{title}"/>',
            xml,
            count=1,
        )

    return _mutate_document_xml(data, mutate)


def document_with_simple_field(text: str, instruction: str) -> bytes:
    """A ``w:fldSimple`` field whose instruction is kept in the ``w:instr`` attribute."""
    data = simple_document([text])
    snippet = (
        f"<w:p><w:fldSimple w:instr='{instruction}'><w:r><w:t>link</w:t></w:r>"
        "</w:fldSimple></w:p>"
    )
    return _mutate_document_xml(data, lambda xml: xml.replace("</w:body>", snippet + "</w:body>"))


def document_with_bookmark(text: str, name: str) -> bytes:
    """A bookmark whose name embeds a value (``w:bookmarkStart w:name``)."""
    data = simple_document([text])
    snippet = (
        f'<w:p><w:bookmarkStart w:id="9" w:name="{name}"/>'
        '<w:bookmarkEnd w:id="9"/></w:p>'
    )
    return _mutate_document_xml(data, lambda xml: xml.replace("</w:body>", snippet + "</w:body>"))


def _mutate_document_xml(data: bytes, mutate) -> bytes:
    source = zipfile.ZipFile(io.BytesIO(data))
    out_buffer = io.BytesIO()
    with zipfile.ZipFile(out_buffer, "w", zipfile.ZIP_DEFLATED) as out:
        for info in source.infolist():
            payload = source.read(info.filename)
            if info.filename == "word/document.xml":
                payload = mutate(payload.decode("utf-8")).encode("utf-8")
            out.writestr(info.filename, payload)
    return out_buffer.getvalue()


COMMENTS_CT = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml"
)
COMMENTS_REL = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments"
)


def document_with_comment(body: str, comment: str) -> bytes:
    """Attach a real ``word/comments.xml`` part with its relationship + override."""
    data = simple_document([body])
    comments_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:comments xmlns:w="{W_NS}">'
        '<w:comment w:id="1" w:author="a" w:date="2024-01-01T00:00:00Z" w:initials="a">'
        f"<w:p><w:r><w:t>{comment}</w:t></w:r></w:p></w:comment></w:comments>"
    )
    source = zipfile.ZipFile(io.BytesIO(data))
    out_buffer = io.BytesIO()
    with zipfile.ZipFile(out_buffer, "w", zipfile.ZIP_DEFLATED) as out:
        for info in source.infolist():
            payload = source.read(info.filename)
            if info.filename == "[Content_Types].xml":
                payload = payload.decode("utf-8").replace(
                    "</Types>",
                    f'<Override PartName="/word/comments.xml" ContentType="{COMMENTS_CT}"/></Types>',
                ).encode("utf-8")
            elif info.filename == "word/_rels/document.xml.rels":
                payload = payload.decode("utf-8").replace(
                    "</Relationships>",
                    f'<Relationship Id="rIdCmt" Type="{COMMENTS_REL}" '
                    'Target="comments.xml"/></Relationships>',
                ).encode("utf-8")
            out.writestr(info.filename, payload)
        out.writestr("word/comments.xml", comments_xml.encode("utf-8"))
    return out_buffer.getvalue()


HYPERLINK_REL = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink"
)
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def document_with_field_codes_and_hyperlink(
    body: str, instruction: str, merge_field: str, target: str
) -> bytes:
    """A document whose PII hides in ``w:instrText`` and in a ``.rels`` Target.

    Neither location is reachable from the ``w:t`` offset map, so this fixture
    exercises the two dedicated rewrite passes.
    """
    data = simple_document([body])
    snippet = (
        '<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        f'<w:r><w:instrText xml:space="preserve"> HYPERLINK "{instruction}" </w:instrText></w:r>'
        '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        "<w:r><w:t>написать</w:t></w:r>"
        '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'
        f"<w:p><w:r><w:instrText> MERGEFIELD {merge_field} </w:instrText></w:r></w:p>"
        f'<w:p><w:hyperlink r:id="rIdLink" xmlns:r="{R_NS}">'
        "<w:r><w:t>ссылка</w:t></w:r></w:hyperlink></w:p>"
    )
    data = _mutate_document_xml(data, lambda xml: xml.replace("</w:body>", snippet + "</w:body>"))

    source = zipfile.ZipFile(io.BytesIO(data))
    out_buffer = io.BytesIO()
    with zipfile.ZipFile(out_buffer, "w", zipfile.ZIP_DEFLATED) as out:
        for info in source.infolist():
            payload = source.read(info.filename)
            if info.filename == "word/_rels/document.xml.rels":
                payload = payload.decode("utf-8").replace(
                    "</Relationships>",
                    f'<Relationship Id="rIdLink" Type="{HYPERLINK_REL}" '
                    f'Target="{target}" TargetMode="External"/></Relationships>',
                ).encode("utf-8")
            out.writestr(info.filename, payload)
    return out_buffer.getvalue()


def zip_bomb_docx(entry_size: int = 80 * 1024 * 1024) -> bytes:
    """A valid-looking docx whose payload expands far beyond the limits."""
    base = simple_document(["ok"])
    source = zipfile.ZipFile(io.BytesIO(base))
    out_buffer = io.BytesIO()
    with zipfile.ZipFile(out_buffer, "w", zipfile.ZIP_DEFLATED) as out:
        for info in source.infolist():
            out.writestr(info.filename, source.read(info.filename))
        out.writestr("word/bomb.xml", b"0" * entry_size)
    return out_buffer.getvalue()


def zip_slip_docx() -> bytes:
    base = simple_document(["ok"])
    source = zipfile.ZipFile(io.BytesIO(base))
    out_buffer = io.BytesIO()
    with zipfile.ZipFile(out_buffer, "w", zipfile.ZIP_DEFLATED) as out:
        for info in source.infolist():
            out.writestr(info.filename, source.read(info.filename))
        out.writestr("../../etc/passwd", b"x")
    return out_buffer.getvalue()


def extract_all_part_texts(data: bytes) -> dict[str, str]:
    """Raw decoded text of every part — used by the privacy regression test."""
    archive = zipfile.ZipFile(io.BytesIO(data))
    result: dict[str, str] = {}
    for info in archive.infolist():
        payload = archive.read(info.filename)
        try:
            result[info.filename] = payload.decode("utf-8")
        except UnicodeDecodeError:
            result[info.filename] = payload.decode("latin-1", "replace")
    return result


def document_part_count(data: bytes) -> int:
    return len(zipfile.ZipFile(io.BytesIO(data)).namelist())


def rezip(data: bytes, mutate: dict | None = None, add: dict | None = None) -> bytes:
    """Rewrite named parts (``name -> str -> str``) and/or add new parts (``name -> bytes``)."""
    source = zipfile.ZipFile(io.BytesIO(data))
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as out:
        for info in source.infolist():
            payload = source.read(info.filename)
            if mutate and info.filename in mutate:
                payload = mutate[info.filename](payload.decode("utf-8")).encode("utf-8")
            out.writestr(info.filename, payload)
        for name, payload in (add or {}).items():
            out.writestr(name, payload)
    return buffer.getvalue()


def insert_in_body(data: bytes, snippet: str) -> bytes:
    """Append raw WordprocessingML (paragraphs) before the final ``w:sectPr``."""
    return rezip(data, {"word/document.xml": lambda xml: xml.replace("<w:sectPr", snippet + "<w:sectPr", 1)})
