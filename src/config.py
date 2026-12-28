"""Application configuration. Everything comes from environment variables."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- VK Teams transport -------------------------------------------------
    vk_teams_base_url: str = "https://myteam.mail.ru/bot/v1"
    vk_teams_bot_token: SecretStr = SecretStr("")
    vk_teams_poll_timeout: int = 30
    vk_request_timeout_seconds: int = 30
    vk_max_retries: int = 3
    vk_retry_base_seconds: float = 1.0

    # --- Limits -------------------------------------------------------------
    max_file_size_mb: int = 20
    max_concurrent_jobs: int = 4
    job_timeout_seconds: int = 120

    # --- Detection ----------------------------------------------------------
    pii_score_threshold: float = 0.65
    ner_score_threshold: float = 0.70
    anonymize_dates: bool = True

    ner_provider: Literal["local", "local_multilingual"] = "local_multilingual"
    ner_model_path: str = "/app/models/ru-ner"

    # --- Document policy ----------------------------------------------------
    sanitize_metadata: bool = True
    sanitize_metadata_titles: bool = True
    strict_mode: bool = True
    track_changes_policy: Literal["reject"] = "reject"
    comments_policy: Literal["redact", "reject"] = "redact"
    preserve_filename: bool = False
    # When the fail-closed verification pass fails, send the result anyway
    # with a clear warning caption rather than rejecting the document
    # outright (see UNVERIFIED_CAPTION in jobs/processor.py). This is a
    # deliberate risk trade-off: verification can fail on ordinary content it
    # was never actually unsafe to send (see README "Known limitations" -
    # generic contract-role nouns, a name NER never found anywhere in the
    # document, ...), and rejecting those outright made the service unusable
    # for some real documents. Set to false to restore strict fail-closed
    # behaviour (never send an unverified result).
    send_unverified_with_warning: bool = True

    # --- DOCX/zip safety ----------------------------------------------------
    max_docx_uncompressed_mb: int = 100
    max_docx_entries: int = 5000
    max_compression_ratio: int = 100

    # --- Legacy .doc conversion (headless LibreOffice) ----------------------
    # soffice has no stdin/stdout streaming mode, so this is the one path that
    # touches the filesystem; it works exclusively under TMP_ROOT (tmpfs) and
    # cleans up in a finally block. A hard timeout keeps a wedged soffice from
    # eating the per-job budget.
    libreoffice_binary: str = "soffice"
    libreoffice_timeout_seconds: int = 60

    # --- PDF safety ---------------------------------------------------------
    max_pdf_pages: int = 500
    # A page with fewer extractable characters than this that also carries an
    # image is treated as a scan. OCR is out of scope, so under STRICT_MODE the
    # whole document is rejected rather than passed through unredacted.
    pdf_min_chars_per_page: int = 16

    # --- TLS ----------------------------------------------------------------
    ssl_verify: bool = True
    ssl_ca_bundle: str = ""

    # --- Runtime ------------------------------------------------------------
    log_level: str = "INFO"
    tmp_root: str = "/tmp"
    heartbeat_path: str = "/tmp/anonymizer.heartbeat"
    heartbeat_max_age_seconds: int = Field(default=180)

    @property
    def max_file_size_bytes(self) -> int:
        return self.max_file_size_mb * 1024 * 1024

    @property
    def max_uncompressed_bytes(self) -> int:
        return self.max_docx_uncompressed_mb * 1024 * 1024

    @property
    def api_base(self) -> str:
        return self.vk_teams_base_url.rstrip("/")

    def httpx_verify(self) -> bool | str:
        """Never defaults to disabling verification."""
        if not self.ssl_verify:
            return False
        if self.ssl_ca_bundle:
            return self.ssl_ca_bundle
        return True


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings


def reset_settings_cache() -> None:
    """Used by tests only."""
    global _settings
    _settings = None
