"""Second round of hidden channels: people.xml, object names, bookmarks and the
references to them, legacy form fields, altChunk, PDF Info / JavaScript, SNILS
spelling variants. Checks are on the decompressed package / raw PDF bytes."""

from __future__ import annotations

import re
import zipfile
import io

import docx_builder as fx
import pytest
from fake_ner import FakeNerProvider
from src.anonymization.service import AnonymizationService
from src.domain.errors import UnsupportedDocxFeatureError, VerificationFailedError

NAME = "Кузнецова Ольга Дмитриевна"
INN = "7707083893"
EMAIL = "o.kuznetsova@example.com"
PLANTED = ("Кузнецов", "Ольг", INN, EMAIL)


def make_service(settings, **overrides) -> AnonymizationService:
    return AnonymizationService(
        settings.model_copy(update=overrides),
        ner_provider=FakeNerProvider({NAME: "PERSON"}),
    )


def parts(data: bytes) -> dict[str, str]:
    return fx.extract_all_part_texts(data)


def everything(data: bytes) -> str:
    return "\n".join(parts(data).values())


def assert_clean(data: bytes) -> None:
    text = everything(data)
    for value in PLANTED:
        assert value not in text, value


# -- people.xml --------------------------------------------------------------------
PEOPLE_REL = "http://schemas.microsoft.com/office/2011/relationships/people"
PEOPLE_CT = "application/vnd.openxmlformats-officedocument.wordprocessingml.people+xml"


def people_document() -> bytes:
    people = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w15:people xmlns:w15="http://schemas.microsoft.com/office/word/2012/wordml">'
        f'<w15:person w15:author="{NAME}"><w15:presenceInfo w15:providerId="AD" '
        f'w15:userId="S::{EMAIL}::1234"/></w15:person></w15:people>'
    )
    data = fx.document_with_comment(f"Директор {NAME}, ИНН {INN}.", "Проверить.")
    return fx.rezip(
        data,
        {
            "word/comments.xml": lambda x: x.replace('w:author="a"', f'w:author="{NAME}"'),
            "word/_rels/document.xml.rels": lambda x: x.replace(
                "</Relationships>",
                f'<Relationship Id="rIdPpl" Type="{PEOPLE_REL}" Target="people.xml"/></Relationships>',
            ),
            "[Content_Types].xml": lambda x: x.replace(
                "</Types>", f'<Override PartName="/word/people.xml" ContentType="{PEOPLE_CT}"/></Types>'
            ),
        },
        add={"word/people.xml": people.encode("utf-8")},
    )


def test_people_part_is_dropped_with_its_relationship_and_override(settings):
    source = people_document()
    assert "word/people.xml" in parts(source)

    result = make_service(settings).process(source)

    assert result.verified
    names = parts(result.content)
    assert "word/people.xml" not in names
    assert "people" not in names["word/_rels/document.xml.rels"]
    assert "people" not in names["[Content_Types].xml"]
    assert_clean(result.content)


# -- picture / shape names ---------------------------------------------------------
@pytest.mark.parametrize("sanitize", [True, False])
def test_picture_names_are_neutralised_regardless_of_the_sanitize_flag(settings, sanitize):
    file_name = f"паспорт {INN} {NAME}.png"
    data = fx.document_with_image(f"Директор {NAME}.")
    source = fx.rezip(
        data,
        {
            "word/document.xml": lambda x: re.sub(
                r'(<(?:pic:cNvPr|wp:docPr)\b[^>]*?name=")[^"]*(")', r"\1" + file_name + r"\2", x
            )
        },
    )
    assert file_name in everything(source)

    result = make_service(settings, sanitize_metadata=sanitize).process(source)

    assert result.verified
    assert_clean(result.content)
    assert "name=\"Object 1\"" in everything(result.content)


