"""Isolated PostgreSQL integration and concurrency tests for OrderService."""

from __future__ import annotations

import threading
import uuid
from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.db.enums import OrderStatus
from app.db.models import (
    Base,
    Cart,
    ConversationSession,
    Dish,
    Order,
    OrderConfirmation,
    OrderItem,
    Restaurant,
    User,
    UserProfile,
)
from app.db.session import engine
from app.schemas.order import PlaceOrderRequest
from app.services.cart_service import CartService
from app.services.exceptions import (
    ConflictError,
    NotFoundError,
    RestrictionViolationError,
)
from app.services.order_confirmation_service import OrderConfirmationService
from app.services.order_service import OrderService

ALLOWED_TEST_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
REQUIRED_TEST_DATABASE = "twiggy_genie_test"


@contextmanager
def _isolated_order_schema(
    target_engine: Engine,
) -> Generator[tuple[str, Session], None, None]:
    if target_engine.url.host not in ALLOWED_TEST_HOSTS:
        raise RuntimeError(f"Refusing non-local host: {target_engine.url.host!r}")
    schema_name = f"test_ord_{uuid.uuid4().hex[:12]}"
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


def _seed_order_data(db: Session) -> dict[str, uuid.UUID]:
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

    d1 = Dish(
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
    )
    d2 = Dish(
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
    )
    d_hv = Dish(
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
    )
    db.add_all([d1, d2, d_hv])

    u1 = User(email="ord1@example.com", password_hash="h1")
    u2 = User(email="ord2@example.com", password_hash="h2")
    db.add_all([u1, u2])
    db.flush()

    db.add_all(
        [
            UserProfile(
                user_id=u1.id,
                diet="veg",
                allergens=[],
                default_city="Bengaluru",
                default_lat=12.9800,
                default_lng=77.6000,
                default_address="12 MG Road, Bengaluru",
            ),
            UserProfile(
                user_id=u2.id,
                diet="veg",
                allergens=[],
                default_city="Bengaluru",
                default_lat=12.9800,
                default_lng=77.6000,
                default_address="99 Indiranagar, Bengaluru",
            ),
        ]
    )
    db.commit()
    return {"u1": u1.id, "u2": u2.id}


def test_place_order_happy_path_and_cart_cleared() -> None:
    cart_svc = CartService()
    prev_svc = OrderConfirmationService()
    ord_svc = OrderService()
    t0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    t_place = t0 + timedelta(seconds=30)

    with _isolated_order_schema(engine) as (_, db):
        ids = _seed_order_data(db)
        u1 = ids["u1"]

        cart_svc.add_to_cart(db, u1, "D0001", 2)
        cart_svc.add_to_cart(db, u1, "D0002", 1)
        db.commit()

        prev = prev_svc.preview_order(db, u1, now=t0)
        db.commit()

        order = ord_svc.place_order(
            db,
            u1,
            PlaceOrderRequest(confirmation_token=prev.confirmation_token),
            now=t_place,
        )
        db.commit()

        assert order.id.startswith("ORD-")
        assert order.status == OrderStatus.PLACED
        assert order.total_paise == 55000
        assert order.eta_minutes == prev.eta.eta_minutes
        assert order.prep_minutes == prev.eta.prep_minutes
        assert order.delivery_address == "12 MG Road, Bengaluru"
        assert [i.dish_id for i in order.items] == ["D0001", "D0002"]

        # Confirmation consumed & cart cleared with incremented version
        conf = db.scalar(
            select(OrderConfirmation).where(
                OrderConfirmation.confirmation_token == prev.confirmation_token
            )
        )
        assert conf is not None and conf.used_at == t_place

        cart = db.scalar(select(Cart).where(Cart.user_id == u1))
        assert cart is not None
        assert cart.restaurant_id is None
        assert cart.version == prev.cart_version + 1
        assert cart_svc.view_cart(db, u1).items == []


