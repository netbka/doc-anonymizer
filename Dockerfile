# syntax=docker/dockerfile:1

# ---------------------------------------------------------------------------
# Build stage: the ONLY stage that needs network access. Every dependency,
# including the natasha/navec/slovnet model archives (they ship inside the
# wheels), is baked into the image here.
# ---------------------------------------------------------------------------
FROM python:3.12-slim-bookworm AS builder

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /build
COPY pyproject.toml README.md LICENSE ./
COPY src ./src

# The [pdf] extra pulls in PyMuPDF (AGPL-3.0): the image keeps PDF support.
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --upgrade pip \
    && /opt/venv/bin/pip install --no-cache-dir ".[pdf]" \
    && /opt/venv/bin/python - <<'PY'
# Fail the build if the offline NER models are not present in the wheels.
import os, natasha
root = os.path.join(os.path.dirname(natasha.__file__), "data")
required = [
    "emb/navec_news_v1_1B_250K_300d_100q.tar",
    "model/slovnet_ner_news_v1.tar",
    "model/slovnet_morph_news_v1.tar",
]
for name in required:
    path = os.path.join(root, name)
    assert os.path.isfile(path), f"missing bundled model: {name}"
print("natasha models baked in:", len(required))
PY

# ---------------------------------------------------------------------------
# Runtime stage: no compilers, no network needed at run time.
#
# apt runs here, not only in the builder, because LibreOffice is needed *per
# job* (legacy .doc is converted to .docx at job time, there is no build-time
# equivalent). Only libreoffice-writer is installed, with
# --no-install-recommends: Calc/Impress/Draw, the Java stack and the fonts
# metapackages are all avoided. This is still by far the biggest single
# contributor to image size and to cold-start time - an accepted tradeoff.
# ---------------------------------------------------------------------------
FROM python:3.12-slim-bookworm AS runtime

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/app \
    PATH="/opt/venv/bin:$PATH" \
    HOME=/tmp \
    HEARTBEAT_PATH=/tmp/anonymizer.heartbeat \
    HEARTBEAT_MAX_AGE_SECONDS=180 \
    SAL_DISABLE_OPENCL=1 \
    SAL_USE_VCLPLUGIN=svp

RUN groupadd --system --gid 10001 anonymizer \
    && useradd --system --uid 10001 --gid 10001 --no-create-home anonymizer

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        libreoffice-writer \
        libreoffice-core \
        fonts-dejavu-core \
    && apt-get purge -y --auto-remove \
    && rm -rf /var/lib/apt/lists/* /var/cache/apt/archives/* \
    # Nothing in the LibreOffice bundle may reach the network at run time.
    # Headless conversion never performs an update check, but the setting is
    # pinned off in the shipped registry so it cannot be enabled by a stray
    # profile either, and the deployment runs with --network none regardless.
    && python - <<'PY'
import glob, re
for path in glob.glob("/usr/lib/libreoffice/share/registry/main.xcd"):
    with open(path, "r", encoding="utf-8") as handle:
        data = handle.read()
    patched = re.sub(
        r'(<prop oor:name="AutoCheckEnabled"[^>]*>\s*<value>)true(</value>)',
        r"\1false\2",
        data,
    )
    if patched != data:
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(patched)
        print("update check disabled in", path)
PY

COPY --from=builder /opt/venv /opt/venv

WORKDIR /app
COPY --chown=10001:10001 src ./src
COPY --chown=10001:10001 models ./models

USER 10001:10001

# Fail the build if either new runtime dependency is not actually usable as the
# non-root user - same spirit as the natasha model guard in the builder stage.
RUN soffice --version \
    && python -c "import pymupdf; d=pymupdf.open(); d.new_page(); d.tobytes(garbage=4); print('pymupdf', pymupdf.version)"

# No inbound ports are exposed: the container only makes outbound calls to the
# VK Teams server. Liveness is derived from the poller's heartbeat in tmpfs.
HEALTHCHECK --interval=30s --timeout=5s --start-period=90s --retries=3 \
    CMD ["python", "-m", "src.healthcheck"]

ENTRYPOINT ["python", "-m", "src.main"]