def test_vml_o_title_is_removed(settings):
    vml = (
        '<w:p><w:r><w:pict><v:shape xmlns:v="urn:schemas-microsoft-com:vml" '
        'xmlns:o="urn:schemas-microsoft-com:office:office" id="s1" style="width:10pt;height:10pt">'
        f'<v:imagedata o:title="{NAME} ИНН {INN}"/></v:shape></w:pict></w:r></w:p>'
    )
    source = fx.insert_in_body(fx.simple_document(["Текст."]), vml)
    assert NAME in everything(source)

    result = make_service(settings, sanitize_metadata=False).process(source)

    assert result.verified
    assert_clean(result.content)
    assert "o:title" not in everything(result.content)


def test_a_surviving_picture_name_fails_the_verification(settings):
    service = make_service(settings, send_unverified_with_warning=False)
    clean = service.process(fx.document_with_image("Фото.")).content
    tampered = fx.rezip(
        clean,
        {
            "word/document.xml": lambda x: re.sub(
                r'(<wp:docPr\b[^>]*?name=")[^"]*(")', r"\1scan.png\2", x, count=1
            )
        },
    )
    with pytest.raises(VerificationFailedError):
        service._verify(tampered, set())  # noqa: SLF001


# -- bookmarks and the references to them ------------------------------------------------
def bookmark_document(bookmark: str) -> bytes:
    snippet = (
        f'<w:p><w:bookmarkStart w:id="11" w:name="{bookmark}"/><w:r><w:t>Раздел</w:t></w:r>'
        '<w:bookmarkEnd w:id="11"/></w:p>'
        f'<w:p><w:hyperlink w:anchor="{bookmark}"><w:r><w:t>см. раздел</w:t></w:r></w:hyperlink></w:p>'
        '<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        f'<w:r><w:instrText xml:space="preserve"> PAGEREF {bookmark} \\h </w:instrText></w:r>'
        '<w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>1</w:t></w:r>'
        '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'
        f'<w:p><w:fldSimple w:instr=" REF {bookmark} \\h "><w:r><w:t>ссылка</w:t></w:r></w:fldSimple></w:p>'
    )
    return fx.insert_in_body(fx.simple_document(["Обычный текст."]), snippet)


def references(data: bytes) -> dict[str, str | list[str]]:
    xml = parts(data)["word/document.xml"]
    return {
        "bookmark": re.search(r'<w:bookmarkStart [^>]*w:name="([^"]*)"', xml).group(1),
        "anchor": re.search(r'w:anchor="([^"]*)"', xml).group(1),
        "pageref": re.search(r"PAGEREF (\S+)", xml).group(1),
        "ref": re.search(r"REF (\S+) ", xml.replace("PAGEREF", "")).group(1),
    }


@pytest.mark.parametrize("bookmark", [f"b{INN}", f"ИНН_{INN}"])
def test_renamed_bookmark_keeps_every_reference_in_step(settings, bookmark):
    result = make_service(settings).process(bookmark_document(bookmark))

    assert result.verified
    assert INN not in everything(result.content)
    refs = references(result.content)
    assert len(set(refs.values())) == 1, refs  # bookmark == anchor == both field references


def test_word_generated_bookmarks_are_left_alone(settings):
    # A _Toc number that happens to pass the INN checksum must not be renamed.
    bookmark = f"_Toc{INN}"
    result = make_service(settings).process(bookmark_document(bookmark))

    assert result.verified
    refs = references(result.content)
    assert set(refs.values()) == {bookmark}


