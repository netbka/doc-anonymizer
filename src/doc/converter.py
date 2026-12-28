"""Legacy ``.doc`` -> ``.docx`` conversion through headless LibreOffice.

Why a subprocess at all, in an otherwise fully in-memory service: there is no
reliable in-place editor for the binary Word format, and no Python library that
converts it faithfully. LibreOffice does, but its CLI has no stdin/stdout
streaming mode - it needs real paths. This is the single filesystem-touching
path in the codebase, and it is fenced in accordingly:

* everything (input, output *and* LibreOffice's own profile) lives under one
  ``$TMP_ROOT/doc-<uuid>/`` directory, which is tmpfs in the container;
* that directory is removed in a ``finally`` block on every exit path -
  success, conversion failure, timeout, or an unexpected exception;
* each invocation gets its own ``-env:UserInstallation`` profile, so two
  concurrent jobs (MAX_CONCURRENT_JOBS > 1) can never share or corrupt
  LibreOffice state;
* the child runs in its own process group with a hard timeout; on expiry the
  whole group is killed, because Debian's ``soffice`` is a shell wrapper whose
  real work happens in a grandchild that outlives a plain ``kill``;
* the environment handed to the child is rebuilt from scratch - no bot token,
  no proxy variables, nothing that could make it talk to the network.

The converted bytes then go through the *existing*, unchanged DOCX pipeline.
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import uuid
from pathlib import Path

from src.config import Settings
from src.domain.errors import DocConversionError

# LibreOffice's own name for the "Word 2007-365 (.docx)" export filter. Naming
# it explicitly avoids soffice picking a different writer filter for an input
# it misidentifies.
DOCX_FILTER = "docx:MS Word 2007 XML"

_SOFFICE_FLAGS = (
    "--headless",
    "--invisible",
    "--nologo",
    "--nolockcheck",
    "--nodefault",
    "--norestore",
    "--nofirststartwizard",
)


def _child_env(profile_home: Path) -> dict[str, str]:
    """A deliberately tiny environment for the child process."""
    env = {
        "HOME": str(profile_home),
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "LC_ALL": "C.UTF-8",
        "LANG": "C.UTF-8",
        # Purely local rendering; no OpenCL probing, no GPU, no display.
        "SAL_DISABLE_OPENCL": "1",
        "SAL_USE_VCLPLUGIN": "svp",
    }
    if os.name == "nt":  # pragma: no cover - not exercised in CI (Linux only)
        # Windows processes need these to start at all (DLL search, temp dir).
        # Still no token, proxy or other application variable is passed on.
        for key in ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT"):
            value = os.environ.get(key)
            if value:
                env[key] = value
        env["TEMP"] = env["TMP"] = str(profile_home)
        env["USERPROFILE"] = str(profile_home)
        env["APPDATA"] = str(profile_home)
    return env


def convert_doc_to_docx(source: bytes, settings: Settings) -> bytes:
    """Convert binary Word bytes to OOXML bytes, leaving nothing on disk.

    Raises :class:`DocConversionError` for every failure mode (non-zero exit,
    timeout, missing or empty output, soffice not installed). The message
    never carries document content - only a short technical tag.
    """
    job_dir = Path(settings.tmp_root) / f"doc-{uuid.uuid4().hex}"
    try:
        in_dir = job_dir / "in"
        out_dir = job_dir / "out"
        profile = job_dir / "loffice_profile"
        for path in (in_dir, out_dir, profile):
            path.mkdir(parents=True, exist_ok=True)

        source_path = in_dir / "source.doc"
        source_path.write_bytes(source)

        command = [
            settings.libreoffice_binary,
            # as_uri() builds the file:/// URL correctly on POSIX and Windows.
            f"-env:UserInstallation={profile.resolve().as_uri()}",
            *_SOFFICE_FLAGS,
            "--convert-to",
            DOCX_FILTER,
            "--outdir",
            str(out_dir),
            str(source_path),
        ]
        _run(command, cwd=job_dir, env=_child_env(profile), timeout=settings.libreoffice_timeout_seconds)

        produced = out_dir / "source.docx"
        if not produced.is_file():
            raise DocConversionError(detail="no_output")
        data = produced.read_bytes()
        if len(data) < 22 or not data.startswith(b"PK"):
            raise DocConversionError(detail="bad_output")
        return data
    except DocConversionError:
        raise
    except OSError as exc:
        # Missing binary, unwritable tmpfs, ... - never surfaced verbatim.
        raise DocConversionError(detail=type(exc).__name__) from None
    finally:
        shutil.rmtree(job_dir, ignore_errors=True)


def _run(command: list[str], cwd: Path, env: dict[str, str], timeout: int) -> None:
    try:
        process = subprocess.Popen(  # noqa: S603 - fixed argv, no shell
            command,
            cwd=str(cwd),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            # Own process group: soffice is a wrapper script and forks.
            start_new_session=True,
        )
    except FileNotFoundError:
        raise DocConversionError(detail="soffice_missing") from None
    except OSError as exc:
        raise DocConversionError(detail=type(exc).__name__) from None

    try:
        process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_group(process)
        try:
            process.communicate(timeout=5)
        except subprocess.TimeoutExpired:  # pragma: no cover - already killed
            pass
        raise DocConversionError(detail="timeout") from None
    finally:
        # stdout/stderr may quote document text; they are never read or logged.
        for stream in (process.stdout, process.stderr):
            if stream is not None and not stream.closed:
                stream.close()

    if process.returncode != 0:
        raise DocConversionError(detail="exit_status")


def _kill_group(process: subprocess.Popen) -> None:
    try:
        os.killpg(os.getpgid(process.pid), signal.SIGKILL)
    except (ProcessLookupError, PermissionError, AttributeError, OSError):
        # No process groups (Windows dev machines) or already gone.
        try:
            process.kill()
        except OSError:  # pragma: no cover
            pass
