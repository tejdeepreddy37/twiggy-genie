"""Isolated PostgreSQL and FastAPI integration tests for /api/v1 order endpoints."""

from __future__ import annotations

import uuid
from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.api.deps import get_db_tx
from app.config import get_settings
from app.db.enums import OrderStatus
from app.db.models import Base, Dish, Order, OrderConfirmation, Restaurant
from app.db.session import engine
from app.main import app

ALLOWED_TEST_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
REQUIRED_TEST_DATABASE = "twiggy_genie_test"


@contextmanager
def _isolated_orders_api_schema(
    target_engine: Engine,
) -> Generator[Session, None, None]:
    if target_engine.url.host not in ALLOWED_TEST_HOSTS:
        raise RuntimeError(f"Refusing non-local host: {target_engine.url.host!r}")
    schema_name = f"test_oapi_{uuid.uuid4().hex[:12]}"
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
        with db.begin():
            yield db

    previous_overrides = app.dependency_overrides.copy()
    app.dependency_overrides[get_db_tx] = _override_db_tx
    try:
        with TestClient(app) as client:
            yield client
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous_overrides)


def _seed_orders_catalog(db: Session) -> None:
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


def test_order_endpoints_require_user_auth_and_reject_eval_tokens(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ENABLE_EVAL_ENDPOINTS", "true")
    get_settings.cache_clear()
    try:
        with _isolated_orders_api_schema(engine) as db:
            _seed_orders_catalog(db)
            with _client_with_isolated_db(db) as client:
                eval_resp = client.post(
                    "/api/eval/token",
                    json={"diet": "veg", "city": "Bengaluru"},
                )
                assert eval_resp.status_code == 200
                eval_headers = {"Authorization": f"Bearer {eval_resp.json()['token']}"}

                endpoints: list[tuple[str, str, dict | None]] = [
                    ("POST", "/api/v1/orders/preview", {}),
                    ("POST", "/api/v1/order-confirmations/tok-123/acknowledge-high-value", None),
                    ("POST", "/api/v1/orders", {"confirmation_token": "tok-123"}),
                    ("GET", "/api/v1/orders", None),
                    ("GET", "/api/v1/orders/ORD-123", None),
                    ("POST", "/api/v1/orders/ORD-123/cancel", None),
                ]
                for method, path, body in endpoints:
                    kwargs = {"json": body} if body is not None else {}
                    assert client.request(method, path, **kwargs).status_code == 401
                    assert (
                        client.request(method, path, headers=eval_headers, **kwargs).status_code
                        == 401
                    )
    finally:
        get_settings.cache_clear()


def test_end_to_end_high_value_preview_ack_place_list_track_cancel() -> None:
    with _isolated_orders_api_schema(engine) as db:
        _seed_orders_catalog(db)
        with _client_with_isolated_db(db) as client:
            r1 = client.post(
                "/auth/register",
                json={
                    "email": "e2e_u1@example.com",
                    "password": "StrongPassword123!",
                    "profile": {
                        "diet": "veg",
                        "default_city": "Bengaluru",
                        "default_lat": 12.9800,
                        "default_lng": 77.6000,
                        "default_address": "12 MG Road, Bengaluru",
                    },
                },
            )
            r2 = client.post(
                "/auth/register",
                json={
                    "email": "e2e_u2@example.com",
                    "password": "StrongPassword123!",
                    "profile": {"diet": "veg", "default_city": "Bengaluru"},
                },
            )
            h1 = {"Authorization": f"Bearer {r1.json()['access_token']}"}
            h2 = {"Authorization": f"Bearer {r2.json()['access_token']}"}

            # Add high-value item (> ₹2,000)
            assert (
                client.post(
                    "/api/v1/cart/items",
                    json={"dish_id": "D0003", "quantity": 1},
                    headers=h1,
                ).status_code
                == 200
            )

            # Preview
            prev_resp = client.post("/api/v1/orders/preview", json={}, headers=h1)
            assert prev_resp.status_code == 200
            prev = prev_resp.json()
            assert prev["total_paise"] == 200001
            assert prev["requires_high_value_ack"] is True
            token = prev["confirmation_token"]

            # Placing without ack -> 422 HIGH_VALUE_ACK_REQUIRED
            no_ack = client.post(
                "/api/v1/orders",
                json={"confirmation_token": token, "idempotency_key": "e2e-k1"},
                headers=h1,
            )
            assert no_ack.status_code == 422
            assert no_ack.json()["code"] == "HIGH_VALUE_ACK_REQUIRED"

            # Foreign user cannot ack -> 404
            assert (
                client.post(
                    f"/api/v1/order-confirmations/{token}/acknowledge-high-value",
                    headers=h2,
                ).status_code
                == 404
            )

            # Owner acknowledges high value
            ack_resp = client.post(
                f"/api/v1/order-confirmations/{token}/acknowledge-high-value",
                headers=h1,
            )
            assert ack_resp.status_code == 200
            assert ack_resp.json()["acknowledged"] is True

            # Place order -> 201 Created
            place_resp = client.post(
                "/api/v1/orders",
                json={"confirmation_token": token, "idempotency_key": "e2e-k1"},
                headers=h1,
            )
            assert place_resp.status_code == 201
            order = place_resp.json()
            order_id = order["id"]
            assert order["status"] == "PLACED"
            assert order["total_paise"] == 200001

            # Idempotent retry with same token + key returns same order
            retry_resp = client.post(
                "/api/v1/orders",
                json={"confirmation_token": token, "idempotency_key": "e2e-k1"},
                headers=h1,
            )
            assert retry_resp.status_code == 201
            assert retry_resp.json()["id"] == order_id

            # List orders: User 1 sees 1, User 2 sees 0
            list1 = client.get("/api/v1/orders", headers=h1)
            assert list1.status_code == 200
            assert list1.json()["total"] == 1
            assert list1.json()["items"][0]["id"] == order_id

            list2 = client.get("/api/v1/orders", headers=h2)
            assert list2.status_code == 200
            assert list2.json()["total"] == 0

            # Track own order & cross-user isolation + unknown order
            track1 = client.get(f"/api/v1/orders/{order_id}", headers=h1)
            assert track1.status_code == 200
            assert track1.json()["id"] == order_id
            assert client.get(f"/api/v1/orders/{order_id}", headers=h2).status_code == 404
            assert client.get("/api/v1/orders/ORD-NONEXISTENT", headers=h1).status_code == 404

            # Cancel own order
            cancel1 = client.post(f"/api/v1/orders/{order_id}/cancel", headers=h1)
            assert cancel1.status_code == 200
            assert cancel1.json()["cancelled"] is True
            assert cancel1.json()["status"] == "CANCELLED"
            assert cancel1.json()["refunded_paise"] == 0

            # Track confirms CANCELLED
            assert client.get(f"/api/v1/orders/{order_id}", headers=h1).json()["status"] == "CANCELLED"


def test_order_api_validation_stale_guardrails_and_cancel_rejection() -> None:
    with _isolated_orders_api_schema(engine) as db:
        _seed_orders_catalog(db)
        with _client_with_isolated_db(db) as client:
            # User without coordinates cannot force city-center fallback
            r_no_coords = client.post(
                "/auth/register",
                json={
                    "email": "nocoords@example.com",
                    "password": "StrongPassword123!",
                    "profile": {"diet": "veg", "default_city": "Bengaluru"},
                },
            )
            h_nc = {"Authorization": f"Bearer {r_no_coords.json()['access_token']}"}
            client.post("/api/v1/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=h_nc)
            prev_nc = client.post(
                "/api/v1/orders/preview",
                json={"allow_city_center_fallback": True},
                headers=h_nc,
            )
            assert prev_nc.status_code == 422
            assert prev_nc.json()["code"] == "COORDINATES_REQUIRED"

            # User with coordinates and budget
            r_ok = client.post(
                "/auth/register",
                json={
                    "email": "ord_guard@example.com",
                    "password": "StrongPassword123!",
                    "profile": {
                        "diet": "veg",
                        "default_budget_paise": 20000,
                        "default_city": "Bengaluru",
                        "default_lat": 12.9800,
                        "default_lng": 77.6000,
                        "default_address": "Indiranagar",
                    },
                },
            )
            h_ok = {"Authorization": f"Bearer {r_ok.json()['access_token']}"}

            # Missing confirmation_token -> 422; unknown token -> 404
            assert client.post("/api/v1/orders", json={}, headers=h_ok).status_code == 422
            assert (
                client.post(
                    "/api/v1/orders",
                    json={"confirmation_token": "unknown-tok"},
                    headers=h_ok,
                ).status_code
                == 404
            )

            # Budget exceeded on preview -> 422
            client.post("/api/v1/cart/items", json={"dish_id": "D0002", "quantity": 1}, headers=h_ok)
            budget_prev = client.post("/api/v1/orders/preview", json={}, headers=h_ok)
            assert budget_prev.status_code == 422
            assert budget_prev.json()["code"] == "BUDGET_EXCEEDED"

            # Switch to D0001 (15,000 <= 20,000), preview, then mutate cart -> stale 409
            client.delete("/api/v1/cart", headers=h_ok)
            client.post("/api/v1/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=h_ok)
            prev1 = client.post("/api/v1/orders/preview", json={}, headers=h_ok).json()
            client.patch("/api/v1/cart/items/D0001", json={"quantity": 1}, headers=h_ok)  # noop
            # Add another dish or update qty to bump version -> stale
            client.patch("/api/v1/cart/items/D0001", json={"quantity": 2}, headers=h_ok)
            stale_place = client.post(
                "/api/v1/orders",
                json={"confirmation_token": prev1["confirmation_token"]},
                headers=h_ok,
            )
            assert stale_place.status_code == 409
            assert stale_place.json()["code"] == "STALE_CONFIRMATION"

            # Reset qty=1, preview, expire confirmation in DB -> 409 CONFIRMATION_EXPIRED
            client.patch("/api/v1/cart/items/D0001", json={"quantity": 1}, headers=h_ok)
            prev2 = client.post("/api/v1/orders/preview", json={}, headers=h_ok).json()
            with db.begin():
                conf_row = db.scalar(
                    select(OrderConfirmation).where(
                        OrderConfirmation.confirmation_token == prev2["confirmation_token"]
                    )
                )
                assert conf_row is not None
                conf_row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
            exp_place = client.post(
                "/api/v1/orders",
                json={"confirmation_token": prev2["confirmation_token"]},
                headers=h_ok,
            )
            assert exp_place.status_code == 409
            assert exp_place.json()["code"] == "CONFIRMATION_EXPIRED"

            # Fresh preview -> place -> reuse confirmation -> 409 CONFIRMATION_ALREADY_USED
            prev3 = client.post("/api/v1/orders/preview", json={}, headers=h_ok).json()
            placed = client.post(
                "/api/v1/orders",
                json={"confirmation_token": prev3["confirmation_token"]},
                headers=h_ok,
            )
            assert placed.status_code == 201
            order_id = placed.json()["id"]

            reused = client.post(
                "/api/v1/orders",
                json={"confirmation_token": prev3["confirmation_token"]},
                headers=h_ok,
            )
            assert reused.status_code == 409
            assert reused.json()["code"] == "CONFIRMATION_ALREADY_USED"

            # Advance order created_at in DB so simulator reaches OUT_FOR_DELIVERY -> cancel rejected
            with db.begin():
                ord_row = db.get(Order, order_id)
                assert ord_row is not None
                ord_row.created_at = datetime.now(timezone.utc) - timedelta(minutes=16)

            cancel_rej = client.post(f"/api/v1/orders/{order_id}/cancel", headers=h_ok)
            assert cancel_rej.status_code == 200
            assert cancel_rej.json()["cancelled"] is False
            assert cancel_rej.json()["status"] == OrderStatus.OUT_FOR_DELIVERY.value