def test_place_order_stale_confirmation_and_guardrails() -> None:
    cart_svc = CartService()
    prev_svc = OrderConfirmationService()
    ord_svc = OrderService()
    t0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)

    with _isolated_order_schema(engine) as (_, db):
        ids = _seed_order_data(db)
        u1 = ids["u1"]

        cart_svc.add_to_cart(db, u1, "D0002", 1)
        db.commit()

        # 1. Expired confirmation
        prev_exp = prev_svc.preview_order(db, u1, now=t0)
        db.commit()
        with pytest.raises(ConflictError) as exp_exc:
            ord_svc.place_order(
                db,
                u1,
                PlaceOrderRequest(confirmation_token=prev_exp.confirmation_token),
                now=t0 + timedelta(minutes=6),
            )
        assert exp_exc.value.code == "CONFIRMATION_EXPIRED"
        db.rollback()

        # 2. Cart mutated after preview -> STALE_CONFIRMATION
        prev_cart = prev_svc.preview_order(db, u1, now=t0)
        cart_svc.add_to_cart(db, u1, "D0001", 1)
        db.commit()
        with pytest.raises(ConflictError) as stale_cart:
            ord_svc.place_order(
                db,
                u1,
                PlaceOrderRequest(confirmation_token=prev_cart.confirmation_token),
                now=t0 + timedelta(seconds=5),
            )
        assert stale_cart.value.code == "STALE_CONFIRMATION"
        db.rollback()

        # 3. Dish price changed after preview -> STALE_CONFIRMATION
        prev_price = prev_svc.preview_order(db, u1, now=t0)
        d1 = db.get(Dish, "D0001")
        assert d1 is not None
        d1.price_paise = 16000
        db.commit()
        with pytest.raises(ConflictError) as stale_price:
            ord_svc.place_order(
                db,
                u1,
                PlaceOrderRequest(confirmation_token=prev_price.confirmation_token),
                now=t0 + timedelta(seconds=5),
            )
        assert stale_price.value.code == "STALE_CONFIRMATION"
        db.rollback()

        # 4. Closed restaurant -> RESTAURANT_CLOSED
        prev_closed = prev_svc.preview_order(db, u1, now=t0)
        r1 = db.get(Restaurant, "R001")
        assert r1 is not None
        r1.is_open = False
        db.commit()
        with pytest.raises(RestrictionViolationError) as closed_exc:
            ord_svc.place_order(
                db,
                u1,
                PlaceOrderRequest(confirmation_token=prev_closed.confirmation_token),
                now=t0 + timedelta(seconds=5),
            )
        assert closed_exc.value.code == "RESTAURANT_CLOSED"
        db.rollback()
        r1.is_open = True
        db.commit()

        # 5. Profile version/diet change -> STALE_CONFIRMATION
        prev_prof = prev_svc.preview_order(db, u1, now=t0)
        prof = db.get(UserProfile, u1)
        assert prof is not None
        prof.diet = "jain"
        prof.version += 1
        db.commit()
        with pytest.raises(ConflictError) as stale_prof:
            ord_svc.place_order(
                db,
                u1,
                PlaceOrderRequest(confirmation_token=prev_prof.confirmation_token),
                now=t0 + timedelta(seconds=5),
            )
        assert stale_prof.value.code == "STALE_CONFIRMATION"
        db.rollback()
        prof.diet = "veg"
        db.commit()

        # 6. Session expired -> STALE_CONFIRMATION
        sess = ConversationSession(
            user_id=u1,
            effective_diet="veg",
            extra_allergens=[],
            expires_at=t0 + timedelta(minutes=2),
        )
        db.add(sess)
        db.commit()
        prev_sess = prev_svc.preview_order(db, u1, session_id=sess.id, now=t0)
        db.commit()
        with pytest.raises(ConflictError) as stale_sess:
            ord_svc.place_order(
                db,
                u1,
                PlaceOrderRequest(confirmation_token=prev_sess.confirmation_token),
                now=t0 + timedelta(minutes=3),
            )
        assert stale_sess.value.code == "STALE_CONFIRMATION"


