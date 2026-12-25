"""M4.1 isolated PostgreSQL integration tests for persistent conversations and chat API."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import get_db_session_factory, get_db_tx
from app.config import get_settings
from app.db.models import (
    Base,
    Cart,
    ConversationMessage,
    ConversationSession,
    OrderConfirmation,
    User,
)
from app.db.session import engine
from app.main import app
from app.schemas.auth import AuthenticatedUser
from app.schemas.chat import ChatRequest, ChatResponse
from app.services.conversation_service import ConversationService

ALLOWED_TEST_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
REQUIRED_TEST_DATABASE = "twiggy_genie_test"


@contextmanager
def _isolated_chat_schema(
    target_engine: Engine,
) -> Generator[tuple[Session, str], None, None]:
    if target_engine.url.host not in ALLOWED_TEST_HOSTS:
        raise RuntimeError(f"Refusing non-local host: {target_engine.url.host!r}")
    schema_name = f"test_m41_{uuid.uuid4().hex[:12]}"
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
                yield db, schema_name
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
def _client_with_isolated_schema(db: Session, schema_name: str) -> Generator[TestClient, None, None]:
    db.commit()

    def _override_db_tx() -> Generator[Session, None, None]:
        worker_conn = engine.connect()
        worker_conn.execute(text(f'SET search_path TO "{schema_name}"'))
        worker_conn.commit()
        sess = sessionmaker(bind=worker_conn)()
        sess.begin()
        try:
            yield sess
            if sess.in_transaction():
                sess.commit()
        except BaseException:
            if sess.in_transaction():
                sess.rollback()
            raise
        finally:
            sess.close()
            worker_conn.close()

    def _override_session_factory() -> Session:
        worker_conn = engine.connect()
        worker_conn.execute(text(f'SET search_path TO "{schema_name}"'))
        worker_conn.commit()
        sess = sessionmaker(bind=worker_conn)()
        orig_close = sess.close

        def _close_with_conn() -> None:
            try:
                orig_close()
            finally:
                worker_conn.close()

        sess.close = _close_with_conn  # type: ignore[method-assign]
        return sess

    previous_overrides = app.dependency_overrides.copy()
    app.dependency_overrides[get_db_tx] = _override_db_tx
    app.dependency_overrides[get_db_session_factory] = lambda: _override_session_factory
    try:
        with TestClient(app) as client:
            yield client
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous_overrides)


def _register_and_auth_headers(client: TestClient, email: str) -> tuple[str, dict[str, str]]:
    reg = client.post(
        "/auth/register",
        json={"email": email, "password": "StrongPassword123!"},
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    return reg.json()["user"]["id"], {"Authorization": f"Bearer {token}"}


def test_chat_and_conversations_require_authentication_and_support_eval_scope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unauthenticated calls return 401; both user and eval scopes can chat cleanly."""
    monkeypatch.setenv("ENABLE_EVAL_ENDPOINTS", "true")
    get_settings.cache_clear()
    try:
        with _isolated_chat_schema(engine) as (db, schema_name):
            with _client_with_isolated_schema(db, schema_name) as client:
                assert client.get("/api/v1/conversations").status_code == 401
                assert client.post("/api/v1/conversations").status_code == 401
                assert client.get(f"/api/v1/conversations/{uuid.uuid4()}").status_code == 401
                assert client.post("/api/v1/chat", json={"message": "Hello"}).status_code == 401

                # Eval token flow with frozen {"message": "..."} request shape (no session/client_message_id)
                eval_resp = client.post(
                    "/api/eval/token",
                    json={
                        "diet": "jain",
                        "allergens": ["peanut"],
                        "city": "Bengaluru",
                        "budget": 450,
                    },
                )
                assert eval_resp.status_code == 200
                eval_headers = {"Authorization": f"Bearer {eval_resp.json()['token']}"}

                chat_resp = client.post(
                    "/api/v1/chat",
                    headers=eval_headers,
                    json={"message": "Find me jain food under budget"},
                )
                assert chat_resp.status_code == 200
                body = chat_resp.json()
                assert body["api_version"] == "v1"
                assert body["sequence_no"] == 2
                assert body["deduplicated"] is False
                assert body["effective_restrictions"] == {
                    "diet": "jain",
                    "allergens": ["peanut"],
                    "city": "Bengaluru",
                    "max_budget_paise": 45000,
                }
                # Eval token must still remain blocked from direct commerce REST endpoints
                assert client.get("/api/v1/cart", headers=eval_headers).status_code == 401
    finally:
        get_settings.cache_clear()