# -- legacy form fields and content controls -------------------------------------------
def test_form_field_texts_are_anonymized(settings):
    form = (
        '<w:p><w:r><w:fldChar w:fldCharType="begin"><w:ffData><w:name w:val="Text1"/>'
        f'<w:helpText w:type="text" w:val="Телефон {EMAIL}"/>'
        f'<w:textInput><w:default w:val="ИНН {INN}"/></w:textInput></w:ffData></w:fldChar></w:r>'
        '<w:r><w:instrText xml:space="preserve"> FORMTEXT </w:instrText></w:r>'
        '<w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>поле</w:t></w:r>'
        '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'
        '<w:p><w:sdt><w:sdtPr><w:dropDownList>'
        f'<w:listItem w:displayText="{NAME}" w:value="{EMAIL}"/></w:dropDownList></w:sdtPr>'
        '<w:sdtContent><w:r><w:t>выбор</w:t></w:r></w:sdtContent></w:sdt></w:p>'
    )
    source = fx.insert_in_body(fx.simple_document([f"Анкета {NAME}."]), form)
    assert INN in everything(source) and EMAIL in everything(source)

    result = make_service(settings).process(source)

    assert result.verified
    assert_clean(result.content)


# -- altChunk -----------------------------------------------------------------------------
def alt_chunk_document() -> bytes:
    chunk = (
        '<w:altChunk xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'r:id="rIdAlt1"/>'
    )
    html = f"<html><body><p>{NAME}, ИНН {INN}, {EMAIL}</p></body></html>".encode("utf-8")
    return fx.rezip(
        fx.simple_document(["Текст."]),
        {
            "word/document.xml": lambda x: x.replace("<w:sectPr", chunk + "<w:sectPr", 1),
            "word/_rels/document.xml.rels": lambda x: x.replace(
                "</Relationships>",
                '<Relationship Id="rIdAlt1" Type="http://schemas.openxmlformats.org/'
                'officeDocument/2006/relationships/aFChunk" Target="afchunk.htm"/></Relationships>',
            ),
            "[Content_Types].xml": lambda x: x.replace(
                "</Types>", '<Default Extension="htm" ContentType="text/html"/></Types>'
            ),
        },
        add={"word/afchunk.htm": html},
    )


def test_alt_chunk_is_rejected_in_strict_mode(settings):
    with pytest.raises(UnsupportedDocxFeatureError) as raised:
        make_service(settings, strict_mode=True).process(alt_chunk_document())
    assert raised.value.detail == "alt_chunk"


def test_alt_chunk_is_removed_when_strict_mode_is_off(settings):
    result = make_service(settings, strict_mode=False).process(alt_chunk_document())

    assert result.verified
    names = parts(result.content)
    assert "word/afchunk.htm" not in names
    assert "altChunk" not in names["word/document.xml"]
    assert "afchunk" not in names["word/_rels/document.xml.rels"].lower()
    assert_clean(result.content)


# -- SNILS spelling variants ---------------------------------------------------------------
@pytest.mark.parametrize("separator", [chr(0xA0), chr(0x202F), " "])
def test_snils_with_a_non_breaking_space_in_docx(settings, separator):
    source = fx.simple_document([f"СНИЛС 112-233-445{separator}95 сотрудника."])
    result = make_service(settings).process(source)

    assert result.verified
    text = everything(result.content)
    assert "112-233-445" not in text and "[SNILS_1]" in text


def test_pdf_snils_with_soft_hyphens_and_nbsp():
    from src.anonymization.presidio_engine import DetectionEngine
    from src.pdf.text_map import build_page_map

    class FakePage:
        def get_text(self, kind):
            return [
                (72, 72, 100, 84, "СНИЛС", 0, 0, 0),
                (104, 72, 200, 84, "112" + chr(0xAD) + "233" + chr(0xAD) + "445" + chr(0xA0) + "95", 0, 0, 1),
            ]

    page_map = build_page_map(FakePage())
    hits = DetectionEngine(ner_provider=None).detect(page_map.text, use_ner=False)
    assert any(h.entity_type == "SNILS" for h in hits)
    assert page_map.rects_for(6, len(page_map.text))