def test_immutable_eta_and_prep_snapshot_preserved() -> None:
    cart_svc = CartService()
    prev_svc = OrderConfirmationService()
    ord_svc = OrderService()
    t0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)

    with _isolated_order_schema(engine) as (_, db):
        ids = _seed_order_data(db)
        u1 = ids["u1"]
        cart_svc.add_to_cart(db, u1, "D0001", 1)
        db.commit()

        prev = prev_svc.preview_order(db, u1, now=t0)
        db.commit()

        # Mutate restaurant coordinates and dish prep_minutes (NOT price) after preview
        r1 = db.get(Restaurant, "R001")
        d1 = db.get(Dish, "D0001")
        assert r1 is not None and d1 is not None
        r1.lat = 13.5000
        r1.lng = 78.5000
        d1.prep_minutes = 55
        db.commit()

        order = ord_svc.place_order(
            db,
            u1,
            PlaceOrderRequest(confirmation_token=prev.confirmation_token),
            now=t0 + timedelta(seconds=10),
        )
        db.commit()

        assert order.eta_minutes == prev.eta.eta_minutes
        assert order.prep_minutes == prev.eta.prep_minutes


def test_high_value_requires_persisted_acknowledgement() -> None:
    cart_svc = CartService()
    prev_svc = OrderConfirmationService()
    ord_svc = OrderService()
    t0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)

    assert "high_value_acknowledged" not in PlaceOrderRequest.model_fields

    with _isolated_order_schema(engine) as (_, db):
        ids = _seed_order_data(db)
        u1 = ids["u1"]
        cart_svc.add_to_cart(db, u1, "D0003", 1)  # 200,001 paise
        db.commit()

        prev = prev_svc.preview_order(db, u1, now=t0)
        db.commit()

        # No persisted ack -> HIGH_VALUE_ACK_REQUIRED
        with pytest.raises(RestrictionViolationError) as hv_exc:
            ord_svc.place_order(
                db,
                u1,
                PlaceOrderRequest(confirmation_token=prev.confirmation_token),
                now=t0 + timedelta(seconds=10),
            )
        assert hv_exc.value.code == "HIGH_VALUE_ACK_REQUIRED"
        db.rollback()
        assert db.scalar(select(func.count()).select_from(Order)) == 0

        # Persisted server-side acknowledgement succeeds
        prev_svc.acknowledge_high_value(db, u1, prev.confirmation_token, now=t0 + timedelta(seconds=15))
        db.commit()
        order = ord_svc.place_order(
            db,
            u1,
            PlaceOrderRequest(confirmation_token=prev.confirmation_token),
            now=t0 + timedelta(seconds=20),
        )
        assert order.total_paise == 200001


def test_place_order_guardrail_rejections_preserve_cart_and_confirmation() -> None:
    cart_svc = CartService()
    prev_svc = OrderConfirmationService()
    ord_svc = OrderService()
    t0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)

    with _isolated_order_schema(engine) as (_, db):
        ids = _seed_order_data(db)
        u1 = ids["u1"]

        # 1. Diet violation at placement (dish reclassified to nonveg after preview)
        cart_svc.add_to_cart(db, u1, "D0001", 1)
        db.commit()
        prev_diet = prev_svc.preview_order(db, u1, now=t0)
        d1 = db.get(Dish, "D0001")
        assert d1 is not None
        d1.veg_type = "nonveg"
        db.commit()

        with pytest.raises(RestrictionViolationError) as diet_exc:
            ord_svc.place_order(
                db,
                u1,
                PlaceOrderRequest(confirmation_token=prev_diet.confirmation_token),
                now=t0 + timedelta(seconds=5),
            )
        assert diet_exc.value.code == "DIET_VIOLATION"
        db.rollback()
        assert db.scalar(select(func.count()).select_from(Order)) == 0
        conf_diet = db.scalar(
            select(OrderConfirmation).where(
                OrderConfirmation.confirmation_token == prev_diet.confirmation_token
            )
        )
        assert conf_diet is not None and conf_diet.used_at is None
        assert len(cart_svc.view_cart(db, u1).items) == 1
        d1.veg_type = "veg"
        db.commit()

        # 2. Allergen violation at placement (dish gains restricted allergen after preview)
        prof = db.get(UserProfile, u1)
        assert prof is not None
        prof.allergens = ["peanut"]
        db.commit()
        prev_alg = prev_svc.preview_order(db, u1, now=t0)
        d1.allergens = ["peanut"]
        db.commit()

        with pytest.raises(RestrictionViolationError) as alg_exc:
            ord_svc.place_order(
                db,
                u1,
                PlaceOrderRequest(confirmation_token=prev_alg.confirmation_token),
                now=t0 + timedelta(seconds=5),
            )
        assert alg_exc.value.code == "ALLERGEN_VIOLATION"
        db.rollback()
        assert db.scalar(select(func.count()).select_from(Order)) == 0
        conf_alg = db.scalar(
            select(OrderConfirmation).where(
                OrderConfirmation.confirmation_token == prev_alg.confirmation_token
            )
        )
        assert conf_alg is not None and conf_alg.used_at is None
        assert len(cart_svc.view_cart(db, u1).items) == 1
        d1.allergens = []
        prof.allergens = []
        db.commit()

        # 3. Budget violation at placement (budget tightened without version bump -> guardrail rejects)
        prof.default_budget_paise = 20000
        db.commit()
        prev_budget = prev_svc.preview_order(db, u1, now=t0)
        prof.default_budget_paise = 10000
        db.commit()

        with pytest.raises(RestrictionViolationError) as budget_exc:
            ord_svc.place_order(
                db,
                u1,
                PlaceOrderRequest(confirmation_token=prev_budget.confirmation_token),
                now=t0 + timedelta(seconds=5),
            )
        assert budget_exc.value.code == "BUDGET_EXCEEDED"
        db.rollback()
        assert db.scalar(select(func.count()).select_from(Order)) == 0
        conf_budget = db.scalar(
            select(OrderConfirmation).where(
                OrderConfirmation.confirmation_token == prev_budget.confirmation_token
            )
        )
        assert conf_budget is not None and conf_budget.used_at is None
        assert len(cart_svc.view_cart(db, u1).items) == 1