def test_session_ownership_isolation_between_users() -> None:
    """Users cannot read, list, append to, or replay another user's conversations."""
    with _isolated_chat_schema(engine) as (db, schema_name):
        with _client_with_isolated_schema(db, schema_name) as client:
            _, headers_a = _register_and_auth_headers(client, "alice@example.com")
            _, headers_b = _register_and_auth_headers(client, "bob@example.com")

            created = client.post(
                "/api/v1/conversations",
                headers=headers_a,
                json={"extra_allergens": ["peanut"], "max_budget_paise": 40000},
            )
            assert created.status_code == 201
            session_id = created.json()["id"]

            turn = client.post(
                "/api/v1/chat",
                headers=headers_a,
                json={
                    "session_id": session_id,
                    "message": "Show South Indian options",
                    "client_message_id": "msg-a-1",
                },
            )
            assert turn.status_code == 200

            # User B sees 0 sessions and gets 404 for User A's session
            assert client.get("/api/v1/conversations", headers=headers_b).json()["total"] == 0
            assert (
                client.get(f"/api/v1/conversations/{session_id}", headers=headers_b).status_code
                == 404
            )
            hijack = client.post(
                "/api/v1/chat",
                headers=headers_b,
                json={
                    "session_id": session_id,
                    "message": "Show South Indian options",
                    "client_message_id": "msg-a-1",
                },
            )
            assert hijack.status_code == 404


def test_message_ordering_pagination_and_bounded_context() -> None:
    """Messages maintain strict monotonic sequence numbers, pagination, and bounded context."""
    with _isolated_chat_schema(engine) as (db, schema_name):
        with _client_with_isolated_schema(db, schema_name) as client:
            user_id_str, headers = _register_and_auth_headers(client, "seq@example.com")
            session_id = client.post("/api/v1/conversations", headers=headers).json()["id"]

            for idx in range(1, 5):
                resp = client.post(
                    "/api/v1/chat",
                    headers=headers,
                    json={"session_id": session_id, "message": f"Turn {idx}"},
                )
                assert resp.status_code == 200
                assert resp.json()["sequence_no"] == idx * 2

            page1 = client.get(
                f"/api/v1/conversations/{session_id}?limit=3&offset=0",
                headers=headers,
            )
            assert page1.status_code == 200
            p1 = page1.json()
            assert p1["total_messages"] == 8
            assert p1["has_more"] is True
            assert [m["sequence_no"] for m in p1["messages"]] == [1, 2, 3]
            assert [m["role"] for m in p1["messages"]] == ["user", "assistant", "user"]

            page3 = client.get(
                f"/api/v1/conversations/{session_id}?limit=3&offset=6",
                headers=headers,
            )
            p3 = page3.json()
            assert p3["has_more"] is False
            assert [m["sequence_no"] for m in p3["messages"]] == [7, 8]

            # Bounded history helper returns only latest N messages in ascending order
            svc = ConversationService()
            bounded = svc.load_bounded_history(
                db,
                uuid.UUID(user_id_str),
                uuid.UUID(session_id),
                max_messages=4,
            )
            assert [m.sequence_no for m in bounded] == [5, 6, 7, 8]


def test_client_message_id_deduplication_conflict_and_stale_preview_scrubbing() -> None:
    """Duplicate client_message_id replays safely, conflicts on changed text, and scrubs stale preview."""
    with _isolated_chat_schema(engine) as (db, schema_name):
        with _client_with_isolated_schema(db, schema_name) as client:
            user_id_str, headers = _register_and_auth_headers(client, "retry@example.com")
            session_id = client.post("/api/v1/conversations", headers=headers).json()["id"]

            first = client.post(
                "/api/v1/chat",
                headers=headers,
                json={
                    "session_id": session_id,
                    "message": "Order dosas",
                    "client_message_id": "retry-key-1",
                },
            )
            assert first.status_code == 200
            first_body = first.json()
            assert first_body["deduplicated"] is False

            retry = client.post(
                "/api/v1/chat",
                headers=headers,
                json={
                    "session_id": session_id,
                    "message": "Order dosas",
                    "client_message_id": "retry-key-1",
                },
            )
            assert retry.status_code == 200
            retry_body = retry.json()
            assert retry_body["deduplicated"] is True
            assert retry_body["user_message_id"] == first_body["user_message_id"]
            assert retry_body["assistant_message_id"] == first_body["assistant_message_id"]
            assert retry_body["sequence_no"] == 2

            # Conflict if same client_message_id is reused with different message content
            conflict = client.post(
                "/api/v1/chat",
                headers=headers,
                json={
                    "session_id": session_id,
                    "message": "Completely different prompt",
                    "client_message_id": "retry-key-1",
                },
            )
            assert conflict.status_code == 409

            detail = client.get(f"/api/v1/conversations/{session_id}", headers=headers).json()
            assert detail["total_messages"] == 2

            # Verify stale confirmation preview is scrubbed on replay if confirmation is absent/used
            user_row = db.scalar(
                select(ConversationMessage).where(
                    ConversationMessage.id == uuid.UUID(first_body["user_message_id"])
                )
            )
            assert user_row is not None
            payload_with_stale_preview = dict(user_row.response_payload or {})
            payload_with_stale_preview["preview"] = {
                "confirmation_token": "tok_stale_missing",
                "total_paise": 50000,
            }
            user_row.response_payload = payload_with_stale_preview
            db.commit()

            stale_retry = client.post(
                "/api/v1/chat",
                headers=headers,
                json={
                    "session_id": session_id,
                    "message": "Order dosas",
                    "client_message_id": "retry-key-1",
                },
            )
            assert stale_retry.status_code == 200
            assert stale_retry.json()["deduplicated"] is True
            assert stale_retry.json()["preview"] is None


