"""Isolated PostgreSQL and Streamable HTTP tests for the /mcp server and all 8 tools."""

from __future__ import annotations

import json
import uuid
from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import get_db_session_factory, get_db_tx
from app.config import get_settings
from app.db.enums import DietType
from app.db.models import Base, Dish, Restaurant
from app.db.session import engine
from app.main import app
from app.schemas.auth import SignupRequest
from app.schemas.session import SessionRestrictionUpdate
from app.services.auth_service import AuthService
from app.services.session_service import ConversationSessionService

ALLOWED_TEST_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
REQUIRED_TEST_DATABASE = "twiggy_genie_test"

EXPECTED_TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}


@contextmanager
def _isolated_mcp_schema(
    target_engine: Engine,
) -> Generator[Session, None, None]:
    if target_engine.url.host not in ALLOWED_TEST_HOSTS:
        raise RuntimeError(f"Refusing non-local host: {target_engine.url.host!r}")
    schema_name = f"test_mcp_{uuid.uuid4().hex[:12]}"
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
    schema_name = db.execute(text("SELECT current_schema()")).scalar()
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

    def _session_factory() -> Session:
        conn = engine.connect()
        conn.execute(text(f'SET search_path TO "{schema_name}"'))
        conn.commit()
        sess = sessionmaker(bind=conn)()
        orig_close = sess.close

        def _close_with_conn() -> None:
            try:
                orig_close()
            finally:
                conn.close()

        sess.close = _close_with_conn  # type: ignore[method-assign]
        return sess

    previous_overrides = app.dependency_overrides.copy()
    app.dependency_overrides[get_db_tx] = _override_db_tx
    app.dependency_overrides[get_db_session_factory] = lambda: _session_factory
    try:
        with TestClient(app) as client:
            yield client
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous_overrides)


def _seed_mcp_catalog(db: Session) -> None:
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
    r_closed = Restaurant(
        id="R002",
        name="Closed Kitchen",
        city="Bengaluru",
        cuisine="Fast Food",
        description="Closed",
        lat=12.9750,
        lng=77.6000,
        rating=4.0,
        open_hours="22:00-04:00",
        is_open=False,
        price_band=1,
    )
    db.add_all([r1, r_closed])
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
                name="Royal Feast",
                veg_type="veg",
                jain_friendly=True,
                spice_level=1,
                allergens=[],
                price_paise=200001,
                prep_minutes=25,
                rating=4.9,
            ),
            Dish(
                id="D0004",
                restaurant_id="R002",
                name="Closed Burger",
                veg_type="veg",
                jain_friendly=True,
                spice_level=1,
                allergens=[],
                price_paise=10000,
                prep_minutes=10,
                rating=4.0,
            ),
        ]
    )
    db.commit()


def _mcp_rpc(
    client: TestClient,
    token: str,
    method: str,
    params: dict | None = None,
    *,
    req_id: int | None = 1,
    accept: str = "application/json",
) -> tuple[int, dict, dict]:
    payload: dict = {"jsonrpc": "2.0", "method": method}
    if req_id is not None:
        payload["id"] = req_id
    if params is not None:
        payload["params"] = params
    resp = client.post(
        "/mcp",
        json=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": accept,
        },
    )
    if resp.status_code in (202, 204):
        return resp.status_code, {}, dict(resp.headers)
    if "text/event-stream" in resp.headers.get("content-type", ""):
        data_line = next(
            line for line in resp.text.splitlines() if line.startswith("data: ")
        )
        return resp.status_code, json.loads(data_line[6:]), dict(resp.headers)
    return resp.status_code, resp.json(), dict(resp.headers)


