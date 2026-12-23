"""Isolated PostgreSQL integration and concurrency tests for OrderConfirmationService."""

from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.db.enums import DietType
from app.db.models import (
    Base,
    ConversationSession,
    Dish,
    OrderConfirmation,
    Restaurant,
    User,
    UserProfile,
)
from app.db.session import engine
from app.schemas.guardrail import EffectiveRestrictions
from app.schemas.order_confirmation import OrderPreviewRequest
from app.services.cart_service import CartService
from app.services.eta_service import EtaService
from app.services.exceptions import (
    ConflictError,
    NotFoundError,
    RestrictionViolationError,
    ValidationDomainError,
)
from app.services.order_confirmation_service import (
    CONFIRMATION_TTL,
    OrderConfirmationService,
)

ALLOWED_TEST_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
REQUIRED_TEST_DATABASE = "twiggy_genie_test"


@contextmanager
def _isolated_preview_schema(
    target_engine: Engine,
) -> Generator[tuple[str, Session], None, None]:
    if target_engine.url.host not in ALLOWED_TEST_HOSTS:
        raise RuntimeError(f"Refusing non-local host: {target_engine.url.host!r}")
    schema_name = f"test_prev_{uuid.uuid4().hex[:12]}"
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


def _seed_preview_data(db: Session) -> dict[str, uuid.UUID]:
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
        prep_minutes=22,
        rating=4.5,
    )
    d_exact_2000 = Dish(
        id="D0003",
        restaurant_id="R001",
        name="Party Thali",
        veg_type="veg",
        jain_friendly=True,
        spice_level=1,
        allergens=[],
        price_paise=200000,
        prep_minutes=25,
        rating=4.8,
    )
    d_over_2000 = Dish(
        id="D0004",
        restaurant_id="R001",
        name="Royal Feast",
        veg_type="veg",
        jain_friendly=True,
        spice_level=1,
        allergens=[],
        price_paise=200001,
        prep_minutes=30,
        rating=4.9,
    )
    db.add_all([d1, d2, d_exact_2000, d_over_2000])

    u1 = User(email="prev1@example.com", password_hash="h1")
    u2 = User(email="prev2@example.com", password_hash="h2")
    u_noprofile = User(email="noprof@example.com", password_hash="h3")
    db.add_all([u1, u2, u_noprofile])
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
            ),
        ]
    )
    db.commit()
    return {"u1": u1.id, "u2": u2.id, "u_noprofile": u_noprofile.id}


def test_valid_preview_eta_ttl_and_token_uniqueness() -> None:
    cart_svc = CartService()
    prev_svc = OrderConfirmationService()
    eta_svc = EtaService()
    fixed_now = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)

    with _isolated_preview_schema(engine) as (_, db):
        ids = _seed_preview_data(db)
        u1 = ids["u1"]

        cart_svc.add_to_cart(db, u1, "D0001", 2)
        cart_svc.add_to_cart(db, u1, "D0002", 1)
        db.commit()

        p1 = prev_svc.preview_order(db, u1, now=fixed_now)
        p2 = prev_svc.preview_order(db, u1, now=fixed_now)
        db.commit()

        assert p1.confirmation_token != p2.confirmation_token
        assert p1.cart_version == 3
        assert p1.profile_version == 1
        assert p1.session_id is None
        assert p1.session_version is None
        assert p1.effective_restrictions == EffectiveRestrictions(
            diet=DietType.VEG,
            allergens=(),
            max_budget_paise=None,
        )
        assert p1.total_paise == 2 * 15000 + 25000
        assert p1.requires_high_value_ack is False
        assert p1.expires_at == fixed_now + CONFIRMATION_TTL
        assert p1.delivery_address == "12 MG Road, Bengaluru"
        assert p1.restaurant.id == "R001"
        assert [i.dish_id for i in p1.items] == ["D0001", "D0002"]

        expected_eta = eta_svc.calculate_eta(
            rest_lat=12.9716,
            rest_lng=77.5946,
            del_lat=12.9800,
            del_lng=77.6000,
            prep_minutes_list=[15, 22],
        )
        assert p1.eta == expected_eta

        row = db.scalar(
            select(OrderConfirmation).where(
                OrderConfirmation.confirmation_token == p1.confirmation_token
            )
        )
        assert row is not None
        assert row.used_at is None
        assert row.high_value_ack_granted_at is None
        assert "canonical" in row.snapshot_payload
        assert "operational" in row.snapshot_payload
        assert row.snapshot_payload["operational"]["eta_minutes"] == expected_eta.eta_minutes