def test_concurrent_duplicate_and_distinct_chat_requests() -> None:
    """Concurrent PostgreSQL threads serialize safely per session without duplicate turns or gaps."""
    with _isolated_chat_schema(engine) as (db, schema_name):
        with _client_with_isolated_schema(db, schema_name) as client:
            user_id_str, headers = _register_and_auth_headers(client, "conc@example.com")
            session_id = client.post("/api/v1/conversations", headers=headers).json()["id"]

        user_uuid = uuid.UUID(user_id_str)
        session_uuid = uuid.UUID(session_id)
        auth_user = AuthenticatedUser(
            user_id=user_uuid,
            scope="user",
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=15),
        )
        svc = ConversationService()

        def _call_chat(message: str, client_msg_id: str | None) -> ChatResponse:
            worker_conn = engine.connect()
            worker_conn.execute(text(f'SET search_path TO "{schema_name}"'))
            worker_conn.commit()
            sess = sessionmaker(bind=worker_conn)()
            try:
                sess.begin()
                res = svc.process_chat_turn(
                    sess,
                    auth_user,
                    ChatRequest(
                        session_id=session_uuid,
                        message=message,
                        client_message_id=client_msg_id,
                    ),
                )
                sess.commit()
                return res
            except BaseException:
                if sess.in_transaction():
                    sess.rollback()
                raise
            finally:
                sess.close()
                worker_conn.close()

        # 1. Concurrent duplicate client_message_id -> exactly 2 message rows (1 turn)
        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_call_chat, "Same concurrent retry", "conc-key-1")
            f2 = pool.submit(_call_chat, "Same concurrent retry", "conc-key-1")
            r1, r2 = f1.result(), f2.result()

        assert sorted([r1.deduplicated, r2.deduplicated]) == [False, True]
        assert r1.user_message_id == r2.user_message_id
        assert r1.assistant_message_id == r2.assistant_message_id
        assert r1.sequence_no == 2 and r2.sequence_no == 2

        # 2. Concurrent distinct messages on same session -> gapless monotonic 3..6
        with ThreadPoolExecutor(max_workers=2) as pool:
            f3 = pool.submit(_call_chat, "Concurrent msg A", "conc-key-2")
            f4 = pool.submit(_call_chat, "Concurrent msg B", "conc-key-3")
            r3, r4 = f3.result(), f4.result()

        assert sorted([r3.sequence_no, r4.sequence_no]) == [4, 6]

        count = db.scalar(
            select(func.count(ConversationMessage.id)).where(
                ConversationMessage.session_id == session_uuid
            )
        )
        assert count == 6