def test_mcp_auth_protocol_discovery_and_argument_validation() -> None:
    settings = get_settings()
    assert settings.jwt_secret_key is not None
    auth_svc = AuthService()

    with _isolated_mcp_schema(engine) as db:
        _seed_mcp_catalog(db)
        with _client_with_isolated_db(db) as client:
            # Missing / invalid / expired / unsupported-scope / non-existent-user -> 401
            assert client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"}).status_code == 401
            assert client.delete("/mcp").status_code == 401

            reg = client.post(
                "/auth/register",
                json={"email": "mcp_u1@example.com", "password": "StrongPassword123!"},
            )
            uid = reg.json()["user"]["id"]
            tok = reg.json()["access_token"]

            now_ts = int(datetime.now(timezone.utc).timestamp())
            bad_scope = jwt.encode(
                {"sub": uid, "scope": "admin", "exp": now_ts + 300},
                settings.jwt_secret_key,
                algorithm=settings.jwt_algorithm,
            )
            expired = jwt.encode(
                {"sub": uid, "scope": "user", "exp": now_ts - 10},
                settings.jwt_secret_key,
                algorithm=settings.jwt_algorithm,
            )
            ghost, _ = auth_svc.issue_access_token(uuid.uuid4(), scope="user")
            for bad_tok in (bad_scope, expired, ghost):
                assert (
                    client.post(
                        "/mcp",
                        json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
                        headers={"Authorization": f"Bearer {bad_tok}"},
                    ).status_code
                    == 401
                )

            # Initialize + notifications/initialized + SSE tools/list + DELETE
            sc, init_body, init_headers = _mcp_rpc(client, tok, "initialize", {})
            assert sc == 200
            assert "mcp-session-id" in {k.lower() for k in init_headers}
            assert init_body["result"]["serverInfo"]["name"] == "twiggy-genie-mcp"

            sc_notif, _, _ = _mcp_rpc(
                client, tok, "notifications/initialized", None, req_id=None
            )
            assert sc_notif == 202

            sc_list, list_body, _ = _mcp_rpc(
                client, tok, "tools/list", {}, accept="text/event-stream"
            )
            assert sc_list == 200
            tools = list_body["result"]["tools"]
            assert {t["name"] for t in tools} == EXPECTED_TOOLS
            for t in tools:
                assert "user_id" not in t["inputSchema"].get("properties", {})

            # Reject model-supplied user_id spoofing & unknown tool
            _, spoof_body, _ = _mcp_rpc(
                client,
                tok,
                "tools/call",
                {"name": "view_cart", "arguments": {"user_id": str(uuid.uuid4())}},
            )
            assert spoof_body["result"]["isError"] is True
            assert spoof_body["result"]["structuredContent"]["error"]["code"] == "INVALID_ARGUMENTS"

            _, unk_body, _ = _mcp_rpc(
                client,
                tok,
                "tools/call",
                {"name": "drop_database", "arguments": {}},
            )
            assert unk_body["result"]["isError"] is True
            assert unk_body["result"]["structuredContent"]["error"]["code"] == "UNKNOWN_TOOL"

            assert client.delete("/mcp", headers={"Authorization": f"Bearer {tok}"}).status_code == 204

            # Streamable HTTP session lifecycle: valid Mcp-Session-Id, cross-user rejection, and termination
            mcp_sid = init_headers.get("Mcp-Session-Id") or init_headers.get("mcp-session-id")
            assert mcp_sid is not None

            # Stateless call without Mcp-Session-Id succeeds and does not mint a bogus session header
            assert "mcp-session-id" not in {k.lower() for k in list_body}
            stateless_resp = client.post(
                "/mcp",
                headers={"Authorization": f"Bearer {tok}"},
                json={"jsonrpc": "2.0", "id": "stateless-1", "method": "ping", "params": {}},
            )
            assert stateless_resp.status_code == 200
            assert "mcp-session-id" not in {k.lower() for k in stateless_resp.headers}

            # Unknown Mcp-Session-Id returns 404
            unknown_resp = client.post(
                "/mcp",
                headers={"Authorization": f"Bearer {tok}", "Mcp-Session-Id": "nonexistent-sid"},
                json={"jsonrpc": "2.0", "id": "bad-sid", "method": "ping", "params": {}},
            )
            assert unknown_resp.status_code == 404

            # Cross-user Mcp-Session-Id returns 404 (strict user isolation)
            other_user = AuthService().signup(
                db,
                SignupRequest(
                    email=f"mcp_other_{uuid.uuid4().hex[:8]}@example.com",
                    password="StrongPassword123!",
                ),
            )
            db.commit()
            cross_resp = client.post(
                "/mcp",
                headers={"Authorization": f"Bearer {other_user.access_token}", "Mcp-Session-Id": mcp_sid},
                json={"jsonrpc": "2.0", "id": "cross-sid", "method": "ping", "params": {}},
            )
            assert cross_resp.status_code == 404

            # Valid Mcp-Session-Id succeeds, then DELETE terminates it -> subsequent use returns 404
            ok_sid_resp = client.post(
                "/mcp",
                headers={"Authorization": f"Bearer {tok}", "Mcp-Session-Id": mcp_sid},
                json={"jsonrpc": "2.0", "id": "ok-sid", "method": "ping", "params": {}},
            )
            assert ok_sid_resp.status_code == 200
            assert client.delete(
                "/mcp",
                headers={"Authorization": f"Bearer {tok}", "Mcp-Session-Id": mcp_sid},
            ).status_code == 204
            after_delete_resp = client.post(
                "/mcp",
                headers={"Authorization": f"Bearer {tok}", "Mcp-Session-Id": mcp_sid},
                json={"jsonrpc": "2.0", "id": "after-del", "method": "ping", "params": {}},
            )
            assert after_delete_resp.status_code == 404