def test_preview_rejects_empty_cart_missing_user_profile_and_session_errors() -> None:
    cart_svc = CartService()
    prev_svc = OrderConfirmationService()
    fixed_now = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)

    with _isolated_preview_schema(engine) as (_, db):
        ids = _seed_preview_data(db)
        u1, u2, u_noprofile = ids["u1"], ids["u2"], ids["u_noprofile"]

        with pytest.raises(NotFoundError) as missing_u:
            prev_svc.preview_order(db, uuid.uuid4(), now=fixed_now)
        assert missing_u.value.code == "USER_NOT_FOUND"

        with pytest.raises(NotFoundError) as missing_p:
            prev_svc.preview_order(db, u_noprofile, now=fixed_now)
        assert missing_p.value.code == "PROFILE_NOT_FOUND"

        # Empty cart (both no cart row and empty cart row)
        with pytest.raises(ValidationDomainError) as empty_c:
            prev_svc.preview_order(db, u1, now=fixed_now)
        assert empty_c.value.code == "EMPTY_CART"

        cart_svc.view_cart(db, u1)
        with pytest.raises(ValidationDomainError) as empty_c2:
            prev_svc.preview_order(db, u1, now=fixed_now)
        assert empty_c2.value.code == "EMPTY_CART"

        # Foreign / missing / expired session
        cart_svc.add_to_cart(db, u1, "D0001", 1)
        u2_session = ConversationSession(
            user_id=u2,
            effective_diet="veg",
            extra_allergens=[],
            expires_at=fixed_now + timedelta(hours=1),
        )
        expired_u1_session = ConversationSession(
            user_id=u1,
            effective_diet="veg",
            extra_allergens=[],
            expires_at=fixed_now - timedelta(seconds=1),
        )
        db.add_all([u2_session, expired_u1_session])
        db.commit()

        with pytest.raises(NotFoundError) as foreign_s:
            prev_svc.preview_order(db, u1, session_id=u2_session.id, now=fixed_now)
        assert foreign_s.value.code == "SESSION_NOT_FOUND"

        with pytest.raises(ConflictError) as expired_s:
            prev_svc.preview_order(db, u1, session_id=expired_u1_session.id, now=fixed_now)
        assert expired_s.value.code == "SESSION_EXPIRED"


