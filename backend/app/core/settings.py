"""Configuration comes only from the environment and is checked before the service starts."""

import re
from functools import lru_cache
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="COLOPHON_", env_file=".env", extra="ignore")

    environment: Literal["development", "test", "production"] = "development"
    database_url: SecretStr = Field(description="Connection of the app_api role. Never the owner or a superuser.")
    database_pool_size: int = Field(10, ge=1, le=100)
    database_pool_wait_seconds: float = Field(5, gt=0, le=60)
    statement_timeout_ms: int = Field(15_000, ge=100, le=300_000)
    redis_url: SecretStr = SecretStr("redis://localhost:6379/0")
    public_origins: list[str] = Field(["http://localhost:3000"], description="Addresses the web app is served from.")
    sign_up_enabled: bool = True
    session_days: int = Field(30, ge=1, le=90)
    session_idle_days: int = Field(7, ge=1, le=30)
    allowed_hosts: list[str] = ["localhost", "127.0.0.1"]
    max_body_bytes: int = Field(1_048_576, ge=1024, description="Limit for JSON requests. Uploads get their own.")
    storage_dir: Path = Path("data/files")
    max_upload_bytes: int = Field(50 * 1024 * 1024, ge=1024)
    worker_parallel: int = Field(2, ge=1, le=32)
    embedding_url: str = Field("http://localhost:8010", description="The model service")
    embedding_model: Literal["e5-small", "e5-base", "bge-m3", "arctic-l", "qwen3-0.6b"] = "bge-m3"
    llm_url: str = Field("http://localhost:8020", description="The service that writes answers (llama.cpp)")
    llm_key: SecretStr | None = None
    llm_model: Literal["qwen3.5-4b"] = "qwen3.5-4b"
    run_research: bool = Field(True, description="Whether this API process also works on research")
    secrets_key: SecretStr | None = Field(
        None,
        description="Protects secrets of other services. Without it they cannot be connected.",
    )
    google_consent_url: str = "https://accounts.google.com/o/oauth2/v2/auth"
    google_token_url: str = "https://oauth2.googleapis.com/token"  # noqa: S105 - an address
    google_revoke_url: str = "https://oauth2.googleapis.com/revoke"
    google_api_url: str = "https://www.googleapis.com/drive/v3"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    metrics_token: SecretStr | None = Field(None, description="Without it, /metrics does not exist.")

    @property
    def session_cookie(self) -> str:
        """The __Host- prefix makes browsers insist on HTTPS and on this exact host."""
        return "__Host-session" if self.environment == "production" else "session"

    @property
    def docs_enabled(self) -> bool:
        return self.environment != "production"

    @field_validator("secrets_key")
    @classmethod
    def _real_key(cls, value: SecretStr | None) -> SecretStr | None:
        if value and value.get_secret_value() and not re.fullmatch("[0-9a-fA-F]{64}", value.get_secret_value()):
            raise ValueError("COLOPHON_SECRETS_KEY must be 64 hexadecimal characters")
        return value

    @model_validator(mode="after")
    def _safe_in_production(self) -> Self:
        if self.environment != "production":
            return self
        problems = []
        if "*" in self.allowed_hosts or not set(self.allowed_hosts) - {"localhost", "127.0.0.1"}:
            problems.append("COLOPHON_ALLOWED_HOSTS must name the public host")
        if any(not o.startswith("https://") for o in self.public_origins):
            problems.append("COLOPHON_PUBLIC_ORIGINS must use https")
        if self.log_level == "DEBUG":
            problems.append("COLOPHON_LOG_LEVEL must not be DEBUG")
        if self.metrics_token and len(self.metrics_token.get_secret_value()) < 32:
            problems.append("COLOPHON_METRICS_TOKEN must have at least 32 characters")
        if problems:
            raise ValueError("; ".join(problems))
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
