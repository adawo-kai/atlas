"""Runtime configuration. Every value can be set with an ATLAS_* environment variable or in .env."""
from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ATLAS_", env_file=ROOT / ".env", extra="ignore")

    env: str = "development"  # development | test | production
    database_url: SecretStr = SecretStr("postgresql+psycopg://atlas@127.0.0.1:5439/atlas")
    storage_dir: Path = ROOT / "storage"
    session_days: int = 14
    cookie_secure: bool = False
    # Keys for secrets in the database, the newest first (see vault.py). They must not be kept together with a copy of the database.
    secret_keys: SecretStr = SecretStr("")
    allow_registration: bool = True
    registrations_per_hour: int = 10  # from one network address
    # Proxies whose X-Forwarded-For header is believed (the Next.js server in front of the API).
    trusted_proxies: list[str] = ["127.0.0.1", "::1"]

    max_upload_mb: int = 60
    max_unzipped_mb: int = 300
    max_features_per_import: int = 500_000
    max_vertices_per_feature: int = 200_000
    job_lease_seconds: int = 300
    worker_helper: bool = False  # a second worker process: takes jobs, leaves cleaning up and backups to the first
    analysis_timeout_seconds: int = 120

    backup_key: SecretStr = SecretStr("")  # without it no archive can be opened: keep a copy outside this computer
    backup_dir: Path = ROOT / ".local" / "backups"
    backup_copy_dir: Path | None = None  # a second place, best on another disk
    backup_hours: int = 24  # the worker makes an archive when the last good one is older; 0 turns this off
    backup_keep: int = 14  # automatic archives that are kept
    pg_bin: Path | None = None  # folder with pg_dump and pg_restore; the portable PostgreSQL or PATH when empty
    db_admin_url: SecretStr = SecretStr("")  # may create the database for the check of a restore
    db_admin_password: SecretStr = SecretStr("")

    ai_provider: str = "local"  # local | anthropic
    ai_model: str = "claude-opus-5-6"
    ai_fallback_model: str | None = None
    ai_effort: str = "medium"  # low | medium | high | xhigh | max
    ai_timeout_seconds: float = 90
    ai_max_tool_calls: int = 8
    ai_max_output_tokens: int = 16000
    anthropic_api_key: SecretStr | None = None

    @property
    def is_production(self) -> bool:
        return self.env == "production"

    @field_validator("backup_copy_dir", "pg_bin", mode="before")
    @classmethod
    def _nowhere(cls, value):
        return value or None  # an empty line would otherwise mean the current folder

    @model_validator(mode="after")
    def _production_is_strict(self):
        if self.is_production and not self.cookie_secure:
            raise ValueError("ATLAS_COOKIE_SECURE must be true in production")
        if self.is_production and not self.secret_keys.get_secret_value():
            raise ValueError("ATLAS_SECRET_KEYS is required in production")
        if self.ai_provider not in ("local", "anthropic"):
            raise ValueError("ATLAS_AI_PROVIDER must be 'local' or 'anthropic'")
        if self.ai_provider == "anthropic" and not self.anthropic_api_key:
            raise ValueError("ATLAS_ANTHROPIC_API_KEY is required when ATLAS_AI_PROVIDER=anthropic")
        return self


@lru_cache
def settings() -> Settings:
    return Settings()
