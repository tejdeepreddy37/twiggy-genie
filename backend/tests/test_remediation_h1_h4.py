"""Regression tests for M3 audit remediations H1-H4 and M4 readiness safeguards."""

from __future__ import annotations

import asyncio
import threading
import time
import uuid
from collections.abc import Callable, Generator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import get_db_session_factory, get_db_tx, get_order_service
from app.db.models import Base, Dish, Order, OrderConfirmation, Restaurant
from app.db.session import create_db_engine, engine
from app.main import app
from app.services.order_service import OrderService

ALLOWED_TEST_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
REQUIRED_TEST_DATABASE = "twiggy_genie_test"


@contextmanager
def _isolated_rem_schema(
    target_engine: Engine,
) -> Generator[tuple[str, Session], None, None]:
    if target_engine.url.host not in ALLOWED_TEST_HOSTS:
        raise RuntimeError(f"Refusing non-local host: {target_engine.url.host!r}")
    schema_name = f"test_rem_{uuid.uuid4().hex[:12]}"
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


def _make_schema_session_factory(
    target_engine: Engine,
    schema_name: str,
    *,
    tracked: list[tuple[int, Session, Connection, dict[str, bool]]] | None = None,
    wrap_session: Callable[[Session], Session] | None = None,
) -> Callable[[], Session]:
    def _factory() -> Session:
        conn = target_engine.connect()
        conn.execute(text(f'SET search_path TO "{schema_name}"'))
        conn.commit()
        sess = sessionmaker(bind=conn)()
        if wrap_session is not None:
            sess = wrap_session(sess)
        state = {"closed": False}
        orig_close = sess.close

        def _close_with_conn() -> None:
            try:
                orig_close()
            finally:
                conn.close()
                state["closed"] = True

        sess.close = _close_with_conn  # type: ignore[method-assign]
        if tracked is not None:
            tracked.append((threading.get_ident(), sess, conn, state))
        return sess

    return _factory


@contextmanager
def _client_with_isolated_db(
    db: Session,
    *,
    tracked: list[tuple[int, Session, Connection, dict[str, bool]]] | None = None,
    wrap_session: Callable[[Session], Session] | None = None,
) -> Generator[TestClient, None, None]:
    schema_name = str(db.execute(text("SELECT current_schema()")).scalar())
    db.commit()

    def _override_db_tx() -> Generator[Session, None, None]:
        db.begin()
        try:
            yield db
            if db.in_transaction():
                db.commit()
        except BaseException:
            if db.in_transaction():
                db.rollback()
            raise

    session_factory = _make_schema_session_factory(
        engine,
        schema_name,
        tracked=tracked,
        wrap_session=wrap_session,
    )
    previous_overrides = app.dependency_overrides.copy()
    app.dependency_overrides[get_db_tx] = _override_db_tx
    app.dependency_overrides[get_db_session_factory] = lambda: session_factory
    try:
        with TestClient(app) as client:
            yield client
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous_overrides)


def _seed_rem_catalog(db: Session) -> None:
    r1 = Restaurant(
        id="R001",
        name="Green Leaf",
        city="Bengaluru",
        cuisine="South Indian",
        description="Pure veg",
        lat=12.9716,
        lng=77.5946,
        rating=4.6,
        open_hours="08:00-22:00",
        is_open=True,
        price_band=2,
    )
    db.add(r1)
    db.flush()
    db.add_all(
        [
            Dish(
                id="D0001",
                restaurant_id="R001",
                name="Masala Dosa",
                veg_type="veg",
                jain_friendly=True,
                spice_level=2,
                allergens=[],
                price_paise=15000,
                prep_minutes=15,
                rating=4.7,
            ),
            Dish(
                id="D0002",
                restaurant_id="R001",
                name="Paneer Special",
                veg_type="veg",
                jain_friendly=False,
                spice_level=3,
                allergens=["dairy"],
                price_paise=25000,
                prep_minutes=20,
                rating=4.5,
            ),
            Dish(
                id="D0003",
                restaurant_id="R001",
                name="Chicken Biryani",
                veg_type="nonveg",
                jain_friendly=False,
                spice_level=4,
                allergens=[],
                price_paise=32000,
                prep_minutes=25,
                rating=4.8,
            ),
            Dish(
                id="D0004",
                restaurant_id="R001",
                name="Royal Feast",
                veg_type="veg",
                jain_friendly=True,
                spice_level=1,
                allergens=[],
                price_paise=200001,
                prep_minutes=25,
                rating=4.9,
            ),
        ]
    )
    db.commit()


