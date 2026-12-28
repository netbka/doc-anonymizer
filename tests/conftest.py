from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
FIXTURES = ROOT / "tests" / "fixtures"
if str(FIXTURES) not in sys.path:
    sys.path.insert(0, str(FIXTURES))

# Tests must never pick up a developer .env.
for _key in list(os.environ):
    if _key.startswith(("VK_TEAMS_", "NER_", "STRICT_", "MAX_", "PII_", "SSL_")):
        os.environ.pop(_key)

from fake_ner import FakeNerProvider  # noqa: E402
from src.anonymization.presidio_engine import DetectionEngine  # noqa: E402
from src.anonymization.service import AnonymizationService  # noqa: E402
from src.config import Settings  # noqa: E402

__all__ = ["FakeNerProvider"]


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        vk_teams_base_url="https://teams.test.local/bot/v1",
        vk_teams_bot_token="test-token-value",
        tmp_root=str(tmp_path),
        heartbeat_path=str(tmp_path / "hb"),
        ner_model_path="",
    )


@pytest.fixture
def fake_ner() -> FakeNerProvider:
    return FakeNerProvider()


@pytest.fixture
def engine() -> DetectionEngine:
    return DetectionEngine(ner_provider=None)


@pytest.fixture
def service_factory(settings: Settings):
    def factory(ner=None, **overrides) -> AnonymizationService:
        local = settings.model_copy(update=overrides)
        return AnonymizationService(local, ner_provider=ner or FakeNerProvider())

    return factory


@pytest.fixture
def no_pymupdf(monkeypatch):
    """Simulate a machine without the optional ``pdf`` extra (PyMuPDF absent)."""
    saved = {name: mod for name, mod in sys.modules.items() if name.split(".")[:2] == ["src", "pdf"]}
    for name in saved:
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.setitem(sys.modules, "pymupdf", None)
    monkeypatch.setitem(sys.modules, "fitz", None)
    yield
    for name in [n for n in sys.modules if n.split(".")[:2] == ["src", "pdf"]]:
        del sys.modules[name]
    sys.modules.update(saved)
    if "src.pdf" in saved:
        import src

        src.pdf = saved["src.pdf"]
