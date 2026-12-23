"""Isolated PostgreSQL and FastAPI tests for stateless JWT auth, Argon2id, and profiles."""

from __future__ import annotations

import threading
import uuid
from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.api.deps import get_db_tx
from app.config import Settings, get_settings
from app.db.enums import DietType
from app.db.models import Base, User, UserProfile
from app.db.session import engine
from app.main import app
from app.schemas.auth import (
    LoginRequest,
    ProfileCreate,
    ProfileUpdate,
    SignupRequest,
)
from app.services.auth_service import AuthService
from app.services.exceptions import AuthenticationError, ConflictError, ValidationDomainError

ALLOWED_TEST_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
REQUIRED_TEST_DATABASE = "twiggy_genie_test"


@contextmanager
def _isolated_auth_schema(
    target_engine: Engine,
) -> Generator[tuple[str, Session], None, None]:
    if target_engine.url.host not in ALLOWED_TEST_HOSTS:
        raise RuntimeError(f"Refusing non-local host: {target_engine.url.host!r}")
    schema_name = f"test_auth_{uuid.uuid4().hex[:12]}"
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
                yield schema_name, db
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


def test_argon2_password_hashing_and_verification() -> None:
    svc = AuthService()
    hashed = svc.hash_password("S3cur3P@ssword!")
    assert hashed.startswith("$argon2id$")
    assert "S3cur3P@ssword!" not in hashed
    assert svc.verify_password("S3cur3P@ssword!", hashed) is True
    assert svc.verify_password("wrong-password", hashed) is False
    assert svc.verify_password("S3cur3P@ssword!", "not-a-valid-hash") is False

    for bad_pw in ("short", "        ", "bad\x00pass123"):
        with pytest.raises(ValidationDomainError):
            svc.hash_password(bad_pw)


def test_jwt_signature_expiry_and_scope_verification() -> None:
    svc = AuthService()
    settings = get_settings()
    assert settings.jwt_secret_key is not None
    uid = uuid.uuid4()
    t0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)

    token, expires_at = svc.issue_access_token(uid, scope="user", ttl_minutes=30, now=t0)
    assert expires_at == t0 + timedelta(minutes=30)

    verified = svc.verify_access_token(token, now=t0 + timedelta(minutes=10))
    assert verified.user_id == uid
    assert verified.scope == "user"

    # Expired token
    with pytest.raises(AuthenticationError) as exp_exc:
        svc.verify_access_token(token, now=t0 + timedelta(minutes=31))
    assert exp_exc.value.code == "TOKEN_EXPIRED"

    # Tampered signature
    tampered = token[:-2] + ("aa" if token[-2:] != "aa" else "bb")
    with pytest.raises(AuthenticationError) as sig_exc:
        svc.verify_access_token(tampered, now=t0)
    assert sig_exc.value.code == "INVALID_TOKEN"

    # Unsupported scope
    bad_scope_token = jwt.encode(
        {
            "sub": str(uid),
            "scope": "admin",
            "exp": int((t0 + timedelta(minutes=30)).timestamp()),
        },
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )
    with pytest.raises(AuthenticationError) as scope_exc:
        svc.verify_access_token(bad_scope_token, now=t0)
    assert scope_exc.value.code == "UNSUPPORTED_SCOPE"