def test_restaurant_rename_after_placement_preserves_snapshot_name() -> None:
    cart_svc = CartService()
    prev_svc = OrderConfirmationService()
    ord_svc = OrderService()
    t0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)

    with _isolated_order_schema(engine) as (_, db):
        ids = _seed_order_data(db)
        u1 = ids["u1"]
        cart_svc.add_to_cart(db, u1, "D0001", 1)
        db.commit()

        prev = prev_svc.preview_order(db, u1, now=t0)
        placed = ord_svc.place_order(
            db,
            u1,
            PlaceOrderRequest(
                confirmation_token=prev.confirmation_token,
                idempotency_key="rename-check-1",
            ),
            now=t0 + timedelta(seconds=5),
        )
        db.commit()
        assert placed.restaurant_name == "Green Leaf"

        r1 = db.get(Restaurant, "R001")
        assert r1 is not None
        r1.name = "Renamed Kitchen"
        db.commit()

        tracked = ord_svc.track_order(db, u1, placed.id, now=t0 + timedelta(minutes=2))
        assert tracked.restaurant_name == "Green Leaf"

        idempotent_retry = ord_svc.place_order(
            db,
            u1,
            PlaceOrderRequest(
                confirmation_token=prev.confirmation_token,
                idempotency_key="rename-check-1",
            ),
            now=t0 + timedelta(minutes=2),
        )
        assert idempotent_retry.restaurant_name == "Green Leaf"


def test_concurrent_same_token_placement_creates_single_order() -> None:
    cart_svc = CartService()
    prev_svc = OrderConfirmationService()
    ord_svc = OrderService()
    t0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)

    with _isolated_order_schema(engine) as (schema_name, db):
        ids = _seed_order_data(db)
        u1 = ids["u1"]
        cart_svc.add_to_cart(db, u1, "D0001", 1)
        db.commit()
        prev = prev_svc.preview_order(db, u1, now=t0)
        db.commit()

        barrier = threading.Barrier(2)

        def worker() -> str:
            with engine.connect() as conn:
                conn.execute(text(f'SET search_path TO "{schema_name}"'))
                conn.commit()
                with Session(bind=conn) as thread_db:
                    barrier.wait(timeout=5)
                    try:
                        with thread_db.begin():
                            out = ord_svc.place_order(
                                thread_db,
                                u1,
                                PlaceOrderRequest(confirmation_token=prev.confirmation_token),
                                now=t0 + timedelta(seconds=5),
                            )
                        return f"ok:{out.id}"
                    except ConflictError as exc:
                        return exc.code

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(worker)
            f2 = pool.submit(worker)
            outcomes = sorted([f1.result(timeout=10), f2.result(timeout=10)])

        assert outcomes[0] == "CONFIRMATION_ALREADY_USED"
        assert outcomes[1].startswith("ok:ORD-")
        order_count = db.scalar(select(func.count()).select_from(Order))
        assert order_count == 1


