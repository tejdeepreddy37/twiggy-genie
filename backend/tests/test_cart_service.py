"""Isolated PostgreSQL integration and concurrency tests for CartService."""

from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.db.models import (
    Base,
    Cart,
    CartItem,
    ConversationSession,
    Dish,
    Restaurant,
    User,
    UserProfile,
)
from app.db.session import engine
from app.services.cart_service import CartService
from app.services.exceptions import (
    ConflictError,
    NotFoundError,
    RestrictionViolationError,
    ValidationDomainError,
)

ALLOWED_TEST_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
REQUIRED_TEST_DATABASE = "twiggy_genie_test"


@contextmanager
def _isolated_cart_schema(
    target_engine: Engine,
) -> Generator[tuple[str, Session], None, None]:
    if target_engine.url.host not in ALLOWED_TEST_HOSTS:
        raise RuntimeError(f"Refusing non-local host: {target_engine.url.host!r}")
    schema_name = f"test_cart_{uuid.uuid4().hex[:12]}"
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


def _seed_sample_data(db: Session) -> dict[str, object]:
    """Insert committed sample restaurants, dishes, and two users into the isolated schema."""
    r1 = Restaurant(
        id="R001",
        name="Green Leaf",
        city="Bengaluru",
        cuisine="South Indian",
        description="Pure veg kitchen",
        lat=12.9716,
        lng=77.5946,
        rating=4.5,
        open_hours="08:00-22:00",
        is_open=True,
        price_band=2,
    )
    r2 = Restaurant(
        id="R002",
        name="Spice Hub",
        city="Bengaluru",
        cuisine="North Indian",
        description="Spicy curries",
        lat=12.9750,
        lng=77.6000,
        rating=4.2,
        open_hours="10:00-23:00",
        is_open=True,
        price_band=2,
    )
    r_closed = Restaurant(
        id="R003",
        name="Night Owl",
        city="Bengaluru",
        cuisine="Fast Food",
        description="Closed right now",
        lat=12.9800,
        lng=77.6100,
        rating=4.0,
        open_hours="22:00-04:00",
        is_open=False,
        price_band=1,
    )
    db.add_all([r1, r2, r_closed])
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
        rating=4.6,
    )
    d2 = Dish(
        id="D0002",
        restaurant_id="R001",
        name="Paneer Butter Masala",
        veg_type="veg",
        jain_friendly=False,
        spice_level=3,
        allergens=["dairy"],
        price_paise=28000,
        prep_minutes=20,
        rating=4.4,
    )
    d3 = Dish(
        id="D0003",
        restaurant_id="R002",
        name="Veg Pulao",
        veg_type="veg",
        jain_friendly=True,
        spice_level=1,
        allergens=[],
        price_paise=22000,
        prep_minutes=18,
        rating=4.3,
    )
    d_closed = Dish(
        id="D0004",
        restaurant_id="R003",
        name="Veg Burger",
        veg_type="veg",
        jain_friendly=False,
        spice_level=1,
        allergens=["gluten"],
        price_paise=12000,
        prep_minutes=12,
        rating=4.1,
    )
    db.add_all([d1, d2, d3, d_closed])

    u1 = User(email="u1@example.com", password_hash="hash1")
    u2 = User(email="u2@example.com", password_hash="hash2")
    db.add_all([u1, u2])
    db.flush()

    db.add_all(
        [
            UserProfile(user_id=u1.id, diet="veg", allergens=[]),
            UserProfile(user_id=u2.id, diet="nonveg", allergens=[]),
        ]
    )
    db.commit()
    return {"u1": u1.id, "u2": u2.id}


def test_missing_user_rejected() -> None:
    svc = CartService()
    missing_id = uuid.uuid4()
    with _isolated_cart_schema(engine) as (_, db):
        with pytest.raises(NotFoundError) as exc_info:
            svc.view_cart(db, missing_id)
        assert exc_info.value.code == "USER_NOT_FOUND"

        with pytest.raises(NotFoundError):
            svc.add_to_cart(db, missing_id, "D0001", 1)

        with pytest.raises(NotFoundError):
            svc.update_item_quantity(db, missing_id, "D0001", 1)

        with pytest.raises(NotFoundError):
            svc.remove_item(db, missing_id, "D0001")

        with pytest.raises(NotFoundError):
            svc.clear_cart(db, missing_id)


