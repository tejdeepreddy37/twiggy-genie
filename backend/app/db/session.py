"""Synchronous SQLAlchemy 2 engine and session management."""

from collections.abc import Generator
from urllib.parse import urlparse

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings


def normalize_postgresql_url(url: str) -> str:
    """Ensure Neon/Render postgres:// or postgresql:// URLs use the psycopg 3 driver."""
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://") :]
    return url


def _uses_connection_pooler(url: str) -> bool:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    query = (parsed.query or "").lower()
    return "-pooler." in host or "pgbouncer=true" in query


def create_db_engine() -> Engine:
    """Create the SQLAlchemy 2 engine from configured DATABASE_URL."""
    settings = get_settings()
    db_url = normalize_postgresql_url(settings.database_url)
    pg_options = (
        f"-c lock_timeout={settings.db_lock_timeout_ms} "
        f"-c statement_timeout={settings.db_statement_timeout_ms}"
    )

    if _uses_connection_pooler(db_url):
        eng = create_engine(
            db_url,
            pool_pre_ping=True,
            pool_size=settings.db_pool_size,
            max_overflow=settings.db_max_overflow,
            echo=settings.db_echo,
        )

        @event.listens_for(eng, "connect")
        def _apply_session_timeouts(dbapi_conn, _connection_record) -> None:
            with dbapi_conn.cursor() as cur:
                cur.execute(f"SET lock_timeout = {int(settings.db_lock_timeout_ms)}")
                cur.execute(f"SET statement_timeout = {int(settings.db_statement_timeout_ms)}")

        return eng

    return create_engine(
        db_url,
        pool_pre_ping=True,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        echo=settings.db_echo,
        connect_args={"options": pg_options},
    )


engine: Engine = create_db_engine()
SessionLocal = sessionmaker(
    bind=engine,
    autocommit=False,
    autoflush=False,
    expire_on_commit=False,
)


def get_db() -> Generator[Session, None, None]:
    """Yield a database session and ensure it closes cleanly."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def check_db_connection() -> tuple[bool, str | None]:
    """Execute a lightweight SELECT 1 query to verify PostgreSQL readiness."""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True, None
    except SQLAlchemyError as exc:
        return False, exc.__class__.__name__