def test_preview_guardrails_closed_restaurant_and_session_binding() -> None:
    cart_svc = CartService()
    prev_svc = OrderConfirmationService()
    fixed_now = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)

    with _isolated_preview_schema(engine) as (_, db):
        ids = _seed_preview_data(db)
        u1 = ids["u1"]

        cart_svc.add_to_cart(db, u1, "D0002", 1)  # non-Jain, dairy, 25000 paise
        db.commit()

        # Closed restaurant
        r1 = db.get(Restaurant, "R001")
        assert r1 is not None
        r1.is_open = False
        db.commit()
        with pytest.raises(RestrictionViolationError) as closed_exc:
            prev_svc.preview_order(db, u1, now=fixed_now)
        assert closed_exc.value.code == "RESTAURANT_CLOSED"
        r1.is_open = True
        db.commit()

        # Diet tightening via session
        s_jain = ConversationSession(
            user_id=u1,
            effective_diet="jain",
            extra_allergens=[],
            expires_at=fixed_now + timedelta(hours=1),
        )
        db.add(s_jain)
        db.commit()
        with pytest.raises(RestrictionViolationError) as diet_exc:
            prev_svc.preview_order(db, u1, session_id=s_jain.id, now=fixed_now)
        assert diet_exc.value.code == "DIET_VIOLATION"

        # Allergen tightening via session
        s_dairy = ConversationSession(
            user_id=u1,
            effective_diet=None,
            extra_allergens=["dairy"],
            expires_at=fixed_now + timedelta(hours=1),
        )
        db.add(s_dairy)
        db.commit()
        with pytest.raises(RestrictionViolationError) as alg_exc:
            prev_svc.preview_order(db, u1, session_id=s_dairy.id, now=fixed_now)
        assert alg_exc.value.code == "ALLERGEN_VIOLATION"

        # Budget tightening via session
        s_budget = ConversationSession(
            user_id=u1,
            effective_diet=None,
            extra_allergens=[],
            max_budget_paise=20000,
            expires_at=fixed_now + timedelta(hours=1),
        )
        db.add(s_budget)
        db.commit()
        with pytest.raises(RestrictionViolationError) as budget_exc:
            prev_svc.preview_order(db, u1, session_id=s_budget.id, now=fixed_now)
        assert budget_exc.value.code == "BUDGET_EXCEEDED"

        # Valid session binding persists session_id, session_version, effective_restrictions
        s_ok = ConversationSession(
            user_id=u1,
            effective_diet="veg",
            extra_allergens=["peanut"],
            max_budget_paise=30000,
            version=4,
            expires_at=fixed_now + timedelta(hours=1),
        )
        db.add(s_ok)
        db.commit()
        ok_resp = prev_svc.preview_order(db, u1, session_id=s_ok.id, now=fixed_now)
        assert ok_resp.profile_version == 1
        assert ok_resp.session_id == s_ok.id
        assert ok_resp.session_version == 4
        assert ok_resp.effective_restrictions == EffectiveRestrictions(
            diet=DietType.VEG,
            allergens=("peanut",),
            max_budget_paise=30000,
        )
        row = db.scalar(
            select(OrderConfirmation).where(
                OrderConfirmation.confirmation_token == ok_resp.confirmation_token
            )
        )
        assert row is not None
        assert row.session_id == s_ok.id
        assert row.session_version == 4
        assert row.effective_restrictions == {
            "diet": "veg",
            "allergens": ["peanut"],
            "max_budget_paise": 30000,
        }


def test_preview_coordinates_and_eval_fallback_security() -> None:
    cart_svc = CartService()
    prev_svc = OrderConfirmationService()
    fixed_now = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)

    assert "allow_city_center_fallback" not in OrderPreviewRequest.model_fields

    with _isolated_preview_schema(engine) as (_, db):
        ids = _seed_preview_data(db)
        u2 = ids["u2"]  # has default_city="Bengaluru" but no coords or address

        cart_svc.add_to_cart(db, u2, "D0001", 1)
        db.commit()

        # Ordinary user without coords fails
        with pytest.raises(ValidationDomainError) as no_coords:
            prev_svc.preview_order(db, u2, now=fixed_now)
        assert no_coords.value.code == "COORDINATES_REQUIRED"

        # Incomplete coordinate pair fails
        with pytest.raises(ValidationDomainError) as half_coords:
            prev_svc.preview_order(
                db,
                u2,
                OrderPreviewRequest(delivery_address="Indiranagar", delivery_lat=12.97),
                now=fixed_now,
            )
        assert half_coords.value.code == "INCOMPLETE_COORDINATES"

        # Trusted transport with scope="eval" enables city-centre fallback
        eval_resp = prev_svc.preview_order(
            db,
            u2,
            allow_city_center_fallback=True,
            now=fixed_now,
        )
        assert eval_resp.delivery_lat == 12.9716
        assert eval_resp.delivery_lng == 77.5946
        assert eval_resp.delivery_address == "Bengaluru City Center"


