"""Isolated PostgreSQL and FastAPI tests for POST /api/eval/token."""

from __future__ import annotations

import uuid
from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.api.deps import get_db_tx
from app.api.routers.eval import _eval_rate_limiter
from app.config import get_settings
from app.db.models import Base, User, UserProfile
from app.db.session import engine
from app.main import app
from app.schemas.eval import EvalTokenRequest
from app.services.auth_service import AuthService
from app.services.exceptions import AuthenticationError, ValidationDomainError

ALLOWED_TEST_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
REQUIRED_TEST_DATABASE = "twiggy_genie_test"


@contextmanager
def _isolated_eval_schema(
    target_engine: Engine,
) -> Generator[Session, None, None]:
    if target_engine.url.host not in ALLOWED_TEST_HOSTS:
        raise RuntimeError(f"Refusing non-local host: {target_engine.url.host!r}")
    schema_name = f"test_eval_{uuid.uuid4().hex[:12]}"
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


@contextmanager
def _client_with_isolated_db(db: Session) -> Generator[TestClient, None, None]:
    def _override_db_tx() -> Generator[Session, None, None]:
        yield db

    app.dependency_overrides[get_db_tx] = _override_db_tx
    try:
        with TestClient(app) as client:
            yield client
    finally:
        app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def _reset_settings_and_limiter() -> Generator[None, None, None]:
    _eval_rate_limiter.reset()
    get_settings.cache_clear()
    yield
    _eval_rate_limiter.reset()
    get_settings.cache_clear()


def test_eval_token_disabled_by_default_returns_404_and_creates_no_rows() -> None:
    with _isolated_eval_schema(engine) as db:
        with _client_with_isolated_db(db) as client:
            resp = client.post(
                "/api/eval/token",
                json={
                    "diet": "veg",
                    "allergens": ["peanut"],
                    "city": "Bengaluru",
                    "budget": 500,
                },
            )
            assert resp.status_code == 404
            assert db.scalar(select(func.count()).select_from(User)) == 0
            assert db.scalar(select(func.count()).select_from(UserProfile)) == 0


