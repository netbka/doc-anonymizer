"""The command line front end (src/cli.py), over real generated documents."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from pathlib import Path

import doc_builder as dfx
import docx_builder as fx
import pytest
from fake_ner import FakeNerProvider
from src import cli
from src.anonymization.service import AnonymizationResult, AnonymizationService
from src.domain.errors import ErrorCode
from src.domain.formats import SourceFormat

ROOT = Path(__file__).resolve().parents[2]

PERSON = "Иванов Иван Петрович"
INN = "7707083893"
PERSON_EN = "Ivanov Ivan"


@pytest.fixture(autouse=True)
def _restore_logging():
    """cli.main() reconfigures the root logger; keep other tests unaffected."""
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    yield
    root.handlers[:] = handlers
    root.setLevel(level)


@pytest.fixture
def service(settings) -> AnonymizationService:
    return AnonymizationService(settings, ner_provider=FakeNerProvider({PERSON: "PERSON"}))


def make_docx(path: Path) -> Path:
    path.write_bytes(
        fx.simple_document([f"Директор {PERSON} подписал акт.", f"ИНН организации {INN}."])
    )
    return path


def text_of(data: bytes) -> str:
    return "\n".join(fx.extract_all_part_texts(data).values())


class StubService:
    """Stands in for the pipeline to produce an unverified result."""

    def __init__(self, verified: bool = False) -> None:
        self.verified = verified
        self.calls = 0

    def process_document(self, source: bytes):
        self.calls += 1
        return SourceFormat.DOCX, AnonymizationResult(content=b"OUTPUT", verified=self.verified)


# -- happy paths ---------------------------------------------------------------
def test_docx_happy_path(tmp_path, settings, service, capsys):
    source = make_docx(tmp_path / "act.docx")

    code = cli.main([str(source)], service=service, settings=settings)

    assert code == 0
    output = tmp_path / "act.anonymized.docx"
    assert output.is_file()
    content = text_of(output.read_bytes())
    assert PERSON not in content and INN not in content
    assert "[PERSON_1]" in content
    captured = capsys.readouterr()
    # Nothing from the document is ever printed.
    assert PERSON not in captured.out + captured.err and INN not in captured.out + captured.err


def test_the_input_is_never_modified(tmp_path, settings, service):
    source = make_docx(tmp_path / "act.docx")
    before = source.read_bytes()
    assert cli.main([str(source)], service=service, settings=settings) == 0
    assert source.read_bytes() == before


@pytest.mark.skipif(
    not dfx.libreoffice_available(), reason="LibreOffice (soffice) is not installed"
)
def test_doc_comes_back_as_docx(tmp_path, settings):
    source = tmp_path / "old.doc"
    source.write_bytes(dfx.make_doc([f"Директор {PERSON} подписал договор."]))
    service = AnonymizationService(settings, ner_provider=FakeNerProvider({PERSON: "PERSON"}))

    assert cli.main([str(source)], service=service, settings=settings) == 0

    output = tmp_path / "old.anonymized.docx"
    assert output.is_file() and not (tmp_path / "old.anonymized.doc").exists()
    assert PERSON not in text_of(output.read_bytes())


def test_the_format_is_detected_from_bytes_not_the_name(tmp_path, settings, service):
    source = tmp_path / "report.pdf"  # actually a DOCX
    source.write_bytes(make_docx(tmp_path / "tmp.docx").read_bytes())

    assert cli.main([str(source)], service=service, settings=settings) == 0
    assert (tmp_path / "report.anonymized.docx").is_file()


def test_pdf_happy_path(tmp_path, settings):
    pytest.importorskip("pymupdf", reason="PyMuPDF (the optional pdf extra) is not installed")
    import pdf_builder as pfx

    source = tmp_path / "contract.pdf"
    source.write_bytes(pfx.simple_pdf([[f"Director {PERSON_EN} signed the contract."]]))
    service = AnonymizationService(settings, ner_provider=FakeNerProvider({PERSON_EN: "PERSON"}))

    assert cli.main([str(source)], service=service, settings=settings) == 0

    output = tmp_path / "contract.anonymized.pdf"
    assert output.is_file()
    assert PERSON_EN not in pfx.extracted_text(output.read_bytes())


def test_pdf_without_pymupdf_fails_cleanly(tmp_path, settings, service, capsys, no_pymupdf):
    source = tmp_path / "contract.pdf"
    source.write_bytes(b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n")

    code = cli.main([str(source)], service=service, settings=settings)

    assert code == 1
    err = capsys.readouterr().err
    assert ErrorCode.PDF_SUPPORT_NOT_INSTALLED in err
    assert "PyMuPDF" in err and "pip install" in err and ".[pdf]" in err
    assert not (tmp_path / "contract.anonymized.pdf").exists()


# -- output naming and overwrite ----------------------------------------------
def test_existing_output_is_refused_unless_overwrite(tmp_path, settings, service, capsys):
    source = make_docx(tmp_path / "act.docx")
    existing = tmp_path / "act.anonymized.docx"
    existing.write_bytes(b"keep me")

    assert cli.main([str(source)], service=service, settings=settings) == 1
    assert existing.read_bytes() == b"keep me"
    assert "--overwrite" in capsys.readouterr().err

    assert cli.main([str(source), "--overwrite"], service=service, settings=settings) == 0
    assert existing.read_bytes() != b"keep me"


def test_the_input_is_never_overwritten_even_with_overwrite(tmp_path, settings, service):
    source = make_docx(tmp_path / "act.docx")
    before = source.read_bytes()

    code = cli.main([str(source), "-o", str(source), "--overwrite"], service=service, settings=settings)

    assert code == 1
    assert source.read_bytes() == before


def test_output_file_for_a_single_input(tmp_path, settings, service):
    source = make_docx(tmp_path / "act.docx")
    target = tmp_path / "clean.docx"

    assert cli.main([str(source), "-o", str(target)], service=service, settings=settings) == 0
    assert target.is_file()
    assert not (tmp_path / "act.anonymized.docx").exists()


def test_output_directory_for_several_inputs(tmp_path, settings, service):
    first = make_docx(tmp_path / "a.docx")
    second = make_docx(tmp_path / "b.docx")
    out = tmp_path / "out"
    out.mkdir()

    code = cli.main([str(first), str(second), "-o", str(out)], service=service, settings=settings)

    assert code == 0
    assert (out / "a.anonymized.docx").is_file() and (out / "b.anonymized.docx").is_file()


def test_several_inputs_need_an_existing_output_directory(tmp_path, settings, service, capsys):
    first = make_docx(tmp_path / "a.docx")
    second = make_docx(tmp_path / "b.docx")

    code = cli.main(
        [str(first), str(second), "-o", str(tmp_path / "missing")],
        service=service,
        settings=settings,
    )

    assert code == 2
    assert "directory" in capsys.readouterr().err
    assert not (tmp_path / "a.anonymized.docx").exists()


def test_same_output_for_two_inputs_is_not_silently_merged(tmp_path, settings, service):
    one = tmp_path / "x"
    two = tmp_path / "y"
    one.mkdir()
    two.mkdir()
    first = make_docx(one / "act.docx")
    second = make_docx(two / "act.docx")
    out = tmp_path / "out"
    out.mkdir()

    code = cli.main(
        [str(first), str(second), "-o", str(out), "--overwrite"],
        service=service,
        settings=settings,
    )

    assert code == 1
    assert (out / "act.anonymized.docx").is_file()


# -- usage -----------------------------------------------------------------------
def test_no_arguments_is_a_usage_error(settings, service, capsys):
    assert cli.main([], service=service, settings=settings) == 2
    assert "usage" in capsys.readouterr().err.lower()


def test_unknown_option_is_a_usage_error(settings, service):
    assert cli.main(["--nope", "x.docx"], service=service, settings=settings) == 2


def test_help_documents_the_exit_codes(capsys):
    assert cli.main(["--help"]) == 0
    out = capsys.readouterr().out
    assert "--overwrite" in out and "--strict" in out and "exit codes" in out


def test_module_entry_point_runs(tmp_path):
    completed = subprocess.run(
        [sys.executable, "-m", "src.cli"], cwd=ROOT, capture_output=True, text=True, timeout=120
    )
    assert completed.returncode == 2
    assert "usage" in completed.stderr.lower()


# -- errors --------------------------------------------------------------------
def test_a_non_document_is_an_error_without_leaking_its_content(
    tmp_path, settings, service, capsys
):
    source = tmp_path / "notes.docx"
    source.write_text(f"Секретно: {PERSON}, ИНН {INN}", encoding="utf-8")

    code = cli.main([str(source)], service=service, settings=settings)

    assert code == 1
    captured = capsys.readouterr()
    assert ErrorCode.UNSUPPORTED_FILE in captured.err
    assert PERSON not in captured.out + captured.err and INN not in captured.out + captured.err
    assert not (tmp_path / "notes.anonymized.docx").exists()


def test_a_missing_file_is_an_error(tmp_path, settings, service):
    assert cli.main([str(tmp_path / "nope.docx")], service=service, settings=settings) == 1


def test_a_broken_docx_is_an_error(tmp_path, settings, service, capsys):
    source = tmp_path / "bad.docx"
    source.write_bytes(b"PK\x03\x04" + b"garbage" * 20)

    assert cli.main([str(source)], service=service, settings=settings) == 1
    assert ErrorCode.INVALID_DOCX in capsys.readouterr().err


def test_max_file_size_is_applied(tmp_path, settings, service, capsys):
    source = make_docx(tmp_path / "act.docx")
    small = settings.model_copy(update={"max_file_size_mb": 0})

    assert cli.main([str(source)], service=service, settings=small) == 1
    assert ErrorCode.FILE_TOO_LARGE in capsys.readouterr().err
    assert not (tmp_path / "act.anonymized.docx").exists()


def test_one_failure_does_not_stop_the_other_files(tmp_path, settings, service):
    bad = tmp_path / "bad.docx"
    bad.write_text("not a document")
    good = make_docx(tmp_path / "good.docx")

    assert cli.main([str(bad), str(good)], service=service, settings=settings) == 1
    assert (tmp_path / "good.anonymized.docx").is_file()


# -- unverified results ---------------------------------------------------------
def test_unverified_result_is_written_with_a_warning_and_exit_3(
    tmp_path, settings, capsys
):
    source = make_docx(tmp_path / "act.docx")

    code = cli.main([str(source)], service=StubService(verified=False), settings=settings)

    assert code == 3
    assert (tmp_path / "act.anonymized.docx").read_bytes() == b"OUTPUT"
    err = capsys.readouterr().err
    assert "warning" in err and "act.anonymized.docx" in err


def test_strict_does_not_write_an_unverified_result(tmp_path, settings, capsys):
    source = make_docx(tmp_path / "act.docx")

    code = cli.main(
        [str(source), "--strict"], service=StubService(verified=False), settings=settings
    )

    assert code == 3
    assert not (tmp_path / "act.anonymized.docx").exists()
    assert "--strict" in capsys.readouterr().err


def test_strict_still_writes_a_verified_result(tmp_path, settings, service):
    source = make_docx(tmp_path / "act.docx")
    assert cli.main([str(source), "--strict"], service=service, settings=settings) == 0
    assert (tmp_path / "act.anonymized.docx").is_file()


def test_the_env_setting_that_forbids_unverified_output_acts_like_strict(
    tmp_path, settings
):
    source = make_docx(tmp_path / "act.docx")
    settings = settings.model_copy(update={"send_unverified_with_warning": False})

    code = cli.main([str(source)], service=StubService(verified=False), settings=settings)

    assert code == 3
    assert not (tmp_path / "act.anonymized.docx").exists()


def test_a_service_level_verification_failure_is_exit_3_and_not_written(
    tmp_path, settings, capsys
):
    from src.domain.errors import VerificationFailedError

    class Refusing:
        def process_document(self, source: bytes):
            raise VerificationFailedError(detail="residual_value")

    source = make_docx(tmp_path / "act.docx")
    assert cli.main([str(source)], service=Refusing(), settings=settings) == 3
    assert not (tmp_path / "act.anonymized.docx").exists()


def test_failure_takes_precedence_over_unverified(tmp_path, settings):
    bad = tmp_path / "bad.docx"
    bad.write_text("not a document")
    good = make_docx(tmp_path / "good.docx")

    class Mixed:
        def process_document(self, source: bytes):
            from src.domain.errors import UnsupportedFileError

            if source.startswith(b"not"):
                raise UnsupportedFileError()
            return SourceFormat.DOCX, AnonymizationResult(content=b"X", verified=False)

    assert cli.main([str(bad), str(good)], service=Mixed(), settings=settings) == 1


def test_the_service_is_built_once_per_run(tmp_path, settings, monkeypatch):
    built = []

    class Counting(StubService):
        def __init__(self, *a, **k):
            super().__init__(verified=True)
            built.append(1)

    monkeypatch.setattr("src.anonymization.service.AnonymizationService", Counting)
    first = make_docx(tmp_path / "a.docx")
    second = make_docx(tmp_path / "b.docx")

    assert cli.main([str(first), str(second)], settings=settings) == 0
    assert len(built) == 1


# -- review round: overwrite safety, encodings, settings, -o with a separator --------
def test_a_hard_link_to_the_input_is_never_overwritten(tmp_path, settings, service):
    source = make_docx(tmp_path / "orig.docx")
    alias = tmp_path / "alias.docx"
    try:
        os.link(source, alias)
    except (OSError, NotImplementedError):
        pytest.skip("hard links are not available here")
    before = source.read_bytes()

    code = cli.main(
        [str(source), "-o", str(alias), "--overwrite"], service=service, settings=settings
    )

    assert code == 1
    assert source.read_bytes() == before and alias.read_bytes() == before


def test_a_later_input_that_is_an_earlier_output_is_protected(tmp_path, settings, service):
    first = make_docx(tmp_path / "b.docx")
    second = make_docx(tmp_path / "b.anonymized.docx")
    before = second.read_bytes()

    code = cli.main(
        [str(first), str(second), "--overwrite"], service=service, settings=settings
    )

    assert code == 1
    assert second.read_bytes() == before
    assert (tmp_path / "b.anonymized.anonymized.docx").is_file()


def test_output_with_a_trailing_separator_is_a_directory(tmp_path, settings, service):
    source = make_docx(tmp_path / "act.docx")
    missing = str(tmp_path / "nodir") + os.sep

    assert cli.main([str(source), "-o", missing], service=service, settings=settings) == 2
    assert not (tmp_path / "nodir").exists()

    existing = tmp_path / "out"
    existing.mkdir()
    assert cli.main([str(source), "-o", str(existing) + os.sep],
                    service=service, settings=settings) == 0
    assert (existing / "act.anonymized.docx").is_file()


def test_printing_a_name_the_console_cannot_encode_does_not_crash(
    tmp_path, settings, service, monkeypatch
):
    import io

    source = make_docx(tmp_path / "отчёт.docx")
    out = io.TextIOWrapper(io.BytesIO(), encoding="ascii", errors="strict")
    err = io.TextIOWrapper(io.BytesIO(), encoding="ascii", errors="strict")
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", err)

    code = cli.main([str(source)], service=service, settings=settings)

    assert code == 0
    assert (tmp_path / "отчёт.anonymized.docx").is_file()
    out.flush()
    assert chr(92).encode() + b"u" in out.buffer.getvalue()


def test_an_invalid_setting_is_a_one_line_usage_error(tmp_path, monkeypatch, capsys):
    source = make_docx(tmp_path / "act.docx")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MAX_FILE_SIZE_MB", "abc")

    code = cli.main([str(source)])

    err = capsys.readouterr().err
    assert code == 2
    assert "MAX_FILE_SIZE_MB" in err
    assert "Traceback" not in err and "abc" not in err
    assert len(err.strip().splitlines()) == 1
