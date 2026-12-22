"""Regression tests for test database URL isolation and credential-safe errors."""

import re
from pathlib import Path

import pytest

from tests.conftest import (
    FORBIDDEN_PG_ENV_VARS,
    default_local_test_database_url,
    resolve_test_database_url,
    validate_clean_pg_environment,
    validate_test_database_url,
)


def test_valid_local_test_database_url_accepted() -> None:
    """Approved local PostgreSQL test URL passes validation."""
    url = default_local_test_database_url()
    assert validate_test_database_url(url) == url
    assert (
        resolve_test_database_url(
            "postgresql+psycopg://twiggy@127.0.0.1:5432/twiggy_genie_test",
            fallback_url=None,
        )
        == "postgresql+psycopg://twiggy@127.0.0.1:5432/twiggy_genie_test"
    )


def test_development_and_wrong_database_names_rejected() -> None:
    """Development database twiggy_genie and other database names are rejected."""
    with pytest.raises(RuntimeError, match="expected 'twiggy_genie_test'"):
        validate_test_database_url(
            "postgresql+psycopg://user@localhost:5432/twiggy_genie"
        )
    with pytest.raises(RuntimeError, match="expected 'twiggy_genie_test'"):
        validate_test_database_url(
            "postgresql+psycopg://user@localhost:5432/other_db"
        )


def test_remote_host_and_unexpected_port_rejected() -> None:
    """Non-local hosts and non-5432 ports are rejected."""
    with pytest.raises(RuntimeError, match="non-local host"):
        validate_test_database_url(
            "postgresql+psycopg://user@db.example.com:5432/twiggy_genie_test"
        )
    with pytest.raises(RuntimeError, match="unexpected port"):
        validate_test_database_url(
            "postgresql+psycopg://user@localhost:5433/twiggy_genie_test"
        )


def test_url_query_parameters_rejected_by_default() -> None:
    """Any URL query parameters (routing, options, sslmode, etc.) are rejected."""
    for bad_url in (
        "postgresql+psycopg://user@localhost:5432/twiggy_genie_test?host=evil.example",
        "postgresql+psycopg://user@localhost:5432/twiggy_genie_test?options=-csearch_path=public",
        "postgresql+psycopg://user@localhost:5432/twiggy_genie_test?sslmode=disable",
    ):
        with pytest.raises(RuntimeError, match="query parameters"):
            validate_test_database_url(bad_url)


def test_missing_test_database_url_without_fallback_rejected() -> None:
    """Missing TEST_DATABASE_URL with no approved fallback raises RuntimeError."""
    with pytest.raises(RuntimeError, match="TEST_DATABASE_URL is required"):
        resolve_test_database_url(None, fallback_url=None)
    with pytest.raises(RuntimeError, match="TEST_DATABASE_URL is required"):
        resolve_test_database_url("   ", fallback_url=None)


def test_credentials_never_exposed_in_error_messages() -> None:
    """Passwords in rejected URLs never appear in exception messages."""
    secret_pw = "s3cr3t_p4ss_never_leak"
    for bad_url in (
        f"postgresql+psycopg://admin:{secret_pw}@db.example.com:5432/twiggy_genie_test",
        f"postgresql+psycopg://admin:{secret_pw}@localhost:5433/twiggy_genie_test",
        f"postgresql+psycopg://admin:{secret_pw}@localhost:5432/twiggy_genie",
        f"postgresql+psycopg://admin:{secret_pw}@localhost:5432/twiggy_genie_test?options=x",
        f"sqlite+pysqlite:///:memory:",
        f"not_a_valid_url://{secret_pw}@broken",
    ):
        with pytest.raises(RuntimeError) as exc_info:
            validate_test_database_url(bad_url)
        assert secret_pw not in str(exc_info.value)


def test_unsupported_dialects_and_drivers_rejected() -> None:
    """Only explicit postgresql+psycopg driver is accepted."""
    for bad_url in (
        "sqlite:///test.db",
        "postgresql://user@localhost:5432/twiggy_genie_test",
        "postgresql+psycopg2://user@localhost:5432/twiggy_genie_test",
        "postgresql+asyncpg://user@localhost:5432/twiggy_genie_test",
        "mysql+pymysql://user@localhost:5432/twiggy_genie_test",
    ):
        with pytest.raises(RuntimeError, match="unsupported test driver"):
            validate_test_database_url(bad_url)


@pytest.mark.parametrize("env_var", sorted(FORBIDDEN_PG_ENV_VARS))
def test_pg_environment_overrides_rejected_without_leaking_values(env_var: str) -> None:
    """libpq routing/session env overrides are rejected without exposing values."""
    secret_val = "sensitive_override_value_123"
    with pytest.raises(RuntimeError, match=env_var) as exc_info:
        validate_clean_pg_environment({env_var: secret_val})
    assert secret_val not in str(exc_info.value)


def test_clean_pg_environment_accepted() -> None:
    """Clean environment without libpq overrides passes."""
    validate_clean_pg_environment({})
    validate_clean_pg_environment({"ENVIRONMENT": "test", "PATH": "/usr/bin"})


def test_all_test_sessions_use_context_managers() -> None:
    """Every Session(...) instantiation in backend/tests/ is context-managed."""
    tests_dir = Path(__file__).resolve().parent
    bare_sessions: list[str] = []
    for py_file in sorted(tests_dir.glob("test_*.py")):
        for lineno, line in enumerate(py_file.read_text(encoding="utf-8").splitlines(), 1):
            stripped = line.lstrip()
            if re.search(r"=\s*Session\(", stripped):
                bare_sessions.append(f"{py_file.name}:{lineno}")
    assert bare_sessions == []