# -- PDF Info keys, JavaScript, actions -------------------------------------------------------
def hidden_pdf() -> bytes:
    pymupdf = pytest.importorskip("pymupdf", reason="PyMuPDF (the optional pdf extra) is not installed")
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), "Quarterly report.", fontname="helv", fontsize=12)
    document.set_metadata({"title": "Report"})
    info_xref = int(document.xref_get_key(-1, "Info")[1].split()[0])
    document.xref_set_key(info_xref, "Company", f"(John Smith INN {INN})")
    catalog = document.pdf_catalog()
    script = document.get_new_xref()
    document.update_object(script, f"<< /S /JavaScript /JS (var c='john.smith@example.com {INN}';) >>")
    document.xref_set_key(catalog, "OpenAction", f"{script} 0 R")
    document.xref_set_key(catalog, "AA", f"<< /WC {script} 0 R >>")
    document.xref_set_key(page.xref, "AA", f"<< /O {script} 0 R >>")
    document.xref_set_key(catalog, "Names", f"<< /JavaScript << /Names [(init) {script} 0 R] >> >>")
    data = document.tobytes()
    document.close()
    return data


def test_pdf_info_keys_and_javascript_are_removed(settings):

    pymupdf = pytest.importorskip("pymupdf")
    source = hidden_pdf()
    assert any(b"JavaScript" in blob.encode("latin-1") for blob in _blobs(source))

    service = AnonymizationService(settings, ner_provider=FakeNerProvider({"John Smith": "PERSON"}))
    result = service.process_pdf(source)

    assert result.verified
    for blob in _blobs(result.content):
        for value in ("JavaScript", "var c=", "Company", "john.smith@example.com", "John Smith", INN):
            assert value not in blob, value
    out = pymupdf.open(stream=result.content, filetype="pdf")
    try:
        catalog = out.pdf_catalog()
        assert out.xref_get_key(catalog, "OpenAction")[0] == "null"
        assert out.xref_get_key(catalog, "AA")[0] == "null"
        assert out.xref_get_key(out[0].xref, "AA")[0] == "null"
        info_xref = int(out.xref_get_key(-1, "Info")[1].split()[0])
        assert "Company" not in out.xref_get_keys(info_xref)
    finally:
        out.close()


def test_pdf_verification_rejects_leftover_active_content_and_info_keys(settings):
    from src.pdf.redactor import PdfRedactor

    source = hidden_pdf()
    redactor = PdfRedactor(settings, AnonymizationService(settings, ner_provider=FakeNerProvider())._engine)  # noqa: SLF001
    with pytest.raises(VerificationFailedError):
        redactor._verify(source, set())  # noqa: SLF001


def _blobs(data: bytes) -> list[str]:
    import zlib

    blobs = [data.decode("latin-1")]
    for match in re.finditer(rb"stream\r?\n(.*?)endstream", data, re.S):
        try:
            blobs.append(zlib.decompress(match.group(1)).decode("latin-1"))
        except zlib.error:
            pass
    return blobs


def test_a_bookmark_named_after_a_person_is_renamed_without_collisions(settings):
    service = AnonymizationService(
        settings,
        ner_provider=FakeNerProvider({"Кузнецова Ольга": "PERSON", "Иванов Иван": "PERSON"}),
    )
    snippet = "".join(
        f'<w:p><w:bookmarkStart w:id="{i}" w:name="{name}"/><w:r><w:t>x</w:t></w:r>'
        f'<w:bookmarkEnd w:id="{i}"/></w:p><w:p><w:hyperlink w:anchor="{name}"><w:r><w:t>y</w:t>'
        "</w:r></w:hyperlink></w:p>"
        for i, name in ((1, "Кузнецова_Ольга"), (2, "Иванов_Иван"))
    )
    source = fx.insert_in_body(fx.simple_document(["Текст."]), snippet)

    result = service.process(source)

    xml = parts(result.content)["word/document.xml"]
    names = re.findall(r'<w:bookmarkStart [^>]*w:name="([^"]*)"', xml)
    anchors = re.findall(r'w:anchor="([^"]*)"', xml)
    assert result.verified
    assert len(set(names)) == 2 and names == anchors
    assert "Кузнецов" not in xml and "Иванов" not in xml
