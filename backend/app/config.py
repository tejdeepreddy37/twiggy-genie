"""Application configuration loaded strictly from environment variables."""

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Pydantic settings for Twiggy Genie backend."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    environment: Literal["development", "test", "production"] = "development"
    app_name: str = "Twiggy Genie API"
    app_version: str = "0.1.0"
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:4200"])

    # Database (required from environment; no hardcoded credentials)
    database_url: str = Field(
        ...,
        description="SQLAlchemy PostgreSQL connection URL, e.g. postgresql+psycopg://...",
    )
    db_pool_size: int = 5
    db_max_overflow: int = 10
    db_echo: bool = False

    # Stateless JWT authentication
    jwt_secret_key: str | None = Field(
        default=None,
        description="Signing secret for stateless JWT access tokens (min 32 characters).",
    )
    jwt_algorithm: Literal["HS256"] = "HS256"
    access_token_expire_minutes: int = Field(default=60, ge=1, le=1440)
    eval_token_expire_minutes: int = Field(default=30, ge=1, le=1440)
    enable_eval_endpoints: bool = Field(
        default=False,
        description="Enable POST /api/eval/token (must be False in non-eval production).",
    )
    eval_rate_limit_per_minute: int = Field(
        default=60,
        ge=1,
        le=10000,
        description="Per-process rate limit for POST /api/eval/token requests per client IP.",
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()  # type: ignore[call-arg]