def test_canonical_snapshot_determinism_and_separation() -> None:
    svc = OrderConfirmationService()
    uid = uuid.uuid4()
    cid = uuid.uuid4()
    restrictions = EffectiveRestrictions(
        diet=DietType.VEG,
        allergens=("dairy",),
        max_budget_paise=50000,
    )

    snap_a = svc.build_canonical_snapshot(
        user_id=uid,
        cart_id=cid,
        cart_version=2,
        profile_version=1,
        session_id=None,
        session_version=None,
        effective_restrictions=restrictions,
        delivery_address="12 MG Road",
        delivery_lat=12.97161234,
        delivery_lng=77.59461234,
        items=[("D0002", 1, 25000), ("D0001", 2, 15000)],
        total_paise=55000,
    )
    snap_b = svc.build_canonical_snapshot(
        user_id=uid,
        cart_id=cid,
        cart_version=2,
        profile_version=1,
        session_id=None,
        session_version=None,
        effective_restrictions=restrictions,
        delivery_address="12 MG Road",
        delivery_lat=12.97161249,  # rounds to same 6 decimals
        delivery_lng=77.59461249,
        items=[("D0001", 2, 15000), ("D0002", 1, 25000)],  # reversed input order
        total_paise=55000,
    )

    assert snap_a == snap_b
    assert [i["dish_id"] for i in snap_a["items"]] == ["D0001", "D0002"]
    assert snap_a["delivery_lat"] == 12.971612
    assert svc.compute_snapshot_hash(snap_a) == svc.compute_snapshot_hash(snap_b)

    snap_changed_price = dict(snap_a)
    snap_changed_price["total_paise"] = 55001
    assert svc.compute_snapshot_hash(snap_changed_price) != svc.compute_snapshot_hash(snap_a)


def test_high_value_boundary_and_acknowledgement_rules() -> None:
    cart_svc = CartService()
    prev_svc = OrderConfirmationService()
    t0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)

    with _isolated_preview_schema(engine) as (_, db):
        ids = _seed_preview_data(db)
        u1, u2 = ids["u1"], ids["u2"]

        # Exactly ₹2,000.00 (200,000 paise) -> does NOT require ack
        cart_svc.add_to_cart(db, u1, "D0003", 1)
        db.commit()
        exact_prev = prev_svc.preview_order(db, u1, now=t0)
        assert exact_prev.total_paise == 200_000
        assert exact_prev.requires_high_value_ack is False

        with pytest.raises(ValidationDomainError) as not_req:
            prev_svc.acknowledge_high_value(db, u1, exact_prev.confirmation_token, now=t0)
        assert not_req.value.code == "HIGH_VALUE_ACK_NOT_REQUIRED"

        # ₹2,000.01 (200,001 paise) -> DOES require ack
        cart_svc.clear_cart(db, u1)
        cart_svc.add_to_cart(db, u1, "D0004", 1)
        db.commit()
        over_prev = prev_svc.preview_order(db, u1, now=t0)
        db.commit()
        assert over_prev.total_paise == 200_001
        assert over_prev.requires_high_value_ack is True

        # Foreign user cannot ack (does not leak existence)
        with pytest.raises(NotFoundError) as foreign_ack:
            prev_svc.acknowledge_high_value(db, u2, over_prev.confirmation_token, now=t0)
        assert foreign_ack.value.code == "CONFIRMATION_NOT_FOUND"

        # Valid ack + idempotent repeat ack preserves original timestamp
        t1 = t0 + timedelta(seconds=30)
        t2 = t0 + timedelta(seconds=45)
        ack1 = prev_svc.acknowledge_high_value(db, u1, over_prev.confirmation_token, now=t1)
        ack2 = prev_svc.acknowledge_high_value(db, u1, over_prev.confirmation_token, now=t2)
        db.commit()
        assert ack1.acknowledged is True
        assert ack1.high_value_ack_granted_at == t1
        assert ack2.high_value_ack_granted_at == t1

        # Expired confirmation rejected
        with pytest.raises(ConflictError) as exp_exc:
            prev_svc.acknowledge_high_value(
                db, u1, over_prev.confirmation_token, now=t0 + timedelta(minutes=6)
            )
        assert exp_exc.value.code == "CONFIRMATION_EXPIRED"

        # Already-used confirmation rejected
        row = db.scalar(
            select(OrderConfirmation).where(
                OrderConfirmation.confirmation_token == over_prev.confirmation_token
            )
        )
        assert row is not None
        row.used_at = t1
        db.commit()
        with pytest.raises(ConflictError) as used_exc:
            prev_svc.acknowledge_high_value(db, u1, over_prev.confirmation_token, now=t2)
        assert used_exc.value.code == "CONFIRMATION_ALREADY_USED"