def test_empty_cart_creation_repeat_reads_and_totals() -> None:
    svc = CartService()
    with _isolated_cart_schema(engine) as (_, db):
        ids = _seed_sample_data(db)
        u1 = ids["u1"]
        assert isinstance(u1, uuid.UUID)

        c1 = svc.view_cart(db, u1)
        db.commit()
        assert c1.version == 1
        assert c1.restaurant_id is None
        assert c1.restaurant is None
        assert c1.items == []
        assert c1.total_paise == 0

        # Repeat read must not increment version
        c2 = svc.view_cart(db, u1)
        assert c2.cart_id == c1.cart_id
        assert c2.version == 1

        # Add two items and verify integer-paise totals
        c3 = svc.add_to_cart(db, u1, "D0001", 2)
        c4 = svc.add_to_cart(db, u1, "D0002", 1)
        db.commit()
        assert c3.version == 2
        assert c4.version == 3
        assert c4.restaurant_id == "R001"
        assert c4.restaurant is not None and c4.restaurant.name == "Green Leaf"
        assert len(c4.items) == 2
        assert c4.total_paise == 2 * 15000 + 1 * 28000


def test_strict_quantity_and_dish_id_validation() -> None:
    svc = CartService()
    with _isolated_cart_schema(engine) as (_, db):
        ids = _seed_sample_data(db)
        u1 = ids["u1"]
        assert isinstance(u1, uuid.UUID)

        for bad_qty in (True, False, 1.5, 1.0, "1", None, 0, -1, 21):
            with pytest.raises(ValidationDomainError) as exc_info:
                svc.add_to_cart(db, u1, "D0001", bad_qty)  # type: ignore[arg-type]
            assert exc_info.value.code == "INVALID_QUANTITY"

        for bad_update_qty in (True, False, 1.5, "2", -1, 21):
            with pytest.raises(ValidationDomainError) as exc_info:
                svc.update_item_quantity(db, u1, "D0001", bad_update_qty)  # type: ignore[arg-type]
            assert exc_info.value.code == "INVALID_QUANTITY"

        for bad_dish in ("", "   ", "D" * 17, 123):
            with pytest.raises(ValidationDomainError) as exc_info:
                svc.add_to_cart(db, u1, bad_dish, 1)  # type: ignore[arg-type]
            assert exc_info.value.code == "INVALID_DISH_ID"


def test_duplicate_addition_and_accumulated_cap() -> None:
    svc = CartService()
    with _isolated_cart_schema(engine) as (_, db):
        ids = _seed_sample_data(db)
        u1 = ids["u1"]
        assert isinstance(u1, uuid.UUID)

        c1 = svc.add_to_cart(db, u1, "D0001", 12)
        c2 = svc.add_to_cart(db, u1, "D0001", 8)
        assert c1.version == 2
        assert c2.version == 3
        assert c2.items[0].quantity == 20

        with pytest.raises(ValidationDomainError) as exc_info:
            svc.add_to_cart(db, u1, "D0001", 1)
        assert exc_info.value.code == "MAX_QUANTITY_EXCEEDED"


def test_restaurant_conflict_and_closed_restaurant() -> None:
    svc = CartService()
    with _isolated_cart_schema(engine) as (_, db):
        ids = _seed_sample_data(db)
        u1 = ids["u1"]
        assert isinstance(u1, uuid.UUID)

        with pytest.raises(RestrictionViolationError) as exc_info:
            svc.add_to_cart(db, u1, "D0004", 1)
        assert exc_info.value.code == "RESTAURANT_CLOSED"

        svc.add_to_cart(db, u1, "D0001", 1)
        with pytest.raises(ConflictError) as conflict_exc:
            svc.add_to_cart(db, u1, "D0003", 1)
        assert conflict_exc.value.code == "RESTAURANT_CONFLICT"


