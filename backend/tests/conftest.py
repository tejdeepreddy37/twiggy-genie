"""Pytest configuration for Twiggy Genie backend tests.

Requires a running PostgreSQL 16 instance with the test database created
(default: ``twiggy_genie_test`` on ``localhost:5432`` for the current OS user,
or override via ``TEST_DATABASE_URL``).
"""

import getpass
import os


def _configure_test_environment() -> None:
    """Force an isolated test database before any application modules are imported."""
    default_test_db = (
        f"postgresql+psycopg://{getpass.getuser()}@localhost:5432/twiggy_genie_test"
    )
    os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL") or default_test_db
    os.environ["ENVIRONMENT"] = "test"


_configure_test_environment()

from app.config import get_settings  # noqa: E402

get_settings.cache_clear()