def test_concurrent_preview_during_cart_mutation_is_consistent() -> None:
    cart_svc = CartService()
    prev_svc = OrderConfirmationService()
    t0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)

    with _isolated_preview_schema(engine) as (schema_name, db):
        ids = _seed_preview_data(db)
        u1 = ids["u1"]
        cart_svc.add_to_cart(db, u1, "D0001", 1)
        db.commit()

        mutation_locked = threading.Event()

        def mutate_cart() -> None:
            with engine.connect() as conn:
                conn.execute(text(f'SET search_path TO "{schema_name}"'))
                conn.commit()
                with Session(bind=conn) as thread_db:
                    with thread_db.begin():
                        cart_svc.add_to_cart(thread_db, u1, "D0001", 2)
                        mutation_locked.set()
                        time.sleep(0.15)

        def run_preview() -> tuple[int, int, int]:
            mutation_locked.wait(timeout=5)
            with engine.connect() as conn:
                conn.execute(text(f'SET search_path TO "{schema_name}"'))
                conn.commit()
                with Session(bind=conn) as thread_db:
                    with thread_db.begin():
                        resp = prev_svc.preview_order(thread_db, u1, now=t0)
                        return (resp.cart_version, resp.items[0].quantity, resp.total_paise)

        with ThreadPoolExecutor(max_workers=2) as pool:
            f_mut = pool.submit(mutate_cart)
            f_prev = pool.submit(run_preview)
            f_mut.result(timeout=10)
            cart_version, qty, total_paise = f_prev.result(timeout=10)

        assert (cart_version, qty, total_paise) == (3, 3, 45000)


def test_concurrent_high_value_acknowledgements_serialize_cleanly() -> None:
    cart_svc = CartService()
    prev_svc = OrderConfirmationService()
    t0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)

    with _isolated_preview_schema(engine) as (schema_name, db):
        ids = _seed_preview_data(db)
        u1 = ids["u1"]
        cart_svc.add_to_cart(db, u1, "D0004", 1)
        db.commit()
        prev = prev_svc.preview_order(db, u1, now=t0)
        db.commit()

        barrier = threading.Barrier(2)

        def worker(ack_time: datetime) -> datetime:
            with engine.connect() as conn:
                conn.execute(text(f'SET search_path TO "{schema_name}"'))
                conn.commit()
                with Session(bind=conn) as thread_db:
                    barrier.wait(timeout=5)
                    with thread_db.begin():
                        resp = prev_svc.acknowledge_high_value(
                            thread_db, u1, prev.confirmation_token, now=ack_time
                        )
                        return resp.high_value_ack_granted_at

        t_a = t0 + timedelta(seconds=10)
        t_b = t0 + timedelta(seconds=20)
        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(worker, t_a)
            f2 = pool.submit(worker, t_b)
            res1 = f1.result(timeout=10)
            res2 = f2.result(timeout=10)

        assert res1 == res2
        assert res1 in (t_a, t_b)


def test_preview_coordinate_normalization_consistency() -> None:
    cart_svc = CartService()
    prev_svc = OrderConfirmationService()
    eta_svc = EtaService()
    fixed_now = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)

    with _isolated_preview_schema(engine) as (_, db):
        ids = _seed_preview_data(db)
        u1 = ids["u1"]
        cart_svc.add_to_cart(db, u1, "D0001", 1)
        db.commit()

        resp = prev_svc.preview_order(
            db,
            u1,
            OrderPreviewRequest(
                delivery_address="100 Feet Road, Indiranagar",
                delivery_lat=12.98001234,
                delivery_lng=77.60001234,
            ),
            now=fixed_now,
        )
        db.commit()

        assert resp.delivery_lat == 12.980012
        assert resp.delivery_lng == 77.600012

        expected_eta = eta_svc.calculate_eta(
            rest_lat=12.9716,
            rest_lng=77.5946,
            del_lat=12.980012,
            del_lng=77.600012,
            prep_minutes_list=[15],
        )
        assert resp.eta == expected_eta

        row = db.scalar(
            select(OrderConfirmation).where(
                OrderConfirmation.confirmation_token == resp.confirmation_token
            )
        )
        assert row is not None
        canonical = row.snapshot_payload["canonical"]
        assert canonical["delivery_lat"] == 12.980012
        assert canonical["delivery_lng"] == 77.600012
        assert prev_svc.compute_snapshot_hash(canonical) == resp.snapshot_hash