def test_mcp_eval_token_full_8_tool_workflow_and_guardrails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ENABLE_EVAL_ENDPOINTS", "true")
    get_settings.cache_clear()
    try:
        with _isolated_mcp_schema(engine) as db:
            _seed_mcp_catalog(db)
            with _client_with_isolated_db(db) as client:
                eval_resp = client.post(
                    "/api/eval/token",
                    json={
                        "diet": "veg",
                        "allergens": ["dairy"],
                        "city": "Bengaluru",
                        "budget": 200,
                    },
                )
                assert eval_resp.status_code == 200
                eval_tok = eval_resp.json()["token"]

                # 1. search_restaurants (eval city-center fallback enables max_eta)
                _, s_res, _ = _mcp_rpc(
                    client,
                    eval_tok,
                    "tools/call",
                    {
                        "name": "search_restaurants",
                        "arguments": {"city": "Bengaluru", "max_eta": 30},
                    },
                )
                assert s_res["result"]["isError"] is False
                assert [r["id"] for r in s_res["result"]["structuredContent"]["restaurants"]] == ["R001"]

                # 2. get_menu (excludes dairy D0002)
                _, m_res, _ = _mcp_rpc(
                    client,
                    eval_tok,
                    "tools/call",
                    {"name": "get_menu", "arguments": {"restaurant_id": "R001"}},
                )
                assert m_res["result"]["isError"] is False
                assert [d["id"] for d in m_res["result"]["structuredContent"]["dishes"]] == ["D0001", "D0003"]

                # Closed restaurant dish rejected
                _, closed_res, _ = _mcp_rpc(
                    client,
                    eval_tok,
                    "tools/call",
                    {"name": "add_to_cart", "arguments": {"dish_id": "D0004", "quantity": 1}},
                )
                assert closed_res["result"]["isError"] is True
                assert closed_res["result"]["structuredContent"]["error"]["code"] == "RESTAURANT_CLOSED"

                # 3. add_to_cart (D0001)
                _, add_res, _ = _mcp_rpc(
                    client,
                    eval_tok,
                    "tools/call",
                    {"name": "add_to_cart", "arguments": {"dish_id": "D0001", "quantity": 1}},
                )
                assert add_res["result"]["isError"] is False
                assert add_res["result"]["structuredContent"]["total_paise"] == 15000

                # 4. view_cart
                _, view_res, _ = _mcp_rpc(
                    client,
                    eval_tok,
                    "tools/call",
                    {"name": "view_cart", "arguments": {}},
                )
                assert view_res["result"]["structuredContent"]["items"][0]["dish_id"] == "D0001"

                # 5. preview_order (eval city-center fallback resolves Bengaluru coords)
                _, prev_res, _ = _mcp_rpc(
                    client,
                    eval_tok,
                    "tools/call",
                    {"name": "preview_order", "arguments": {}},
                )
                assert prev_res["result"]["isError"] is False
                conf_token = prev_res["result"]["structuredContent"]["confirmation_token"]

                # 6. place_order
                _, place_res, _ = _mcp_rpc(
                    client,
                    eval_tok,
                    "tools/call",
                    {
                        "name": "place_order",
                        "arguments": {
                            "confirmation_token": conf_token,
                            "idempotency_key": "mcp-eval-1",
                        },
                    },
                )
                assert place_res["result"]["isError"] is False
                order_id = place_res["result"]["structuredContent"]["id"]

                # 7. track_order
                _, track_res, _ = _mcp_rpc(
                    client,
                    eval_tok,
                    "tools/call",
                    {"name": "track_order", "arguments": {"order_id": order_id}},
                )
                assert track_res["result"]["structuredContent"]["status"] == "PLACED"

                # 8. cancel_order
                _, cancel_res, _ = _mcp_rpc(
                    client,
                    eval_tok,
                    "tools/call",
                    {"name": "cancel_order", "arguments": {"order_id": order_id}},
                )
                assert cancel_res["result"]["structuredContent"]["cancelled"] is True
                assert cancel_res["result"]["structuredContent"]["status"] == "CANCELLED"
    finally:
        get_settings.cache_clear()