def test_update_remove_clear_and_noop_versions() -> None:
    svc = CartService()
    with _isolated_cart_schema(engine) as (_, db):
        ids = _seed_sample_data(db)
        u1 = ids["u1"]
        assert isinstance(u1, uuid.UUID)

        # Updating missing item on newly created cart -> CART_ITEM_NOT_FOUND
        with pytest.raises(NotFoundError) as missing_exc:
            svc.update_item_quantity(db, u1, "D0001", 2)
        assert missing_exc.value.code == "CART_ITEM_NOT_FOUND"

        # Clear already empty cart -> no-op, version unchanged
        cleared_empty = svc.clear_cart(db, u1)
        assert cleared_empty.cleared is False
        assert cleared_empty.version == 1

        # Add item, update to same quantity -> no-op, version unchanged
        added = svc.add_to_cart(db, u1, "D0001", 3)
        assert added.version == 2
        noop_update = svc.update_item_quantity(db, u1, "D0001", 3)
        assert noop_update.version == 2

        # Update to different quantity -> increments version
        updated = svc.update_item_quantity(db, u1, "D0001", 5)
        assert updated.version == 3
        assert updated.items[0].quantity == 5

        # Update to 0 delegates to remove and resets restaurant_id
        removed = svc.update_item_quantity(db, u1, "D0001", 0)
        assert removed.version == 4
        assert removed.restaurant_id is None
        assert removed.items == []

        # Removing missing item -> CART_ITEM_NOT_FOUND
        with pytest.raises(NotFoundError) as rem_exc:
            svc.remove_item(db, u1, "D0001")
        assert rem_exc.value.code == "CART_ITEM_NOT_FOUND"

        # Clear non-empty cart -> clears and increments version
        svc.add_to_cart(db, u1, "D0001", 1)
        svc.add_to_cart(db, u1, "D0002", 1)
        cleared = svc.clear_cart(db, u1)
        assert cleared.cleared is True
        assert cleared.version == 7
        after_clear = svc.view_cart(db, u1)
        assert after_clear.restaurant_id is None
        assert after_clear.items == []


def test_restriction_tightening_and_allowed_remove_clear() -> None:
    svc = CartService()
    with _isolated_cart_schema(engine) as (_, db):
        ids = _seed_sample_data(db)
        u1 = ids["u1"]
        assert isinstance(u1, uuid.UUID)

        # User adds D0002 (non-Jain, dairy) while veg with no allergens
        svc.add_to_cart(db, u1, "D0002", 1)
        db.commit()

        # Session tightens to jain -> adding or updating D0002 fails
        session = ConversationSession(
            user_id=u1,
            effective_diet="jain",
            extra_allergens=["dairy"],
            expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        )
        db.add(session)
        db.commit()

        with pytest.raises(RestrictionViolationError):
            svc.add_to_cart(db, u1, "D0001", 1, session_id=session.id)

        with pytest.raises(RestrictionViolationError):
            svc.update_item_quantity(db, u1, "D0002", 2, session_id=session.id)

        # Close restaurant and tighten profile too -> remove and clear are still allowed
        r1 = db.get(Restaurant, "R001")
        p1 = db.get(UserProfile, u1)
        assert r1 is not None and p1 is not None
        r1.is_open = False
        p1.diet = "jain"
        p1.allergens = ["dairy"]
        db.commit()

        removed = svc.remove_item(db, u1, "D0002")
        assert removed.items == []
        assert removed.restaurant_id is None

        # Re-open briefly to add, then close again and verify clear_cart works
        r1.is_open = True
        db.commit()
        svc.add_to_cart(db, u1, "D0001", 1)
        r1.is_open = False
        db.commit()
        cleared = svc.clear_cart(db, u1)
        assert cleared.cleared is True


def test_cross_user_isolation_and_missing_dish() -> None:
    svc = CartService()
    with _isolated_cart_schema(engine) as (_, db):
        ids = _seed_sample_data(db)
        u1 = ids["u1"]
        u2 = ids["u2"]
        assert isinstance(u1, uuid.UUID) and isinstance(u2, uuid.UUID)

        svc.add_to_cart(db, u1, "D0001", 2)
        db.commit()

        u2_cart = svc.view_cart(db, u2)
        assert u2_cart.items == []
        assert u2_cart.restaurant_id is None

        with pytest.raises(NotFoundError) as exc_info:
            svc.remove_item(db, u2, "D0001")
        assert exc_info.value.code == "CART_ITEM_NOT_FOUND"

        with pytest.raises(NotFoundError) as dish_exc:
            svc.add_to_cart(db, u2, "D9999", 1)
        assert dish_exc.value.code == "DISH_NOT_FOUND"


