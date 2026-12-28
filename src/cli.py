"""Command line front end: anonymize local DOCX / DOC / PDF files.

    docanonym INPUT... [-o OUTPUT] [--overwrite] [--strict]
    python -m src.cli INPUT...

Same pipeline as the VK Teams bot (:class:`AnonymizationService`), no network,
nothing kept after the run. Document text never reaches a log or a message:
errors are reported by error code only, logging goes through the PII-safe
``job_log`` / ``PiiRedactionFilter``.

Exit codes
    0  every file was anonymized and the re-scan confirmed the result is clean
    1  at least one file failed (message by error code, no document text)
    2  usage error
    3  at least one result is unverified: the re-scan could not confirm it is
       clean. Without --strict the file is still written (with a warning on
       stderr); with --strict it is NOT written.
If a run has both failures and unverified results, the exit code is 1.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import time
import warnings
from pathlib import Path

from pydantic import ValidationError

from src.config import Settings
from src.domain.errors import (
    AnonymizerError,
    ErrorCode,
    FileTooLargeError,
    VerificationFailedError,
    user_message,
)
from src.logging_config import configure_logging, get_logger, job_log

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2
EXIT_UNVERIFIED = 3

_EXIT_CODES_HELP = """\
exit codes:
  0  all files anonymized and verified
  1  at least one file failed (the message names the error code only)
  2  usage error
  3  at least one result could not be verified as clean. Without --strict
     the file is still written, with a warning on stderr; with --strict it
     is not written. A run with both failures and unverified results
     exits 1.
"""

# Same meaning as the bot's Russian user messages, for the command line.
_MESSAGES_EN = {
    ErrorCode.UNSUPPORTED_FILE: "unsupported file: only DOCX, DOC and PDF documents are accepted",
    ErrorCode.FILE_TOO_LARGE: "file is too large (limit {max_mb} MB, see MAX_FILE_SIZE_MB)",
    ErrorCode.INVALID_DOCX: "the file is damaged or is not a valid DOCX",
    ErrorCode.UNSUPPORTED_DOCX_FEATURE: (
        "the document contains elements that cannot be anonymized safely "
        "(tracked changes, hidden text, macros or embedded objects); rejected"
    ),
    ErrorCode.INVALID_PDF: "the file is damaged or is not a valid PDF",
    ErrorCode.ENCRYPTED_PDF: "the PDF is password protected; remove the protection and retry",
    ErrorCode.SCANNED_PDF: (
        "the PDF has no extractable text (looks like a scan); OCR is not supported"
    ),
    ErrorCode.UNSUPPORTED_PDF_FEATURE: (
        "the PDF has form fields or embedded files that cannot be verified; rejected"
    ),
    ErrorCode.PDF_SUPPORT_NOT_INSTALLED: (
        "PDF support is not installed: PyMuPDF is an optional component "
        "(AGPL-3.0). Install it with: pip install pymupdf==1.26.7 "
        "(or, from a checkout of this repository: pip install -e \".[pdf]\")"
    ),
    ErrorCode.DOC_CONVERSION_FAILED: (
        "could not convert the legacy DOC (LibreOffice 'soffice' is required); "
        "re-save it as DOCX and retry"
    ),
    ErrorCode.ANONYMIZATION_FAILED: "could not anonymize the document",
    ErrorCode.VERIFICATION_FAILED: (
        "verification failed: data that could not be anonymized remains in the document"
    ),
    ErrorCode.INTERNAL_ERROR: "internal error while processing the document",
}

UNVERIFIED_WARNING = (
    "could not confirm that all confidential data was removed; the result may "
    "still contain residual data - check it manually before use"
)

logger = get_logger("anonymizer.cli")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="docanonym",
        description=(
            "Anonymize DOCX, DOC and PDF files locally: no network, no cloud "
            "or LLM services, nothing is kept. A DOC is returned as DOCX."
        ),
        epilog=_EXIT_CODES_HELP,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("inputs", nargs="+", metavar="INPUT", help="document(s) to anonymize")
    parser.add_argument(
        "-o",
        "--output",
        metavar="OUTPUT",
        help=(
            "output file (one input) or an existing directory (one or more "
            "inputs). Default: <stem>.anonymized<ext> next to each input"
        ),
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="replace an existing output file (the input is never overwritten)",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="do not write a result that could not be verified as clean (exit code 3)",
    )
    return parser


def _error_text(code: str, settings: Settings) -> str:
    template = _MESSAGES_EN.get(code)
    if template is None:
        return user_message(code, max_mb=settings.max_file_size_mb)
    return template.format(max_mb=settings.max_file_size_mb)


def _fail(path: Path, code: str, settings: Settings) -> None:
    print(f"error: {path}: {_error_text(code, settings)} [{code}]", file=sys.stderr)


def _not_written(path: Path) -> None:
    print(f"error: {path}: result not written (--strict): {UNVERIFIED_WARNING}", file=sys.stderr)


def _is_an_input(destination: Path, inputs: list[Path]) -> bool:
    """True if ``destination`` is any input of this run, however it is spelled.

    ``os.path.samefile`` also catches hard links and symlinks; a destination
    that does not exist yet cannot be one, but is compared by resolved path
    in case an input is spelled differently.
    """
    for candidate in inputs:
        try:
            if destination.exists() and os.path.samefile(destination, candidate):
                return True
            if destination.resolve() == candidate.resolve():
                return True
        except OSError:
            continue
    return False


def _configure_streams() -> None:
    """File names may not be encodable on this console: never crash on print."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(errors="backslashreplace")
            except (OSError, ValueError):  # pragma: no cover - exotic stream
                pass