def test_concurrent_idempotency_same_and_different_tokens_and_cross_user() -> None:
    cart_svc = CartService()
    prev_svc = OrderConfirmationService()
    ord_svc = OrderService()
    t0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)

    with _isolated_order_schema(engine) as (schema_name, db):
        ids = _seed_order_data(db)
        u1, u2 = ids["u1"], ids["u2"]

        cart_svc.add_to_cart(db, u1, "D0001", 1)
        cart_svc.add_to_cart(db, u2, "D0001", 1)
        db.commit()

        p_u1_a = prev_svc.preview_order(db, u1, now=t0)
        p_u1_b = prev_svc.preview_order(db, u1, now=t0)
        p_u2 = prev_svc.preview_order(db, u2, now=t0)
        db.commit()

        # 1. Same token + same idempotency_key -> both return same Order.id
        barrier1 = threading.Barrier(2)

        def same_key_worker() -> str:
            with engine.connect() as conn:
                conn.execute(text(f'SET search_path TO "{schema_name}"'))
                conn.commit()
                with Session(bind=conn) as thread_db:
                    barrier1.wait(timeout=5)
                    with thread_db.begin():
                        out = ord_svc.place_order(
                            thread_db,
                            u1,
                            PlaceOrderRequest(
                                confirmation_token=p_u1_a.confirmation_token,
                                idempotency_key="shared-key-1",
                            ),
                            now=t0 + timedelta(seconds=5),
                        )
                        return out.id

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(same_key_worker)
            f2 = pool.submit(same_key_worker)
            id1 = f1.result(timeout=10)
            id2 = f2.result(timeout=10)
        assert id1 == id2

        # 2. Concurrent different tokens + same user's idempotency_key -> IDEMPOTENCY_KEY_CONFLICT cleanly
        cart_svc.add_to_cart(db, u1, "D0001", 1)
        db.commit()
        p_u1_b_fresh = prev_svc.preview_order(db, u1, now=t0)
        p_u1_c = prev_svc.preview_order(db, u1, now=t0)
        db.commit()

        barrier2 = threading.Barrier(2)

        def diff_token_worker(token: str) -> str:
            with engine.connect() as conn:
                conn.execute(text(f'SET search_path TO "{schema_name}"'))
                conn.commit()
                with Session(bind=conn) as thread_db:
                    barrier2.wait(timeout=5)
                    try:
                        with thread_db.begin():
                            out = ord_svc.place_order(
                                thread_db,
                                u1,
                                PlaceOrderRequest(
                                    confirmation_token=token,
                                    idempotency_key="shared-key-2",
                                ),
                                now=t0 + timedelta(seconds=10),
                            )
                        return f"ok:{out.id}"
                    except ConflictError as exc:
                        return exc.code

        with ThreadPoolExecutor(max_workers=2) as pool:
            fc1 = pool.submit(diff_token_worker, p_u1_b_fresh.confirmation_token)
            fc2 = pool.submit(diff_token_worker, p_u1_c.confirmation_token)
            diff_outcomes = sorted([fc1.result(timeout=10), fc2.result(timeout=10)])
        assert diff_outcomes[0] == "IDEMPOTENCY_KEY_CONFLICT"
        assert diff_outcomes[1].startswith("ok:ORD-")

        # 3. Cross-user isolation: u2 using identical raw "shared-key-1" succeeds independently
        u2_order = ord_svc.place_order(
            db,
            u2,
            PlaceOrderRequest(
                confirmation_token=p_u2.confirmation_token,
                idempotency_key="shared-key-1",
            ),
            now=t0 + timedelta(seconds=10),
        )
        db.commit()
        assert u2_order.id != id1


