"""Pytest configuration for Twiggy Genie backend tests.

Requires a running PostgreSQL 16 instance with the test database created
(default: ``twiggy_genie_test`` on ``localhost:5432`` for the current OS user,
or override via ``TEST_DATABASE_URL``).
"""

import getpass
import os

from sqlalchemy.engine import make_url

ALLOWED_TEST_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
REQUIRED_TEST_DATABASE = "twiggy_genie_test"


def _configure_test_environment() -> None:
    """Force an isolated local test database before any app modules are imported."""
    default_test_db = (
        f"postgresql+psycopg://{getpass.getuser()}@localhost:5432/{REQUIRED_TEST_DATABASE}"
    )
    target_url = os.environ.get("TEST_DATABASE_URL") or default_test_db
    parsed = make_url(target_url)

    if parsed.host not in ALLOWED_TEST_HOSTS:
        raise RuntimeError(
            f"Refusing to run tests against non-local host: {parsed.host!r}"
        )
    if parsed.database != REQUIRED_TEST_DATABASE:
        raise RuntimeError(
            f"Refusing to run tests against database {parsed.database!r}; "
            f"expected {REQUIRED_TEST_DATABASE!r}"
        )

    os.environ["DATABASE_URL"] = target_url
    os.environ["ENVIRONMENT"] = "test"


_configure_test_environment()

from app.config import get_settings  # noqa: E402

get_settings.cache_clear()
