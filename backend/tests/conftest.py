"""Pytest configuration for Twiggy Genie backend tests.

Requires a running PostgreSQL 16 instance with the test database created
(default: ``twiggy_genie_test`` on ``localhost:5432`` for the current OS user,
or override via ``TEST_DATABASE_URL``).
"""

import getpass
import os
from collections.abc import Mapping

from sqlalchemy.engine import make_url

ALLOWED_TEST_DRIVERS = frozenset({"postgresql+psycopg"})
ALLOWED_TEST_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
ALLOWED_TEST_PORTS = frozenset({None, 5432})
REQUIRED_TEST_DATABASE = "twiggy_genie_test"
FORBIDDEN_PG_ENV_VARS = frozenset(
    {
        "PGHOST",
        "PGHOSTADDR",
        "PGPORT",
        "PGDATABASE",
        "PGSERVICE",
        "PGSERVICEFILE",
        "PGOPTIONS",
        "PGPASSFILE",
    }
)


def default_local_test_database_url() -> str:
    """Return the approved local PostgreSQL test database URL."""
    return (
        f"postgresql+psycopg://{getpass.getuser()}@localhost:5432/{REQUIRED_TEST_DATABASE}"
    )


def validate_clean_pg_environment(env: Mapping[str, str]) -> None:
    """Reject libpq environment overrides that could alter connection routing or session state."""
    present = sorted(var for var in FORBIDDEN_PG_ENV_VARS if env.get(var))
    if present:
        raise RuntimeError(
            "Refusing unsafe PostgreSQL environment override(s): "
            f"{', '.join(present)}"
        )


def validate_test_database_url(url: str) -> str:
    """Validate that a test database URL targets only the approved local test DB."""
    try:
        parsed = make_url(url)
    except Exception as exc:
        raise RuntimeError("Invalid TEST_DATABASE_URL format") from exc

    if parsed.drivername not in ALLOWED_TEST_DRIVERS:
        raise RuntimeError(
            f"Refusing unsupported test driver: {parsed.drivername!r}"
        )
    if parsed.host not in ALLOWED_TEST_HOSTS:
        raise RuntimeError(
            f"Refusing to run tests against non-local host: {parsed.host!r}"
        )
    if parsed.port not in ALLOWED_TEST_PORTS:
        raise RuntimeError(
            f"Refusing to run tests against unexpected port: {parsed.port!r}"
        )
    if parsed.database != REQUIRED_TEST_DATABASE:
        raise RuntimeError(
            f"Refusing to run tests against database {parsed.database!r}; "
            f"expected {REQUIRED_TEST_DATABASE!r}"
        )
    if parsed.query:
        raise RuntimeError(
            "Refusing test database URL with query parameters: "
            f"{sorted(parsed.query.keys())}"
        )
    return url


def resolve_test_database_url(
    test_database_url: str | None,
    *,
    fallback_url: str | None,
) -> str:
    """Select TEST_DATABASE_URL or explicit fallback (never DATABASE_URL) and validate."""
    target_url = test_database_url.strip() if test_database_url else ""
    if not target_url:
        if not fallback_url:
            raise RuntimeError(
                "TEST_DATABASE_URL is required when no local fallback is available"
            )
        target_url = fallback_url
    return validate_test_database_url(target_url)


def _configure_test_environment() -> None:
    """Force an isolated local test database before any app modules are imported."""
    validate_clean_pg_environment(os.environ)
    target_url = resolve_test_database_url(
        os.environ.get("TEST_DATABASE_URL"),
        fallback_url=default_local_test_database_url(),
    )
    os.environ["DATABASE_URL"] = target_url
    os.environ["ENVIRONMENT"] = "test"
    os.environ["JWT_SECRET_KEY"] = "test-only-jwt-secret-key-32-bytes-minimum-len"
    os.environ["ENABLE_EVAL_ENDPOINTS"] = "false"
    os.environ["AI_PROVIDER"] = "mock"


_configure_test_environment()

from app.config import get_settings  # noqa: E402

get_settings.cache_clear()