def test_eval_token_issuance_persistence_budget_and_fresh_identities(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ENABLE_EVAL_ENDPOINTS", "true")
    monkeypatch.setenv("EVAL_TOKEN_EXPIRE_MINUTES", "25")
    get_settings.cache_clear()

    svc = AuthService()
    with _isolated_eval_schema(engine) as db:
        with _client_with_isolated_db(db) as client:
            # Also register a normal user to verify eval never reuses normal users
            normal_reg = client.post(
                "/auth/register",
                json={"email": "normal@example.com", "password": "StrongPassword123!"},
            )
            assert normal_reg.status_code == 201
            normal_uid = uuid.UUID(normal_reg.json()["user"]["id"])
            normal_token = normal_reg.json()["access_token"]

            before_call = datetime.now(timezone.utc)
            r1 = client.post(
                "/api/eval/token",
                json={
                    "diet": "veg",
                    "allergens": ["Peanut", "dairy"],
                    "city": "Bengaluru",
                    "budget": 500,
                },
            )
            assert r1.status_code == 200
            body1 = r1.json()
            assert list(body1.keys()) == ["token"]
            tok1 = body1["token"]

            # Verify JWT signature, sub, scope="eval", and expiry
            with pytest.raises(AuthenticationError) as default_exc:
                svc.verify_access_token(tok1)
            assert default_exc.value.code == "UNSUPPORTED_SCOPE"

            claims1 = svc.verify_access_token(
                tok1, allowed_scopes=frozenset({"user", "eval"})
            )
            assert claims1.scope == "eval"
            assert claims1.user_id != normal_uid
            assert before_call + timedelta(minutes=24) <= claims1.expires_at <= before_call + timedelta(minutes=26)

            # Verify persisted User & UserProfile with rupees -> paise conversion
            p1 = db.scalar(select(UserProfile).where(UserProfile.user_id == claims1.user_id))
            assert p1 is not None
            assert p1.diet == "veg"
            assert p1.allergens == ["dairy", "peanut"]
            assert p1.default_city == "Bengaluru"
            assert p1.default_budget_paise == 50000

            # Second request with omitted budget -> fresh identity & default_budget_paise=None
            r2 = client.post(
                "/api/eval/token",
                json={"diet": "jain", "city": "mumbai"},
            )
            assert r2.status_code == 200
            tok2 = r2.json()["token"]
            claims2 = svc.verify_access_token(
                tok2, allowed_scopes=frozenset({"user", "eval"})
            )
            assert claims2.user_id != claims1.user_id
            assert claims2.user_id != normal_uid
            p2 = db.scalar(select(UserProfile).where(UserProfile.user_id == claims2.user_id))
            assert p2 is not None
            assert p2.diet == "jain"
            assert p2.allergens == []
            assert p2.default_city == "Mumbai"
            assert p2.default_budget_paise is None

            # Eval token rejected by user-only REST endpoints; normal user token still works
            assert client.get("/profile", headers={"Authorization": f"Bearer {tok1}"}).status_code == 401
            assert client.get("/profile", headers={"Authorization": f"Bearer {normal_token}"}).status_code == 200
            assert svc.verify_access_token(normal_token).scope == "user"


def test_eval_token_validation_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENABLE_EVAL_ENDPOINTS", "true")
    get_settings.cache_clear()

    with _isolated_eval_schema(engine) as db:
        with _client_with_isolated_db(db) as client:
            # Invalid diet
            r_diet = client.post(
                "/api/eval/token",
                json={"diet": "keto", "city": "Bengaluru"},
            )
            assert r_diet.status_code == 422

            # Invalid allergen
            r_alg = client.post(
                "/api/eval/token",
                json={"diet": "veg", "allergens": ["sesame"], "city": "Bengaluru"},
            )
            assert r_alg.status_code == 422
            assert r_alg.json()["code"] == "UNKNOWN_ALLERGEN"

            # Invalid city (blank and unknown)
            assert client.post("/api/eval/token", json={"diet": "veg", "city": "   "}).status_code == 422
            r_city = client.post(
                "/api/eval/token",
                json={"diet": "veg", "city": "Atlantis"},
            )
            assert r_city.status_code == 422
            assert r_city.json()["code"] == "INVALID_CITY"

            # Invalid budgets (zero, negative, bool, float)
            for bad_budget in (0, -100, True, 12.5):
                r_bud = client.post(
                    "/api/eval/token",
                    json={"diet": "veg", "city": "Bengaluru", "budget": bad_budget},
                )
                assert r_bud.status_code == 422

            assert db.scalar(select(func.count()).select_from(User)) == 0


def test_eval_token_rollback_on_profile_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    svc = AuthService()
    with _isolated_eval_schema(engine) as db:
        original_flush = db.flush
        flush_calls = 0

        def fail_on_profile_flush(*args, **kwargs) -> None:
            nonlocal flush_calls
            flush_calls += 1
            if flush_calls == 2:
                raise RuntimeError("Simulated eval profile failure")
            original_flush(*args, **kwargs)

        monkeypatch.setattr(db, "flush", fail_on_profile_flush)

        with pytest.raises(RuntimeError, match="Simulated eval profile failure"):
            svc.issue_eval_token(
                db,
                EvalTokenRequest(diet="veg", allergens=[], city="Bengaluru", budget=400),  # type: ignore[arg-type]
            )
        db.rollback()

        assert db.scalar(select(func.count()).select_from(User)) == 0
        assert db.scalar(select(func.count()).select_from(UserProfile)) == 0


def test_eval_token_rate_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENABLE_EVAL_ENDPOINTS", "true")
    monkeypatch.setenv("EVAL_RATE_LIMIT_PER_MINUTE", "2")
    get_settings.cache_clear()

    with _isolated_eval_schema(engine) as db:
        with _client_with_isolated_db(db) as client:
            payload = {"diet": "eggetarian", "city": "Delhi", "budget": 300}
            assert client.post("/api/eval/token", json=payload).status_code == 200
            assert client.post("/api/eval/token", json=payload).status_code == 200

            third = client.post("/api/eval/token", json=payload)
            assert third.status_code == 429
            assert db.scalar(select(func.count()).select_from(User)) == 2


def test_eval_rate_limiter_prunes_expired_buckets_and_route_registered_once() -> None:
    _eval_rate_limiter.reset()
    assert _eval_rate_limiter.allow("10.0.0.1", limit=2, now=100.0) is True
    assert _eval_rate_limiter.allow("10.0.0.2", limit=2, now=105.0) is True
    assert "10.0.0.1" in _eval_rate_limiter._hits
    assert "10.0.0.2" in _eval_rate_limiter._hits

    # After 60s window expires, old IP buckets are pruned
    assert _eval_rate_limiter.allow("10.0.0.3", limit=2, now=170.0) is True
    assert "10.0.0.1" not in _eval_rate_limiter._hits
    assert "10.0.0.2" not in _eval_rate_limiter._hits
    assert list(_eval_rate_limiter._hits.keys()) == ["10.0.0.3"]

    openapi_paths = app.openapi()["paths"]
    assert "/api/eval/token" in openapi_paths
    assert list(openapi_paths["/api/eval/token"].keys()) == ["post"]


def test_eval_token_scope_isolation_blocks_user_rest_routes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Eval-scoped tokens are isolated from standard user-only REST routes."""
    monkeypatch.setenv("ENABLE_EVAL_ENDPOINTS", "true")
    get_settings.cache_clear()
    _eval_rate_limiter.reset()

    with _isolated_eval_schema(engine) as db:
        with _client_with_isolated_db(db) as client:
            tok_resp = client.post(
                "/api/eval/token",
                json={"diet": "veg", "city": "Bengaluru", "budget": 500},
            )
            assert tok_resp.status_code == 200
            eval_headers = {"Authorization": f"Bearer {tok_resp.json()['token']}"}
            assert client.get("/api/v1/cart", headers=eval_headers).status_code == 401
            assert client.get("/api/v1/orders", headers=eval_headers).status_code == 401
            assert client.get("/profile", headers=eval_headers).status_code == 401