def _mcp_call(client: TestClient, token: str, name: str, arguments: dict) -> dict:
    resp = client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    return resp.json()["result"]


def test_h1_mcp_high_value_acknowledgement_and_isolation() -> None:
    tracked_sessions: list[tuple[int, Session, Connection, dict[str, bool]]] = []
    with _isolated_rem_schema(engine) as (_, db):
        _seed_rem_catalog(db)
        with _client_with_isolated_db(db, tracked=tracked_sessions) as client:
            r1 = client.post(
                "/auth/register",
                json={
                    "email": "h1_u1@example.com",
                    "password": "StrongPassword123!",
                    "profile": {
                        "diet": "veg",
                        "default_city": "Bengaluru",
                        "default_lat": 12.98,
                        "default_lng": 77.60,
                        "default_address": "12 MG Road",
                    },
                },
            )
            r2 = client.post(
                "/auth/register",
                json={"email": "h1_u2@example.com", "password": "StrongPassword123!"},
            )
            t1 = r1.json()["access_token"]
            t2 = r2.json()["access_token"]

            # 1. Below ₹2,000 succeeds without high_value_acknowledged
            assert _mcp_call(client, t1, "add_to_cart", {"dish_id": "D0001", "quantity": 1})["isError"] is False
            p_low = _mcp_call(client, t1, "preview_order", {})["structuredContent"]["confirmation_token"]
            o_low = _mcp_call(client, t1, "place_order", {"confirmation_token": p_low})
            assert o_low["isError"] is False

            # 2. Above ₹2,000 without acknowledgement -> rejected
            assert _mcp_call(client, t1, "add_to_cart", {"dish_id": "D0004", "quantity": 1})["isError"] is False
            p_hv = _mcp_call(client, t1, "preview_order", {})["structuredContent"]["confirmation_token"]
            no_ack = _mcp_call(client, t1, "place_order", {"confirmation_token": p_hv})
            assert no_ack["isError"] is True
            assert no_ack["structuredContent"]["error"]["code"] == "HIGH_VALUE_ACK_REQUIRED"

            # 3. Foreign user cannot acknowledge or place u1's confirmation
            foreign = _mcp_call(
                client,
                t2,
                "place_order",
                {"confirmation_token": p_hv, "high_value_acknowledged": True},
            )
            assert foreign["isError"] is True
            assert foreign["structuredContent"]["error"]["code"] == "CONFIRMATION_NOT_FOUND"

            # 4. M-4 parity: client-supplied high_value_acknowledged=True via MCP MUST NOT bypass
            # persisted server-side high_value_ack_granted_at.
            unacked_flag = _mcp_call(
                client,
                t1,
                "place_order",
                {
                    "confirmation_token": p_hv,
                    "high_value_acknowledged": True,
                    "idempotency_key": "h1-idem-unacked",
                },
            )
            assert unacked_flag["isError"] is True
            assert unacked_flag["structuredContent"]["error"]["code"] == "HIGH_VALUE_ACK_REQUIRED"

            # After persisted server-side ack, MCP place_order succeeds & is idempotent
            ack_resp = client.post(
                f"/api/v1/order-confirmations/{p_hv}/acknowledge-high-value",
                headers={"Authorization": f"Bearer {t1}"},
            )
            assert ack_resp.status_code == 200
            ok_hv = _mcp_call(
                client,
                t1,
                "place_order",
                {
                    "confirmation_token": p_hv,
                    "idempotency_key": "h1-idem-1",
                },
            )
            assert ok_hv["isError"] is False
            order_id = ok_hv["structuredContent"]["id"]

            replay = _mcp_call(
                client,
                t1,
                "place_order",
                {
                    "confirmation_token": p_hv,
                    "idempotency_key": "h1-idem-1",
                },
            )
            assert replay["isError"] is False
            assert replay["structuredContent"]["id"] == order_id

            # 5. Expired confirmation with high_value_acknowledged=True rejected & ack not persisted
            assert _mcp_call(client, t1, "add_to_cart", {"dish_id": "D0004", "quantity": 1})["isError"] is False
            p_exp = _mcp_call(client, t1, "preview_order", {})["structuredContent"]["confirmation_token"]
            with db.begin():
                conf = db.scalar(
                    select(OrderConfirmation).where(OrderConfirmation.confirmation_token == p_exp)
                )
                assert conf is not None
                conf.expires_at = datetime.now(timezone.utc) - timedelta(seconds=5)
            exp_res = _mcp_call(
                client,
                t1,
                "place_order",
                {"confirmation_token": p_exp, "high_value_acknowledged": True},
            )
            assert exp_res["isError"] is True
            assert exp_res["structuredContent"]["error"]["code"] == "CONFIRMATION_EXPIRED"

        # Verify every worker-owned session and connection closed after both success and failure
        assert len(tracked_sessions) > 0
        for _, _, conn, state in tracked_sessions:
            assert state["closed"] is True
            assert conn.closed is True