def test_signup_login_duplicate_email_and_logout_endpoints() -> None:
    with _isolated_auth_schema(engine) as (_, db):
        with _client_with_isolated_db(db) as client:
            reg_resp = client.post(
                "/auth/register",
                json={
                    "email": "GenieUser@Example.com ",
                    "password": "StrongPassword123!",
                    "profile": {
                        "diet": "veg",
                        "allergens": ["peanut"],
                        "default_budget_paise": 50000,
                        "default_city": "Bengaluru",
                        "default_lat": 12.97161234,
                        "default_lng": 77.59461234,
                        "default_address": "12 MG Road",
                    },
                },
            )
            assert reg_resp.status_code == 201
            reg_data = reg_resp.json()
            assert reg_data["token_type"] == "bearer"
            assert reg_data["access_token"]
            assert reg_data["user"]["email"] == "genieuser@example.com"
            assert "password_hash" not in reg_data["user"]
            assert reg_data["user"]["profile"]["version"] == 1
            assert reg_data["user"]["profile"]["default_lat"] == 12.971612

            # Duplicate email (case-insensitive) -> 409 Conflict
            dup_resp = client.post(
                "/auth/register",
                json={
                    "email": "genieuser@example.com",
                    "password": "StrongPassword123!",
                },
            )
            assert dup_resp.status_code == 409
            assert dup_resp.json()["code"] == "EMAIL_ALREADY_EXISTS"

            # Valid login
            login_resp = client.post(
                "/auth/login",
                json={
                    "email": "GENIEUSER@example.com",
                    "password": "StrongPassword123!",
                },
            )
            assert login_resp.status_code == 200
            token = login_resp.json()["access_token"]

            # Incorrect password -> 401
            bad_login = client.post(
                "/auth/login",
                json={
                    "email": "genieuser@example.com",
                    "password": "WrongPassword!",
                },
            )
            assert bad_login.status_code == 401
            assert bad_login.json()["code"] == "INVALID_CREDENTIALS"

            # Stateless logout
            logout_resp = client.post(
                "/auth/logout",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert logout_resp.status_code == 200
            assert logout_resp.json()["logged_out"] is True
            assert "discard" in logout_resp.json()["detail"].lower()


def test_atomic_rollback_if_profile_creation_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    svc = AuthService()
    with _isolated_auth_schema(engine) as (_, db):
        original_flush = db.flush
        flush_calls = 0

        def fail_on_profile_flush(*args, **kwargs) -> None:
            nonlocal flush_calls
            flush_calls += 1
            if flush_calls == 2:
                raise RuntimeError("Simulated profile insert failure")
            original_flush(*args, **kwargs)

        monkeypatch.setattr(db, "flush", fail_on_profile_flush)

        with pytest.raises(RuntimeError, match="Simulated profile insert failure"):
            svc.signup(
                db,
                SignupRequest(
                    email="rollback@example.com",
                    password="StrongPassword123!",
                    profile=ProfileCreate(diet=DietType.JAIN),
                ),
            )
        db.rollback()

        assert db.scalar(select(func.count()).select_from(User)) == 0
        assert db.scalar(select(func.count()).select_from(UserProfile)) == 0


def test_concurrent_duplicate_signup_race() -> None:
    svc = AuthService()
    with _isolated_auth_schema(engine) as (schema_name, db):
        barrier = threading.Barrier(2)

        def worker() -> str:
            with engine.connect() as conn:
                conn.execute(text(f'SET search_path TO "{schema_name}"'))
                conn.commit()
                with Session(bind=conn) as thread_db:
                    barrier.wait(timeout=5)
                    try:
                        with thread_db.begin():
                            svc.signup(
                                thread_db,
                                SignupRequest(
                                    email="race@example.com",
                                    password="StrongPassword123!",
                                ),
                            )
                        return "ok"
                    except ConflictError as exc:
                        return exc.code

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(worker)
            f2 = pool.submit(worker)
            outcomes = sorted([f1.result(timeout=10), f2.result(timeout=10)])

        assert outcomes == ["EMAIL_ALREADY_EXISTS", "ok"]
        assert db.scalar(select(func.count()).select_from(User)) == 1


def test_profile_retrieval_update_versioning_and_user_isolation() -> None:
    with _isolated_auth_schema(engine) as (_, db):
        with _client_with_isolated_db(db) as client:
            # Unauthenticated -> 401
            assert client.get("/profile").status_code == 401

            r1 = client.post(
                "/auth/register",
                json={"email": "user1@example.com", "password": "StrongPassword123!"},
            )
            r2 = client.post(
                "/auth/register",
                json={"email": "user2@example.com", "password": "StrongPassword123!"},
            )
            t1 = r1.json()["access_token"]
            t2 = r2.json()["access_token"]

            # User 1 reads own profile
            p1_get = client.get("/profile", headers={"Authorization": f"Bearer {t1}"})
            assert p1_get.status_code == 200
            assert p1_get.json()["version"] == 1
            assert p1_get.json()["diet"] == "veg"

            # No-op PATCH does not increment version
            p1_noop = client.patch(
                "/profile",
                headers={"Authorization": f"Bearer {t1}"},
                json={"diet": "veg"},
            )
            assert p1_noop.status_code == 200
            assert p1_noop.json()["version"] == 1

            # Real PATCH updates fields, normalizes coords, validates allergens, bumps version
            p1_patch = client.patch(
                "/profile",
                headers={"Authorization": f"Bearer {t1}"},
                json={
                    "diet": "jain",
                    "allergens": ["Dairy", "peanut"],
                    "default_budget_paise": 75000,
                    "default_city": "Mumbai",
                    "default_lat": 19.07601234,
                    "default_lng": 72.87771234,
                    "default_address": "Bandra West",
                },
            )
            assert p1_patch.status_code == 200
            body = p1_patch.json()
            assert body["version"] == 2
            assert body["diet"] == "jain"
            assert body["allergens"] == ["dairy", "peanut"]
            assert body["default_budget_paise"] == 75000
            assert body["default_lat"] == 19.076012

            # Unknown allergen rejected by GuardrailService -> 422
            bad_alg = client.patch(
                "/profile",
                headers={"Authorization": f"Bearer {t1}"},
                json={"allergens": ["sesame"]},
            )
            assert bad_alg.status_code == 422
            assert bad_alg.json()["code"] == "UNKNOWN_ALLERGEN"

            # User 2's profile remains completely isolated and unchanged
            p2_get = client.get("/profile", headers={"Authorization": f"Bearer {t2}"})
            assert p2_get.status_code == 200
            assert p2_get.json()["version"] == 1
            assert p2_get.json()["diet"] == "veg"
            assert p2_get.json()["allergens"] == []


def test_jwt_scope_isolation_and_http_rejection() -> None:
    svc = AuthService()
    settings = get_settings()
    assert settings.jwt_secret_key is not None

    with _isolated_auth_schema(engine) as (_, db):
        with _client_with_isolated_db(db) as client:
            reg = client.post(
                "/auth/register",
                json={"email": "scoped@example.com", "password": "StrongPassword123!"},
            )
            assert reg.status_code == 201
            uid = uuid.UUID(reg.json()["user"]["id"])
            user_token = reg.json()["access_token"]

            # 1. Valid scope="user" token accepted by /profile and /auth/logout
            assert client.get("/profile", headers={"Authorization": f"Bearer {user_token}"}).status_code == 200
            assert client.patch(
                "/profile",
                headers={"Authorization": f"Bearer {user_token}"},
                json={"default_city": "Pune"},
            ).status_code == 200
            assert client.post("/auth/logout", headers={"Authorization": f"Bearer {user_token}"}).status_code == 200

            # 2. Valid scope="eval" token rejected by /profile (GET, PATCH) and /auth/logout
            eval_token, _ = svc.issue_access_token(uid, scope="eval", ttl_minutes=30)
            # Default verifier rejects eval; explicit allow-list accepts it for future /mcp
            with pytest.raises(AuthenticationError) as default_exc:
                svc.verify_access_token(eval_token)
            assert default_exc.value.code == "UNSUPPORTED_SCOPE"
            assert svc.verify_access_token(
                eval_token, allowed_scopes=frozenset({"user", "eval"})
            ).scope == "eval"

            for method, path, kwargs in (
                ("GET", "/profile", {}),
                ("PATCH", "/profile", {"json": {"default_city": "Delhi"}}),
                ("POST", "/auth/logout", {}),
            ):
                resp = client.request(
                    method,
                    path,
                    headers={"Authorization": f"Bearer {eval_token}"},
                    **kwargs,
                )
                assert resp.status_code == 401

            # 3. Missing scope claim rejected
            now_ts = int(datetime.now(timezone.utc).timestamp())
            missing_scope_tok = jwt.encode(
                {"sub": str(uid), "exp": now_ts + 300},
                settings.jwt_secret_key,
                algorithm=settings.jwt_algorithm,
            )
            assert client.get("/profile", headers={"Authorization": f"Bearer {missing_scope_tok}"}).status_code == 401

            # 4. Unsupported scope rejected
            admin_tok = jwt.encode(
                {"sub": str(uid), "scope": "admin", "exp": now_ts + 300},
                settings.jwt_secret_key,
                algorithm=settings.jwt_algorithm,
            )
            assert client.get("/profile", headers={"Authorization": f"Bearer {admin_tok}"}).status_code == 401

            # 5. Expired token rejected
            expired_tok = jwt.encode(
                {"sub": str(uid), "scope": "user", "exp": now_ts - 60},
                settings.jwt_secret_key,
                algorithm=settings.jwt_algorithm,
            )
            assert client.get("/profile", headers={"Authorization": f"Bearer {expired_tok}"}).status_code == 401

            # 6. Invalid signature rejected
            tampered_tok = user_token[:-2] + ("aa" if user_token[-2:] != "aa" else "bb")
            assert client.get("/profile", headers={"Authorization": f"Bearer {tampered_tok}"}).status_code == 401

            # 7. Valid scope="user" token for non-existent user rejected (401)
            ghost_tok, _ = svc.issue_access_token(uuid.uuid4(), scope="user", ttl_minutes=30)
            assert client.get("/profile", headers={"Authorization": f"Bearer {ghost_tok}"}).status_code == 401
            assert client.post("/auth/logout", headers={"Authorization": f"Bearer {ghost_tok}"}).status_code == 401


def test_jwt_algorithm_allowlist_and_header_rejection() -> None:
    settings = get_settings()
    assert settings.jwt_algorithm == "HS256"
    assert settings.jwt_secret_key is not None

    # 1. Settings rejects unsupported algorithms
    for bad_alg in ("none", "RS256", "HS512"):
        with pytest.raises(ValidationError):
            Settings(
                database_url="postgresql+psycopg://user@localhost:5432/twiggy_genie_test",
                jwt_secret_key=settings.jwt_secret_key,
                jwt_algorithm=bad_alg,  # type: ignore[arg-type]
            )

    # 2. AuthService fails closed even if Settings was constructed without validation
    for bad_alg in ("none", "RS256"):
        bad_settings = Settings.model_construct(
            database_url="postgresql+psycopg://user@localhost:5432/twiggy_genie_test",
            jwt_secret_key=settings.jwt_secret_key,
            jwt_algorithm=bad_alg,
            access_token_expire_minutes=60,
        )
        bad_svc = AuthService(settings=bad_settings)
        with pytest.raises(RuntimeError, match="Unsupported JWT_ALGORITHM"):
            bad_svc.issue_access_token(uuid.uuid4(), scope="user")

    # 3. Token headers with alg=none or alg=RS256 are rejected by verify_access_token
    svc = AuthService()
    uid = uuid.uuid4()
    t0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    hs256_tok, _ = svc.issue_access_token(uid, scope="user", now=t0)
    assert svc.verify_access_token(hs256_tok, now=t0).user_id == uid

    none_tok = jwt.encode(
        {"sub": str(uid), "scope": "user", "exp": int((t0 + timedelta(minutes=10)).timestamp())},
        "",
        algorithm="none",
    )
    with pytest.raises(AuthenticationError):
        svc.verify_access_token(none_tok, now=t0)

    # Forged RS256-header token signed with HMAC secret (alg-confusion attack) is rejected
    _, payload_b64, sig_b64 = hs256_tok.split(".")
    import base64
    import json

    rs256_header = base64.urlsafe_b64encode(
        json.dumps({"alg": "RS256", "typ": "JWT"}).encode("utf-8")
    ).rstrip(b"=").decode("ascii")
    forged_rs256_tok = f"{rs256_header}.{payload_b64}.{sig_b64}"
    with pytest.raises(AuthenticationError):
        svc.verify_access_token(forged_rs256_tok, now=t0)