def test_tracking_simulator_monotonicity_and_closed_restaurant() -> None:
    cart_svc = CartService()
    prev_svc = OrderConfirmationService()
    ord_svc = OrderService()
    t0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)

    with _isolated_order_schema(engine) as (_, db):
        ids = _seed_order_data(db)
        u1, u2 = ids["u1"], ids["u2"]
        cart_svc.add_to_cart(db, u1, "D0001", 1)
        db.commit()

        prev = prev_svc.preview_order(db, u1, now=t0)
        order = ord_svc.place_order(
            db,
            u1,
            PlaceOrderRequest(confirmation_token=prev.confirmation_token),
            now=t0,
        )
        db.commit()

        # Close restaurant after placement -> tracking still works
        r1 = db.get(Restaurant, "R001")
        assert r1 is not None
        r1.is_open = False
        db.commit()

        assert ord_svc.track_order(db, u1, order.id, now=t0 + timedelta(seconds=30)).status == OrderStatus.PLACED
        assert ord_svc.track_order(db, u1, order.id, now=t0 + timedelta(minutes=1)).status == OrderStatus.ACCEPTED
        assert ord_svc.track_order(db, u1, order.id, now=t0 + timedelta(minutes=3)).status == OrderStatus.PREPARING
        assert (
            ord_svc.track_order(
                db, u1, order.id, now=t0 + timedelta(minutes=order.prep_minutes)
            ).status
            == OrderStatus.OUT_FOR_DELIVERY
        )
        # Monotonicity: querying with an earlier timestamp never regresses
        assert (
            ord_svc.track_order(db, u1, order.id, now=t0 + timedelta(minutes=2)).status
            == OrderStatus.OUT_FOR_DELIVERY
        )
        assert (
            ord_svc.track_order(
                db, u1, order.id, now=t0 + timedelta(minutes=order.eta_minutes)
            ).status
            == OrderStatus.DELIVERED
        )

        # Cross-user isolation
        with pytest.raises(NotFoundError) as foreign_exc:
            ord_svc.track_order(db, u2, order.id, now=t0)
        assert foreign_exc.value.code == "ORDER_NOT_FOUND"