def test_concurrent_first_cart_creation() -> None:
    svc = CartService()
    with _isolated_cart_schema(engine) as (schema_name, db):
        ids = _seed_sample_data(db)
        u1 = ids["u1"]
        assert isinstance(u1, uuid.UUID)

        barrier = threading.Barrier(2)

        def worker() -> uuid.UUID:
            with engine.connect() as conn:
                conn.execute(text(f'SET search_path TO "{schema_name}"'))
                conn.commit()
                with Session(bind=conn) as thread_db:
                    barrier.wait(timeout=5)
                    with thread_db.begin():
                        cart_out = svc.view_cart(thread_db, u1)
                        return cart_out.cart_id

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(worker)
            f2 = pool.submit(worker)
            id1 = f1.result(timeout=10)
            id2 = f2.result(timeout=10)

        assert id1 == id2


def test_concurrent_add_same_dish_enforces_max_20() -> None:
    svc = CartService()
    with _isolated_cart_schema(engine) as (schema_name, db):
        ids = _seed_sample_data(db)
        u1 = ids["u1"]
        assert isinstance(u1, uuid.UUID)

        svc.add_to_cart(db, u1, "D0001", 10)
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
                            svc.add_to_cart(thread_db, u1, "D0001", 8)
                        return "ok"
                    except ValidationDomainError as exc:
                        return exc.code

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = sorted([pool.submit(worker), pool.submit(worker)], key=lambda f: f.result(timeout=10))
            outcomes = sorted(f.result(timeout=10) for f in results)

        assert outcomes == ["MAX_QUANTITY_EXCEEDED", "ok"]
        final_cart = svc.view_cart(db, u1)
        assert final_cart.items[0].quantity == 18


def test_concurrent_add_different_restaurants_serialized() -> None:
    svc = CartService()
    with _isolated_cart_schema(engine) as (schema_name, db):
        ids = _seed_sample_data(db)
        u1 = ids["u1"]
        assert isinstance(u1, uuid.UUID)

        barrier = threading.Barrier(2)

        def worker(dish_id: str) -> str:
            with engine.connect() as conn:
                conn.execute(text(f'SET search_path TO "{schema_name}"'))
                conn.commit()
                with Session(bind=conn) as thread_db:
                    barrier.wait(timeout=5)
                    try:
                        with thread_db.begin():
                            svc.add_to_cart(thread_db, u1, dish_id, 1)
                        return "ok"
                    except ConflictError as exc:
                        return exc.code

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(worker, "D0001")
            f2 = pool.submit(worker, "D0003")
            outcomes = sorted([f1.result(timeout=10), f2.result(timeout=10)])

        assert outcomes == ["RESTAURANT_CONFLICT", "ok"]
        final_cart = svc.view_cart(db, u1)
        assert len(final_cart.items) == 1


def test_concurrent_remove_vs_update_serialization() -> None:
    svc = CartService()
    with _isolated_cart_schema(engine) as (schema_name, db):
        ids = _seed_sample_data(db)
        u1 = ids["u1"]
        assert isinstance(u1, uuid.UUID)

        svc.add_to_cart(db, u1, "D0001", 2)
        db.commit()

        barrier = threading.Barrier(2)

        def run_remove() -> str:
            with engine.connect() as conn:
                conn.execute(text(f'SET search_path TO "{schema_name}"'))
                conn.commit()
                with Session(bind=conn) as thread_db:
                    barrier.wait(timeout=5)
                    with thread_db.begin():
                        svc.remove_item(thread_db, u1, "D0001")
                    return "removed"

        def run_update() -> str:
            with engine.connect() as conn:
                conn.execute(text(f'SET search_path TO "{schema_name}"'))
                conn.commit()
                with Session(bind=conn) as thread_db:
                    barrier.wait(timeout=5)
                    try:
                        with thread_db.begin():
                            svc.update_item_quantity(thread_db, u1, "D0001", 5)
                        return "updated"
                    except NotFoundError as exc:
                        return exc.code

        with ThreadPoolExecutor(max_workers=2) as pool:
            f_rem = pool.submit(run_remove)
            f_upd = pool.submit(run_update)
            rem_res = f_rem.result(timeout=10)
            upd_res = f_upd.result(timeout=10)

        assert rem_res == "removed"
        assert upd_res in ("updated", "CART_ITEM_NOT_FOUND")
        final_cart = svc.view_cart(db, u1)
        assert final_cart.items == []
        assert final_cart.restaurant_id is None