def _settings_or_none() -> Settings | None:
    """``Settings()``, or ``None`` after a one-line message naming the setting."""
    try:
        return Settings()
    except ValidationError as exc:
        names = sorted(
            {str(err["loc"][0]).upper() for err in exc.errors() if err.get("loc")}
        )
        # Only setting names and the validator's generic message: never the value.
        reason = exc.errors()[0].get("msg", "invalid value") if exc.errors() else "invalid value"
        print(
            f"docanonym: error: invalid setting {', '.join(names) or '?'}: {reason}",
            file=sys.stderr,
        )
        return None


def _output_path(source: Path, extension: str, output: Path | None) -> Path:
    name = f"{source.stem}.anonymized{extension}"
    if output is None:
        return source.with_name(name)
    if output.is_dir():
        return output / name
    return output


def _process_one(
    service,
    settings: Settings,
    source: Path,
    output: Path | None,
    inputs: list[Path],
    args: argparse.Namespace,
    claimed: set[Path],
    strict: bool,
) -> int:
    """Handle one input. Returns EXIT_OK, EXIT_ERROR or EXIT_UNVERIFIED."""
    started = time.monotonic()
    try:
        if not source.is_file():
            print(f"error: {source}: not a file", file=sys.stderr)
            return EXIT_ERROR
        if source.stat().st_size > settings.max_file_size_bytes:
            raise FileTooLargeError(detail="size")
        data = source.read_bytes()
        try:
            source_format, result = service.process_document(data)
        finally:
            data = b""
    except AnonymizerError as exc:
        if isinstance(exc, VerificationFailedError):
            # The service itself refused an unverified result (the
            # SEND_UNVERIFIED_WITH_WARNING=false setting): same as --strict.
            _not_written(source)
            job_log(logger, logging.WARNING, "job", status="unverified", verified=False)
            return EXIT_UNVERIFIED
        _fail(source, exc.code, settings)
        job_log(
            logger, logging.WARNING, "job", status="failed", error_code=exc.code, detail=exc.detail
        )
        return EXIT_ERROR
    except OSError:
        print(f"error: {source}: cannot read the file", file=sys.stderr)
        return EXIT_ERROR
    except Exception:  # noqa: BLE001 - never echo document content
        _fail(source, ErrorCode.INTERNAL_ERROR, settings)
        job_log(
            logger, logging.WARNING, "job", status="failed", error_code=ErrorCode.INTERNAL_ERROR
        )
        return EXIT_ERROR

    destination = _output_path(source, source_format.output_extension, output)
    if _is_an_input(destination, inputs):
        print(f"error: {source}: refusing to overwrite an input file", file=sys.stderr)
        return EXIT_ERROR
    key = destination.resolve()
    if key in claimed:
        print(
            f"error: {destination}: another input of this run already writes there",
            file=sys.stderr,
        )
        return EXIT_ERROR

    verified = result.verified
    if not verified and strict:
        _not_written(source)
        job_log(
            logger, logging.WARNING, "job", status="unverified", verified=False,
            source_format=source_format.value,
        )
        return EXIT_UNVERIFIED

    try:
        with open(destination, "wb" if args.overwrite else "xb") as handle:
            handle.write(result.content)
    except FileExistsError:
        print(f"error: {destination}: already exists (use --overwrite)", file=sys.stderr)
        return EXIT_ERROR
    except OSError:
        print(f"error: {destination}: cannot write the output file", file=sys.stderr)
        return EXIT_ERROR
    claimed.add(key)

    print(f"{source} -> {destination}")
    if not verified:
        print(f"warning: {destination}: {UNVERIFIED_WARNING}", file=sys.stderr)
    job_log(
        logger, logging.INFO, "job",
        status="success",
        verified=verified,
        entities=result.entity_count,
        entity_types=sorted(result.entity_types),
        parts=result.parts_processed,
        source_format=source_format.value,
        format=source_format.output_extension.lstrip("."),
        durationMs=int((time.monotonic() - started) * 1000),
    )
    return EXIT_OK if verified else EXIT_UNVERIFIED