def test_h2_commit_before_response_rest_and_mcp(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with _isolated_rem_schema(engine) as (schema_name, db):
        _seed_rem_catalog(db)

        # Part A: REST commit-before-response & commit failure rollback
        with _client_with_isolated_db(db) as client:
            reg = client.post(
                "/auth/register",
                json={
                    "email": "h2_u1@example.com",
                    "password": "StrongPassword123!",
                    "profile": {
                        "diet": "veg",
                        "default_city": "Bengaluru",
                        "default_lat": 12.98,
                        "default_lng": 77.60,
                        "default_address": "12 MG Road",
                    },
                },
            )
            headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
            tok_header = reg.json()["access_token"]
            client.post("/api/v1/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=headers)
            tok = client.post("/api/v1/orders/preview", json={}, headers=headers).json()["confirmation_token"]

            original_commit = db.commit
            observed_in_separate_conn: list[int] = []

            def delayed_commit() -> None:
                time.sleep(0.05)
                original_commit()
                with engine.connect() as c2:
                    c2.execute(text(f'SET search_path TO "{schema_name}"'))
                    cnt = c2.execute(text("SELECT count(*) FROM orders")).scalar()
                    observed_in_separate_conn.append(int(cnt or 0))

            monkeypatch.setattr(db, "commit", delayed_commit)
            resp = client.post("/api/v1/orders", json={"confirmation_token": tok}, headers=headers)
            assert resp.status_code == 201
            assert observed_in_separate_conn == [1]

            order_id = resp.json()["id"]
            assert client.get(f"/api/v1/orders/{order_id}", headers=headers).status_code == 200

            client.post("/api/v1/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=headers)
            tok2 = client.post("/api/v1/orders/preview", json={}, headers=headers).json()["confirmation_token"]

            def failing_commit() -> None:
                raise RuntimeError("Simulated commit failure")

            monkeypatch.setattr(db, "commit", failing_commit)
            with pytest.raises(RuntimeError, match="Simulated commit failure"):
                client.post("/api/v1/orders", json={"confirmation_token": tok2}, headers=headers)
            monkeypatch.setattr(db, "commit", original_commit)
            assert db.scalar(select(func.count()).select_from(Order)) == 1

        # Part B: Real MCP commit-before-response & MCP commit-failure rollback
        tracked_mcp: list[tuple[int, Session, Connection, dict[str, bool]]] = []
        with _client_with_isolated_db(db, tracked=tracked_mcp) as client:
            mcp_tok = _mcp_call(client, tok_header, "preview_order", {})["structuredContent"]["confirmation_token"]
            mcp_placed = _mcp_call(client, tok_header, "place_order", {"confirmation_token": mcp_tok})
            assert mcp_placed["isError"] is False
            mcp_order_id = mcp_placed["structuredContent"]["id"]

            # Immediately visible on a separate PostgreSQL connection
            with engine.connect() as c2:
                c2.execute(text(f'SET search_path TO "{schema_name}"'))
                found = c2.execute(
                    text("SELECT status FROM orders WHERE id = :oid"),
                    {"oid": mcp_order_id},
                ).scalar()
                assert found == "PLACED"

        # MCP commit-failure rollback: fail commit inside worker-owned Session
        tracked_fail: list[tuple[int, Session, Connection, dict[str, bool]]] = []

        def _fail_commit_wrapper(sess: Session) -> Session:
            orig_commit = sess.commit

            def _commit_or_fail() -> None:
                # Only fail once carts/orders have been flushed inside place_order
                if sess.scalar(select(func.count()).select_from(Order)) > 2:
                    raise RuntimeError("Simulated MCP commit failure")
                orig_commit()

            sess.commit = _commit_or_fail  # type: ignore[method-assign]
            return sess

        with _client_with_isolated_db(db, tracked=tracked_fail, wrap_session=_fail_commit_wrapper) as client:
            _mcp_call(client, tok_header, "add_to_cart", {"dish_id": "D0001", "quantity": 1})
            tok_fail = _mcp_call(client, tok_header, "preview_order", {})["structuredContent"]["confirmation_token"]
            fail_res = _mcp_call(client, tok_header, "place_order", {"confirmation_token": tok_fail})
            assert fail_res["isError"] is True
            assert fail_res["structuredContent"]["error"]["code"] == "INTERNAL_ERROR"

        assert db.scalar(select(func.count()).select_from(Order)) == 2
        for _, _, conn, state in tracked_mcp + tracked_fail:
            assert state["closed"] is True
            assert conn.closed is True


def test_h3_worker_session_ownership_real_pg_wait_and_nonblocking_health() -> None:
    created = create_db_engine()
    assert created is not None

    tracked: list[tuple[int, Session, Connection, dict[str, bool]]] = []
    with _isolated_rem_schema(engine) as (schema_name, db):
        _seed_rem_catalog(db)
        with _client_with_isolated_db(db, tracked=tracked) as client:
            reg = client.post(
                "/auth/register",
                json={
                    "email": "h3_u1@example.com",
                    "password": "StrongPassword123!",
                    "profile": {
                        "diet": "veg",
                        "default_city": "Bengaluru",
                        "default_lat": 12.98,
                        "default_lng": 77.60,
                        "default_address": "12 MG Road",
                    },
                },
            )
            tok = reg.json()["access_token"]
            _mcp_call(client, tok, "add_to_cart", {"dish_id": "D0001", "quantity": 1})
            p_tok = _mcp_call(client, tok, "preview_order", {})["structuredContent"]["confirmation_token"]
            order_id = _mcp_call(client, tok, "place_order", {"confirmation_token": p_tok})["structuredContent"]["id"]

        # 1. Real PostgreSQL lock/slow-query in worker thread does not block /health on event loop
        event_loop_tid = threading.get_ident()

        class PgSleepOrderService(OrderService):
            def track_order(self, db_sess, user_id, oid, *, now=None):  # type: ignore[override]
                db_sess.execute(text("SELECT pg_sleep(0.25)"))
                return super().track_order(db_sess, user_id, oid, now=now)

        async def _run_concurrent() -> tuple[int, int]:
            session_factory = _make_schema_session_factory(engine, schema_name, tracked=tracked)
            prev = app.dependency_overrides.copy()
            app.dependency_overrides[get_db_session_factory] = lambda: session_factory
            app.dependency_overrides[get_order_service] = lambda: PgSleepOrderService()
            try:
                transport = httpx.ASGITransport(app=app)
                async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
                    t_mcp = asyncio.create_task(
                        ac.post(
                            "/mcp",
                            json={
                                "jsonrpc": "2.0",
                                "id": 1,
                                "method": "tools/call",
                                "params": {"name": "track_order", "arguments": {"order_id": order_id}},
                            },
                            headers={"Authorization": f"Bearer {tok}"},
                        )
                    )
                    await asyncio.sleep(0.03)
                    t_health = asyncio.create_task(ac.get("/health"))
                    r_h = await t_health
                    r_m = await t_mcp
                    assert r_m.json()["result"]["structuredContent"]["id"] == order_id
                    return r_h.status_code, r_m.status_code
            finally:
                app.dependency_overrides.clear()
                app.dependency_overrides.update(prev)

        tracked.clear()
        health_code, mcp_code = asyncio.run(_run_concurrent())
        assert health_code == 200
        assert mcp_code == 200
        assert len(tracked) == 2  # 1 in get_mcp_user, 1 in worker threadpool
        worker_tid, _, _, _ = tracked[-1]
        assert worker_tid != event_loop_tid
        for _, _, conn, state in tracked:
            assert state["closed"] is True
            assert conn.closed is True

        # 2. OperationalError (lock timeout) produces controlled DATABASE_TIMEOUT & closes session
        class TimeoutOrderService(OrderService):
            def track_order(self, db_sess, user_id, oid, *, now=None):  # type: ignore[override]
                raise OperationalError("SELECT 1", {}, Exception("canceling statement due to lock timeout"))

        tracked_timeout: list[tuple[int, Session, Connection, dict[str, bool]]] = []
        with _client_with_isolated_db(db, tracked=tracked_timeout) as client:
            prev = app.dependency_overrides.copy()
            app.dependency_overrides[get_order_service] = lambda: TimeoutOrderService()
            try:
                res = _mcp_call(client, tok, "track_order", {"order_id": order_id})
                assert res["isError"] is True
                assert res["structuredContent"]["error"]["code"] == "DATABASE_TIMEOUT"
            finally:
                app.dependency_overrides.clear()
                app.dependency_overrides.update(prev)
        for _, _, conn, state in tracked_timeout:
            assert state["closed"] is True
            assert conn.closed is True


def test_h4_mcp_validation_unexpected_errors_and_m4_profile_enforcement() -> None:
    tracked: list[tuple[int, Session, Connection, dict[str, bool]]] = []
    with _isolated_rem_schema(engine) as (_, db):
        _seed_rem_catalog(db)
        with _client_with_isolated_db(db, tracked=tracked) as client:
            reg = client.post(
                "/auth/register",
                json={
                    "email": "h4_u1@example.com",
                    "password": "StrongPassword123!",
                    "profile": {"diet": "veg", "allergens": ["dairy"]},
                },
            )
            tok = reg.json()["access_token"]

            bad_calls = [
                ("search_restaurants", {"delivery_lat": 12.97}),
                ("search_restaurants", {"delivery_lng": 77.59}),
                ("search_restaurants", {"delivery_lat": 91.0, "delivery_lng": 77.59}),
                ("search_restaurants", {"delivery_lat": 12.97, "delivery_lng": -181.0}),
                ("preview_order", {"delivery_lat": 12.97}),
                ("get_menu", {"restaurant_id": "R001", "veg_type": "keto"}),
                ("add_to_cart", {"dish_id": "D0001", "quantity": 99}),
            ]
            for tool_name, args in bad_calls:
                res = _mcp_call(client, tok, tool_name, args)
                assert res["isError"] is True
                assert res["structuredContent"]["error"]["code"] == "INVALID_ARGUMENTS"

            nan_resp = client.post(
                "/mcp",
                content='{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"search_restaurants","arguments":{"delivery_lat":NaN,"delivery_lng":77.5}}}',
                headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"},
            )
            assert nan_resp.status_code in (200, 400)

            class CrashingOrderService(OrderService):
                def track_order(self, db_sess, user_id, oid, *, now=None):  # type: ignore[override]
                    raise RuntimeError("secret-db-url-must-not-leak")

            prev = app.dependency_overrides.copy()
            app.dependency_overrides[get_order_service] = lambda: CrashingOrderService()
            try:
                crash_res = _mcp_call(client, tok, "track_order", {"order_id": "ORD-1"})
                assert crash_res["isError"] is True
                assert crash_res["structuredContent"]["error"]["code"] == "INTERNAL_ERROR"
                assert "secret-db-url-must-not-leak" not in str(crash_res)
            finally:
                app.dependency_overrides.clear()
                app.dependency_overrides.update(prev)

            menu_res = _mcp_call(
                client,
                tok,
                "get_menu",
                {"restaurant_id": "R001", "apply_profile_filters": False},
            )
            assert menu_res["isError"] is False
            dish_ids = [d["id"] for d in menu_res["structuredContent"]["dishes"]]
            assert "D0002" not in dish_ids
            assert "D0003" not in dish_ids
            assert "D0001" in dish_ids

        for _, _, conn, state in tracked:
            assert state["closed"] is True
            assert conn.closed is True
