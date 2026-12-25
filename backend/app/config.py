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
    db_lock_timeout_ms: int = Field(
        default=5000,
        ge=100,
        le=60000,
        description="PostgreSQL lock_timeout in milliseconds.",
    )
    db_statement_timeout_ms: int = Field(
        default=15000,
        ge=500,
        le=120000,
        description="PostgreSQL statement_timeout in milliseconds.",
    )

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
    login_rate_limit_per_minute: int = Field(
        default=20,
        ge=1,
        le=10000,
        description="Per-process rate limit for POST /auth/login requests per client IP.",
    )
    chat_rate_limit_per_minute: int = Field(
        default=30,
        ge=1,
        le=10000,
        description="Per-process rate limit for /api/v1/chat requests per authenticated user.",
    )

    # AI / LLM provider foundation (model ID kept configurable pending M4.3)
    ai_provider: Literal["mock", "gemini"] = "mock"
    gemini_api_key: str | None = Field(
        default=None,
        description="Gemini API key loaded strictly from environment.",
    )
    gemini_model: str | None = Field(
        default=None,
        description="Configurable Gemini model ID.",
    )
    ai_request_timeout_seconds: float = Field(default=30.0, gt=0.0, le=120.0)
    ai_max_input_tokens: int = Field(default=8192, ge=256, le=1048576)
    ai_max_output_tokens: int = Field(default=2048, ge=64, le=65536)
    ai_fallback_to_mock: bool = Field(
        default=False,
        description="Explicit opt-in only: allow fallback to MockLLMProvider when Gemini fails.",
    )


_PLACEHOLDER_JWT = "replace_with_random_32_byte_hex_secret"
_PLACEHOLDER_GEMINI = "replace_with_your_gemini_api_key"


def validate_startup_settings(settings: Settings) -> None:
    """Validate mandatory Gemini and production security settings without breaking dev mock runs."""
    if settings.ai_provider == "gemini":
        api_key = (settings.gemini_api_key or "").strip()
        model_id = (settings.gemini_model or "").strip()
        if not api_key or api_key == _PLACEHOLDER_GEMINI:
            raise RuntimeError(
                "Gemini startup requires a valid GEMINI_API_KEY"
            )
        if not model_id:
            raise RuntimeError(
                "Gemini startup requires GEMINI_MODEL to be configured"
            )

    if settings.environment != "production":
        return

    jwt_secret = settings.jwt_secret_key or ""
    if len(jwt_secret) < 32 or jwt_secret == _PLACEHOLDER_JWT:
        raise RuntimeError(
            "Production startup requires a non-placeholder JWT_SECRET_KEY (>= 32 chars)"
        )

    if not settings.cors_origins or any(origin.strip() == "*" for origin in settings.cors_origins):
        raise RuntimeError(
            "Production startup requires explicit non-wildcard CORS_ORIGINS"
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()  # type: ignore[call-arg]
