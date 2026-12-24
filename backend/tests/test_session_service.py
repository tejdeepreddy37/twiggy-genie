"""Isolated PostgreSQL tests for ConversationSessionService."""

from __future__ import annotations

import uuid
from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.db.enums import DietType
from app.db.models import Base, User, UserProfile
from app.db.session import engine
from app.schemas.session import SessionRestrictionUpdate
from app.services.exceptions import ConflictError, NotFoundError, ValidationDomainError
from app.services.session_service import ConversationSessionService

ALLOWED_TEST_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
REQUIRED_TEST_DATABASE = "twiggy_genie_test"


@contextmanager
def _isolated_session_schema(
    target_engine: Engine,
) -> Generator[Session, None, None]:
    if target_engine.url.host not in ALLOWED_TEST_HOSTS:
        raise RuntimeError(f"Refusing non-local host: {target_engine.url.host!r}")
    schema_name = f"test_sess_{uuid.uuid4().hex[:12]}"
    with target_engine.connect() as conn:
        if conn.execute(text("SELECT current_database()")).scalar() != REQUIRED_TEST_DATABASE:
            raise RuntimeError("Wrong test database")
        schema_created = False
        primary_exc: BaseException | None = None
        try:
            conn.execute(text(f'CREATE SCHEMA "{schema_name}"'))
            schema_created = True
            conn.execute(text(f'SET search_path TO "{schema_name}"'))
            conn.commit()
            Base.metadata.create_all(bind=conn)
            conn.commit()
            with Session(bind=conn) as db:
                yield db
        except BaseException as exc:
            primary_exc = exc
            raise
        finally:
            try:
                conn.rollback()
                conn.execute(text("SET search_path TO public"))
                if schema_created:
                    conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
                conn.commit()
            except Exception:
                if primary_exc is None:
                    raise


def test_session_create_tighten_only_expiry_and_isolation() -> None:
    svc = ConversationSessionService()
    t0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)

    with _isolated_session_schema(engine) as db:
        u1 = User(email="s1@example.com", password_hash="h1")
        u2 = User(email="s2@example.com", password_hash="h2")
        db.add_all([u1, u2])
        db.flush()
        db.add_all([UserProfile(user_id=u1.id, diet="veg"), UserProfile(user_id=u2.id, diet="veg")])
        db.commit()

        # Unknown user rejected
        with pytest.raises(NotFoundError):
            svc.create_session(db, uuid.uuid4(), now=t0)

        # Unknown allergen rejected
        with pytest.raises(ValidationDomainError) as alg_exc:
            svc.create_session(
                db,
                u1.id,
                initial_restrictions=SessionRestrictionUpdate(extra_allergens=["sesame"]),
                now=t0,
            )
        assert alg_exc.value.code == "UNKNOWN_ALLERGEN"

        # Create session
        s1 = svc.create_session(
            db,
            u1.id,
            initial_restrictions=SessionRestrictionUpdate(
                effective_diet=DietType.VEG,
                extra_allergens=["peanut"],
                max_budget_paise=40000,
            ),
            ttl=timedelta(minutes=30),
            now=t0,
        )
        db.commit()
        assert s1.version == 1
        assert s1.effective_diet == DietType.VEG
        assert s1.extra_allergens == ["peanut"]
        assert s1.max_budget_paise == 40000

        # Loosening attempt is a no-op (version stays 1)
        loosened = svc.tighten_session(
            db,
            u1.id,
            s1.id,
            SessionRestrictionUpdate(
                effective_diet=DietType.NONVEG,
                max_budget_paise=90000,
            ),
            now=t0 + timedelta(minutes=5),
        )
        assert loosened.version == 1
        assert loosened.effective_diet == DietType.VEG
        assert loosened.max_budget_paise == 40000

        # Tightening bumps version and merges allergens
        tightened = svc.tighten_session(
            db,
            u1.id,
            s1.id,
            SessionRestrictionUpdate(
                effective_diet=DietType.JAIN,
                extra_allergens=["dairy"],
                max_budget_paise=25000,
            ),
            now=t0 + timedelta(minutes=6),
        )
        db.commit()
        assert tightened.version == 2
        assert tightened.effective_diet == DietType.JAIN
        assert tightened.extra_allergens == ["dairy", "peanut"]
        assert tightened.max_budget_paise == 25000

        # Cross-user isolation
        with pytest.raises(NotFoundError):
            svc.get_session(db, u2.id, s1.id, now=t0 + timedelta(minutes=10))
        with pytest.raises(NotFoundError):
            svc.tighten_session(
                db, u2.id, s1.id, SessionRestrictionUpdate(effective_diet=DietType.JAIN), now=t0
            )

        # Expiry
        with pytest.raises(ConflictError) as exp_exc:
            svc.get_session(db, u1.id, s1.id, now=t0 + timedelta(minutes=31))
        assert exp_exc.value.code == "SESSION_EXPIRED"
