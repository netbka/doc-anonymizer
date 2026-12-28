"""Binary ``.doc`` fixtures.

There is no library that *writes* the legacy binary Word format, so a real
fixture is produced the only way that is honest: build a ``.docx`` with
python-docx and let the same headless LibreOffice the production path uses
convert it down to ``.doc``. Outside a container that may not be installed, so
:func:`libreoffice_available` lets a test skip - but the container run, which
is how this project's tests are actually validated, has it and must not skip.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

import docx_builder as fx

DOC_FILTER = "doc:MS Word 97"


def libreoffice_available() -> bool:
    return shutil.which("soffice") is not None


def make_doc(paragraphs: list[str], timeout: int = 120) -> bytes:
    """A real OLE2 ``.doc`` carrying ``paragraphs``."""
    source = fx.simple_document(paragraphs)
    work = Path(tempfile.mkdtemp(prefix=f"docfix-{uuid.uuid4().hex[:8]}-"))
    try:
        profile = work / "profile"
        out_dir = work / "out"
        profile.mkdir()
        out_dir.mkdir()
        source_path = work / "source.docx"
        source_path.write_bytes(source)
        subprocess.run(  # noqa: S603 - fixed argv, test-only helper
            [
                "soffice",
                f"-env:UserInstallation={profile.resolve().as_uri()}",
                "--headless",
                "--norestore",
                "--convert-to",
                DOC_FILTER,
                "--outdir",
                str(out_dir),
                str(source_path),
            ],
            cwd=str(work),
            env={"HOME": str(profile), "PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8"},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout,
            check=True,
        )
        produced = out_dir / "source.doc"
        data = produced.read_bytes()
        assert data.startswith(b"\xd0\xcf\x11\xe0"), "fixture is not OLE2"
        return data
    finally:
        shutil.rmtree(work, ignore_errors=True)