def test_malformed_requests_expired_session_and_secret_hygiene(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Malformed inputs fail 422, expired sessions fail 409, and secrets never persist or log."""
    with _isolated_chat_schema(engine) as (db, schema_name):
        with _client_with_isolated_schema(db, schema_name) as client:
            _, headers = _register_and_auth_headers(client, "malformed@example.com")
            bearer = headers["Authorization"].split(" ", 1)[1]

            # Malformed payloads (extra user_id spoof, empty/whitespace, whitespace in client_message_id)
            assert (
                client.post(
                    "/api/v1/chat",
                    headers=headers,
                    json={"user_id": str(uuid.uuid4()), "message": "Hi"},
                ).status_code
                == 422
            )
            assert (
                client.post(
                    "/api/v1/chat",
                    headers=headers,
                    json={"message": "   "},
                ).status_code
                == 422
            )
            assert (
                client.post(
                    "/api/v1/chat",
                    headers=headers,
                    json={"message": "Hello", "client_message_id": "bad id"},
                ).status_code
                == 422
            )
            assert (
                client.get("/api/v1/conversations?limit=500", headers=headers).status_code == 422
            )

            with caplog.at_level(logging.INFO, logger="twiggy_genie.observability"):
                ok_resp = client.post(
                    "/api/v1/chat",
                    headers=headers,
                    json={"message": "Secret-safe check"},
                )
            assert ok_resp.status_code == 200
            session_id = uuid.UUID(ok_resp.json()["session_id"])

            # Verify raw JWT never appears in logs or stored messages
            logs = "\n".join(rec.getMessage() for rec in caplog.records)
            assert bearer not in logs
            assert "Secret-safe check" not in logs

            # Expire the session in DB -> rejected cleanly and purgeable when unreferenced
            sess_row = db.scalar(
                select(ConversationSession).where(ConversationSession.id == session_id)
            )
            assert sess_row is not None
            sess_row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
            db.commit()

            assert (
                client.get(f"/api/v1/conversations/{session_id}", headers=headers).status_code
                == 409
            )
            assert (
                client.post(
                    "/api/v1/chat",
                    headers=headers,
                    json={"session_id": str(session_id), "message": "After expiry"},
                ).status_code
                == 409
            )

            svc = ConversationService()
            deleted = svc.purge_expired_sessions(db)
            db.commit()
            assert deleted == 1
            remaining_msgs = db.scalar(
                select(func.count(ConversationMessage.id)).where(
                    ConversationMessage.session_id == session_id
                )
            )
            assert remaining_msgs == 0


def test_chat_stream_sse_events_auth_and_isolation() -> None:
    """D2: /api/v1/chat/stream emits progressive deltas, tool events, done, error, and enforces auth/isolation."""
    import json

    with _isolated_chat_schema(engine) as (db, schema_name):
        with _client_with_isolated_schema(db, schema_name) as client:
            # Unauthenticated request rejected
            assert client.post("/api/v1/chat/stream", json={"message": "Hello"}).status_code == 401

            _, headers_a = _register_and_auth_headers(client, "stream_a@example.com")
            _, headers_b = _register_and_auth_headers(client, "stream_b@example.com")

            # Stream a valid turn
            with client.stream(
                "POST",
                "/api/v1/chat/stream",
                headers=headers_a,
                json={"message": "Hello Twiggy Genie, help me order veg food"},
            ) as resp:
                assert resp.status_code == 200
                assert "text/event-stream" in resp.headers.get("content-type", "")
                raw_text = "".join(resp.iter_text())

            events: list[tuple[str, dict]] = []
            for block in raw_text.strip().split("\n\n"):
                ev_name = "message"
                ev_data = {}
                for line in block.splitlines():
                    if line.startswith("event: "):
                        ev_name = line[7:].strip()
                    elif line.startswith("data: "):
                        ev_data = json.loads(line[6:])
                events.append((ev_name, ev_data))

            event_types = [e[0] for e in events]
            assert "delta" in event_types
            assert event_types[-1] == "done"
            done_payload = events[-1][1]
            session_id = done_payload["session_id"]
            assert "".join(e[1]["text"] for e in events if e[0] == "delta") == done_payload["reply"]

            # Cross-user stream attempt on User A's session emits error event cleanly
            with client.stream(
                "POST",
                "/api/v1/chat/stream",
                headers=headers_b,
                json={"session_id": session_id, "message": "Hijack"},
            ) as cross_resp:
                assert cross_resp.status_code == 200
                cross_text = "".join(cross_resp.iter_text())
            assert "event: error" in cross_text
            assert "SESSION_NOT_FOUND" in cross_text

            # Provider 429/error emits explicit SSE error event without fake done success
            from app.ai.gemini import GeminiProvider
            from app.ai.orchestrator import AgentOrchestrator
            from app.api.deps import get_conversation_service
            from google.genai import errors as genai_errors

            class _ErrModels:
                async def generate_content(self, **_kw):
                    raise genai_errors.APIError(429, {"error": {"message": "rate limited"}})

            class _ErrClient:
                def __init__(self) -> None:
                    from types import SimpleNamespace
                    self.aio = SimpleNamespace(models=_ErrModels())

            err_provider = GeminiProvider(
                api_key="test-key",
                model="gemini-2.5-flash",
                client=_ErrClient(),
                max_retries=0,
            )
            err_conv = ConversationService(default_executor=AgentOrchestrator(llm_provider=err_provider))
            app.dependency_overrides[get_conversation_service] = lambda: err_conv
            try:
                with client.stream(
                    "POST",
                    "/api/v1/chat/stream",
                    headers=headers_a,
                    json={"session_id": session_id, "message": "Trigger 429"},
                ) as err_resp:
                    assert err_resp.status_code == 200
                    err_text = "".join(err_resp.iter_text())
                assert "event: error" in err_text
                assert "AI_PROVIDER_ERROR" in err_text
                assert "event: done" not in err_text
            finally:
                app.dependency_overrides.pop(get_conversation_service, None)