def main(argv: list[str] | None = None, *, service=None, settings: Settings | None = None) -> int:
    """Run the CLI and return the exit code. ``service``/``settings`` are injectable for tests."""
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:  # argparse: 0 for --help, 2 for a usage error
        return exc.code if isinstance(exc.code, int) else EXIT_USAGE

    _configure_streams()

    output: Path | None = Path(args.output) if args.output else None
    if output is not None:
        separators = (os.sep, os.altsep or os.sep)
        wants_directory = len(args.inputs) > 1 or args.output.endswith(separators)
        if wants_directory and not output.is_dir():
            parser.print_usage(sys.stderr)
            print(
                "docanonym: error: -o must be an existing directory when several inputs "
                "are given or when it ends with a path separator",
                file=sys.stderr,
            )
            return EXIT_USAGE

    if settings is None:
        settings = _settings_or_none()
        if settings is None:
            return EXIT_USAGE
    # SEND_UNVERIFIED_WITH_WARNING=false means the same as --strict.
    strict = args.strict or not settings.send_unverified_with_warning
    configure_logging(
        settings.log_level if "log_level" in settings.model_fields_set else "WARNING",
        stream=sys.stderr,
    )

    if service is None:
        # Built once per run. The service always returns an unverified result
        # instead of raising; --strict decides here whether it is written.
        # pymorphy2 (via natasha) still imports pkg_resources and warns about it.
        warnings.filterwarnings("ignore", message="pkg_resources is deprecated")
        from src.anonymization.service import AnonymizationService

        service = AnonymizationService(
            settings.model_copy(update={"send_unverified_with_warning": True})
        )

    claimed: set[Path] = set()
    inputs = [Path(item) for item in args.inputs]
    codes = [
        _process_one(service, settings, item, output, inputs, args, claimed, strict)
        for item in inputs
    ]
    if EXIT_ERROR in codes:
        return EXIT_ERROR
    if EXIT_UNVERIFIED in codes:
        return EXIT_UNVERIFIED
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