def test_mcp_session_restrictions_high_value_and_cross_user_isolation() -> None:
    sess_svc = ConversationSessionService()
    with _isolated_mcp_schema(engine) as db:
        _seed_mcp_catalog(db)
        with _client_with_isolated_db(db) as client:
            r1 = client.post(
                "/auth/register",
                json={
                    "email": "mcp_s1@example.com",
                    "password": "StrongPassword123!",
                    "profile": {
                        "diet": "veg",
                        "default_city": "Bengaluru",
                        "default_lat": 12.9800,
                        "default_lng": 77.6000,
                        "default_address": "12 MG Road",
                    },
                },
            )
            r2 = client.post(
                "/auth/register",
                json={"email": "mcp_s2@example.com", "password": "StrongPassword123!"},
            )
            u1_id = uuid.UUID(r1.json()["user"]["id"])
            t1 = r1.json()["access_token"]
            t2 = r2.json()["access_token"]

            with db.begin():
                s1 = sess_svc.create_session(
                    db,
                    u1_id,
                    initial_restrictions=SessionRestrictionUpdate(effective_diet=DietType.JAIN),
                )

            # Session tightens add_to_cart to jain (D0002 rejected)
            _, alg_err, _ = _mcp_rpc(
                client,
                t1,
                "tools/call",
                {
                    "name": "add_to_cart",
                    "arguments": {"dish_id": "D0002", "quantity": 1, "session_id": str(s1.id)},
                },
            )
            assert alg_err["result"]["isError"] is True
            assert alg_err["result"]["structuredContent"]["error"]["code"] == "DIET_VIOLATION"

            # Foreign user cannot use u1's session_id
            _, foreign_sess, _ = _mcp_rpc(
                client,
                t2,
                "tools/call",
                {
                    "name": "add_to_cart",
                    "arguments": {"dish_id": "D0001", "quantity": 1, "session_id": str(s1.id)},
                },
            )
            assert foreign_sess["result"]["isError"] is True
            assert foreign_sess["result"]["structuredContent"]["error"]["code"] == "SESSION_NOT_FOUND"

            # High-value order (> ₹2,000) via MCP requires persisted ack
            _mcp_rpc(
                client,
                t1,
                "tools/call",
                {"name": "add_to_cart", "arguments": {"dish_id": "D0003", "quantity": 1}},
            )
            _, prev_hv, _ = _mcp_rpc(
                client, t1, "tools/call", {"name": "preview_order", "arguments": {}}
            )
            hv_tok = prev_hv["result"]["structuredContent"]["confirmation_token"]

            _, no_ack_place, _ = _mcp_rpc(
                client,
                t1,
                "tools/call",
                {
                    "name": "place_order",
                    "arguments": {"confirmation_token": hv_tok, "high_value_acknowledged": False},
                },
            )
            assert no_ack_place["result"]["isError"] is True
            assert no_ack_place["result"]["structuredContent"]["error"]["code"] == "HIGH_VALUE_ACK_REQUIRED"

            assert (
                client.post(
                    f"/api/v1/order-confirmations/{hv_tok}/acknowledge-high-value",
                    headers={"Authorization": f"Bearer {t1}"},
                ).status_code
                == 200
            )
            _, acked_place, _ = _mcp_rpc(
                client,
                t1,
                "tools/call",
                {"name": "place_order", "arguments": {"confirmation_token": hv_tok}},
            )
            assert acked_place["result"]["isError"] is False
            hv_order_id = acked_place["result"]["structuredContent"]["id"]

            # User 2 cannot track User 1's order
            _, foreign_track, _ = _mcp_rpc(
                client,
                t2,
                "tools/call",
                {"name": "track_order", "arguments": {"order_id": hv_order_id}},
            )
            assert foreign_track["result"]["isError"] is True
            assert foreign_track["result"]["structuredContent"]["error"]["code"] == "ORDER_NOT_FOUND"