def test_inconsistent_cart_items_without_restaurant_id_rejected() -> None:
    svc = CartService()
    with _isolated_cart_schema(engine) as (_, db):
        ids = _seed_sample_data(db)
        u1 = ids["u1"]
        assert isinstance(u1, uuid.UUID)

        cart = Cart(user_id=u1, restaurant_id=None, version=1)
        db.add(cart)
        db.flush()
        db.add(CartItem(cart_id=cart.id, dish_id="D0001", quantity=1))
        db.commit()

        with pytest.raises(ConflictError) as exc_info:
            svc.add_to_cart(db, u1, "D0002", 1)
        assert exc_info.value.code == "CART_INCONSISTENT_STATE"


def test_inconsistent_cart_items_multiple_restaurants_and_mismatch_rejected() -> None:
    svc = CartService()
    with _isolated_cart_schema(engine) as (_, db):
        ids = _seed_sample_data(db)
        u1 = ids["u1"]
        u2 = ids["u2"]
        assert isinstance(u1, uuid.UUID) and isinstance(u2, uuid.UUID)

        cart1 = Cart(user_id=u1, restaurant_id="R001", version=1)
        db.add(cart1)
        db.flush()
        db.add_all(
            [
                CartItem(cart_id=cart1.id, dish_id="D0001", quantity=1),
                CartItem(cart_id=cart1.id, dish_id="D0003", quantity=1),
            ]
        )
        db.commit()

        with pytest.raises(ConflictError) as multi_exc:
            svc.add_to_cart(db, u1, "D0002", 1)
        assert multi_exc.value.code == "CART_INCONSISTENT_STATE"

        cart2 = Cart(user_id=u2, restaurant_id="R002", version=1)
        db.add(cart2)
        db.flush()
        db.add(CartItem(cart_id=cart2.id, dish_id="D0001", quantity=1))
        db.commit()

        with pytest.raises(ConflictError) as mismatch_exc:
            svc.add_to_cart(db, u2, "D0003", 1)
        assert mismatch_exc.value.code == "RESTAURANT_CONFLICT"


def test_concurrent_view_cart_during_mutation_is_consistent() -> None:
    svc = CartService()
    with _isolated_cart_schema(engine) as (schema_name, db):
        ids = _seed_sample_data(db)
        u1 = ids["u1"]
        assert isinstance(u1, uuid.UUID)

        # Ensure initial empty cart exists before concurrent view vs mutation
        initial = svc.view_cart(db, u1)
        db.commit()
        assert initial.version == 1

        mutation_locked = threading.Event()

        def mutate() -> None:
            with engine.connect() as conn:
                conn.execute(text(f'SET search_path TO "{schema_name}"'))
                conn.commit()
                with Session(bind=conn) as thread_db:
                    with thread_db.begin():
                        svc.add_to_cart(thread_db, u1, "D0001", 2)
                        mutation_locked.set()
                        time.sleep(0.15)

        def read_view() -> tuple[int, str | None, int, int]:
            mutation_locked.wait(timeout=5)
            with engine.connect() as conn:
                conn.execute(text(f'SET search_path TO "{schema_name}"'))
                conn.commit()
                with Session(bind=conn) as thread_db:
                    with thread_db.begin():
                        out = svc.view_cart(thread_db, u1)
                        return (
                            out.version,
                            out.restaurant_id,
                            len(out.items),
                            out.total_paise,
                        )

        with ThreadPoolExecutor(max_workers=2) as pool:
            f_mut = pool.submit(mutate)
            f_view = pool.submit(read_view)
            f_mut.result(timeout=10)
            version, restaurant_id, item_count, total_paise = f_view.result(timeout=10)

        assert (version, restaurant_id, item_count, total_paise) == (
            2,
            "R001",
            1,
            30000,
        )