def test_cancel_order_allowed_rejected_and_concurrent() -> None:
    cart_svc = CartService()
    prev_svc = OrderConfirmationService()
    ord_svc = OrderService()
    t0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)

    with _isolated_order_schema(engine) as (schema_name, db):
        ids = _seed_order_data(db)
        u1, u2 = ids["u1"], ids["u2"]

        # Order 1: cancel in PREPARING -> cancelled=True, refunded_paise=0, repeated cancel deterministic
        cart_svc.add_to_cart(db, u1, "D0001", 1)
        db.commit()
        p1 = prev_svc.preview_order(db, u1, now=t0)
        o1 = ord_svc.place_order(
            db, u1, PlaceOrderRequest(confirmation_token=p1.confirmation_token), now=t0
        )
        db.commit()

        c1 = ord_svc.cancel_order(db, u1, o1.id, now=t0 + timedelta(minutes=4))
        db.commit()
        assert c1.cancelled is True
        assert c1.status == OrderStatus.CANCELLED
        assert c1.refunded_paise == 0
        assert c1.simulated_order_total_paise == o1.total_paise

        c1_repeat = ord_svc.cancel_order(db, u1, o1.id, now=t0 + timedelta(minutes=5))
        assert c1_repeat.cancelled is True
        assert c1_repeat.status == OrderStatus.CANCELLED
        assert c1_repeat.refunded_paise == 0

        # Foreign user cannot cancel
        with pytest.raises(NotFoundError):
            ord_svc.cancel_order(db, u2, o1.id, now=t0 + timedelta(minutes=5))

        # Order 2: cancel in OUT_FOR_DELIVERY -> cancelled=False, status persisted cleanly
        cart_svc.add_to_cart(db, u1, "D0001", 1)
        db.commit()
        p2 = prev_svc.preview_order(db, u1, now=t0)
        o2 = ord_svc.place_order(
            db, u1, PlaceOrderRequest(confirmation_token=p2.confirmation_token), now=t0
        )
        db.commit()

        c2 = ord_svc.cancel_order(db, u1, o2.id, now=t0 + timedelta(minutes=o2.prep_minutes))
        db.commit()
        assert c2.cancelled is False
        assert c2.status == OrderStatus.OUT_FOR_DELIVERY
        assert c2.refunded_paise == 0
        assert ord_svc.track_order(db, u1, o2.id, now=t0 + timedelta(minutes=o2.prep_minutes)).status == OrderStatus.OUT_FOR_DELIVERY

        # Order 3: concurrent cancel_order vs track_order serializes cleanly
        cart_svc.add_to_cart(db, u1, "D0001", 1)
        db.commit()
        p3 = prev_svc.preview_order(db, u1, now=t0)
        o3 = ord_svc.place_order(
            db, u1, PlaceOrderRequest(confirmation_token=p3.confirmation_token), now=t0
        )
        db.commit()

        barrier = threading.Barrier(2)

        def run_cancel() -> OrderStatus:
            with engine.connect() as conn:
                conn.execute(text(f'SET search_path TO "{schema_name}"'))
                conn.commit()
                with Session(bind=conn) as thread_db:
                    barrier.wait(timeout=5)
                    with thread_db.begin():
                        return ord_svc.cancel_order(
                            thread_db, u1, o3.id, now=t0 + timedelta(minutes=2)
                        ).status

        def run_track() -> OrderStatus:
            with engine.connect() as conn:
                conn.execute(text(f'SET search_path TO "{schema_name}"'))
                conn.commit()
                with Session(bind=conn) as thread_db:
                    barrier.wait(timeout=5)
                    with thread_db.begin():
                        return ord_svc.track_order(
                            thread_db, u1, o3.id, now=t0 + timedelta(minutes=2)
                        ).status

        with ThreadPoolExecutor(max_workers=2) as pool:
            f_c = pool.submit(run_cancel)
            f_t = pool.submit(run_track)
            s_c = f_c.result(timeout=10)
            s_t = f_t.result(timeout=10)

        assert s_c == OrderStatus.CANCELLED
        assert s_t in (OrderStatus.ACCEPTED, OrderStatus.CANCELLED)
        assert ord_svc.track_order(db, u1, o3.id, now=t0 + timedelta(minutes=60)).status == OrderStatus.CANCELLED


def test_concurrent_list_orders_vs_track_order_no_deadlock() -> None:
    cart_svc = CartService()
    prev_svc = OrderConfirmationService()
    ord_svc = OrderService()
    t0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)

    with _isolated_order_schema(engine) as (schema_name, db):
        ids = _seed_order_data(db)
        u1 = ids["u1"]

        order_ids: list[str] = []
        for _ in range(2):
            cart_svc.add_to_cart(db, u1, "D0001", 1)
            db.commit()
            prev = prev_svc.preview_order(db, u1, now=t0)
            out = ord_svc.place_order(
                db, u1, PlaceOrderRequest(confirmation_token=prev.confirmation_token), now=t0
            )
            db.commit()
            order_ids.append(out.id)

        barrier = threading.Barrier(2)

        def run_list() -> int:
            with engine.connect() as conn:
                conn.execute(text(f'SET search_path TO "{schema_name}"'))
                conn.commit()
                with Session(bind=conn) as thread_db:
                    barrier.wait(timeout=5)
                    with thread_db.begin():
                        return ord_svc.list_orders(
                            thread_db, u1, now=t0 + timedelta(minutes=2)
                        ).total

        def run_track() -> OrderStatus:
            with engine.connect() as conn:
                conn.execute(text(f'SET search_path TO "{schema_name}"'))
                conn.commit()
                with Session(bind=conn) as thread_db:
                    barrier.wait(timeout=5)
                    with thread_db.begin():
                        return ord_svc.track_order(
                            thread_db, u1, order_ids[1], now=t0 + timedelta(minutes=2)
                        ).status

        with ThreadPoolExecutor(max_workers=2) as pool:
            f_l = pool.submit(run_list)
            f_t = pool.submit(run_track)
            total = f_l.result(timeout=10)
            status_tracked = f_t.result(timeout=10)

        assert total == 2
        assert status_tracked == OrderStatus.ACCEPTED
