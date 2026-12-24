"""PostgreSQL database integrity and integration tests (M1.5.1)."""

import uuid
from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import (
    Base,
    Cart,
    CartItem,
    ConversationSession,
    Dish,
    Order,
    OrderConfirmation,
    OrderItem,
    Restaurant,
    User,
    UserProfile,
)
from app.db.seed import DEFAULT_DATA_DIR, seed_catalog
from app.db.session import engine

ALLOWED_TEST_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
REQUIRED_TEST_DATABASE = "twiggy_genie_test"


def _verify_safe_test_db(conn: Connection, target_engine: Engine) -> None:
    """Verify host allowlist and live current_database() without Python assert."""
    if target_engine.url.host not in ALLOWED_TEST_HOSTS:
        raise RuntimeError(
            f"Refusing non-local host: {target_engine.url.host!r}"
        )
    current_db = conn.execute(text("SELECT current_database()")).scalar()
    if current_db != REQUIRED_TEST_DATABASE:
        raise RuntimeError(
            f"Refusing database {current_db!r}; expected {REQUIRED_TEST_DATABASE!r}"
        )


@contextmanager
def _isolated_integrity_schema(
    target_engine: Engine,
) -> Generator[Connection, None, None]:
    """Create a uniquely named temporary schema, build all 10 tables, and clean up safely."""
    schema_name = f"test_m15_{uuid.uuid4().hex[:12]}"
    with target_engine.connect() as conn:
        _verify_safe_test_db(conn, target_engine)
        primary_exc: BaseException | None = None
        schema_created = False
        try:
            conn.execute(text(f'CREATE SCHEMA "{schema_name}"'))
            schema_created = True
            conn.execute(text(f'SET search_path TO "{schema_name}"'))
            conn.commit()
            Base.metadata.create_all(bind=conn)
            conn.commit()
            yield conn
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


def _create_catalog(db: Session, *, suffix: str = "1") -> tuple[Restaurant, Dish]:
    restaurant = Restaurant(
        id=f"R90{suffix}",
        name=f"Integrity Kitchen {suffix}",
        city="Bengaluru",
        cuisine="South Indian",
        description="Deterministic test restaurant",
        lat=12.9716,
        lng=77.5946,
        rating=4.5,
        open_hours="09:00-22:00",
        is_open=True,
        price_band=2,
    )
    dish = Dish(
        id=f"D900{suffix}",
        restaurant_id=restaurant.id,
        name=f"Test Dosa {suffix}",
        veg_type="veg",
        jain_friendly=True,
        spice_level=2,
        allergens=[],
        price_paise=15000,
        prep_minutes=15,
        rating=4.4,
    )
    db.add_all([restaurant, dish])
    db.flush()
    return restaurant, dish


def _create_user_with_cart(
    db: Session,
    *,
    email: str,
    restaurant_id: str | None = None,
) -> tuple[User, UserProfile, Cart]:
    user = User(email=email, password_hash="hashed-pw")
    profile = UserProfile(user=user, diet="veg", allergens=[], default_budget_paise=50000)
    cart = Cart(user=user, restaurant_id=restaurant_id)
    db.add_all([user, profile, cart])
    db.flush()
    return user, profile, cart


def _make_confirmation(
    user_id: uuid.UUID,
    cart_id: uuid.UUID,
    token: str,
    *,
    session_id: uuid.UUID | None = None,
    session_version: int | None = None,
    total_paise: int = 15000,
) -> OrderConfirmation:
    return OrderConfirmation(
        confirmation_token=token,
        user_id=user_id,
        cart_id=cart_id,
        cart_version=1,
        profile_version=1,
        session_id=session_id,
        session_version=session_version,
        effective_restrictions={"diet": "veg", "allergens": []},
        snapshot_hash="a" * 64,
        snapshot_payload={"total_paise": total_paise},
        total_paise=total_paise,
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
    )


# A. Self-contained catalog sanity in isolated schema
@pytest.mark.dataset
def test_seeded_catalog_sanity_in_isolated_schema() -> None:
    """Seed and verify the full catalog in an isolated schema without relying on public."""
    with _isolated_integrity_schema(engine) as conn:
        with Session(bind=conn) as db:
            result = seed_catalog(db, data_dir=DEFAULT_DATA_DIR)
            assert result.restaurants_upserted == 120
            assert result.dishes_upserted == 3000

            r_count = conn.execute(text("SELECT count(*) FROM restaurants")).scalar()
            d_count = conn.execute(text("SELECT count(*) FROM dishes")).scalar()
            non_25 = conn.execute(
                text(
                    "SELECT restaurant_id, count(*) FROM dishes "
                    "GROUP BY restaurant_id HAVING count(*) != 25"
                )
            ).fetchall()
            orphans = conn.execute(
                text(
                    "SELECT count(*) FROM dishes d "
                    "LEFT JOIN restaurants r ON d.restaurant_id = r.id "
                    "WHERE r.id IS NULL"
                )
            ).scalar()
            r_ids = {
                row[0]
                for row in conn.execute(text("SELECT id FROM restaurants")).fetchall()
            }
            d_ids = {
                row[0]
                for row in conn.execute(text("SELECT id FROM dishes")).fetchall()
            }

            assert r_count == 120
            assert d_count == 3000
            assert non_25 == []
            assert orphans == 0
            assert r_ids == {f"R{i:03d}" for i in range(1, 121)}
            assert d_ids == {f"D{i:04d}" for i in range(1, 3001)}


# B. PostgreSQL UNIQUE constraints
def test_postgres_unique_constraints_and_nullable_idempotency() -> None:
    """Verify UNIQUE constraints and multiple-NULL idempotency_key allowance in PostgreSQL."""
    with _isolated_integrity_schema(engine) as conn:
        with Session(bind=conn) as db:
            restaurant, _dish = _create_catalog(db)
            user_a, _prof_a, cart_a = _create_user_with_cart(
                db, email="unique_a@example.com", restaurant_id=restaurant.id
            )
            db.commit()

            # users.email UNIQUE
            db.add(User(email="unique_a@example.com", password_hash="x"))
            with pytest.raises(IntegrityError):
                db.flush()
            db.rollback()

            # carts.user_id UNIQUE
            db.add(Cart(user_id=user_a.id, restaurant_id=restaurant.id))
            with pytest.raises(IntegrityError):
                db.flush()
            db.rollback()

            # order_confirmations.confirmation_token UNIQUE
            conf1 = _make_confirmation(user_a.id, cart_a.id, "tok_unique_1")
            db.add(conf1)
            db.commit()

            db.add(_make_confirmation(user_a.id, cart_a.id, "tok_unique_1"))
            with pytest.raises(IntegrityError):
                db.flush()
            db.rollback()

            # Multiple NULL idempotency_keys allowed; duplicate non-NULL rejected
            conf2 = _make_confirmation(user_a.id, cart_a.id, "tok_unique_2")
            conf3 = _make_confirmation(user_a.id, cart_a.id, "tok_unique_3")
            db.add_all([conf2, conf3])
            db.flush()

            db.add_all(
                [
                    Order(
                        id="ORD-NULL-1",
                        user_id=user_a.id,
                        restaurant_id=restaurant.id,
                        confirmation_id=conf1.id,
                        idempotency_key=None,
                        status="PLACED",
                        total_paise=15000,
                        delivery_address="Addr 1",
                        delivery_lat=12.97,
                        delivery_lng=77.59,
                        eta_minutes=20,
                    ),
                    Order(
                        id="ORD-NULL-2",
                        user_id=user_a.id,
                        restaurant_id=restaurant.id,
                        confirmation_id=conf2.id,
                        idempotency_key=None,
                        status="PLACED",
                        total_paise=15000,
                        delivery_address="Addr 1",
                        delivery_lat=12.97,
                        delivery_lng=77.59,
                        eta_minutes=20,
                    ),
                ]
            )
            db.commit()

            conf4 = _make_confirmation(user_a.id, cart_a.id, "tok_unique_4")
            db.add(conf4)
            db.flush()
            db.add(
                Order(
                    id="ORD-IDEM-1",
                    user_id=user_a.id,
                    restaurant_id=restaurant.id,
                    confirmation_id=conf3.id,
                    idempotency_key="idem-key-1",
                    status="PLACED",
                    total_paise=15000,
                    delivery_address="Addr 1",
                    delivery_lat=12.97,
                    delivery_lng=77.59,
                    eta_minutes=20,
                )
            )
            db.commit()

            db.add(
                Order(
                    id="ORD-IDEM-2",
                    user_id=user_a.id,
                    restaurant_id=restaurant.id,
                    confirmation_id=conf4.id,
                    idempotency_key="idem-key-1",
                    status="PLACED",
                    total_paise=15000,
                    delivery_address="Addr 1",
                    delivery_lat=12.97,
                    delivery_lng=77.59,
                    eta_minutes=20,
                )
            )
            with pytest.raises(IntegrityError):
                db.flush()
            db.rollback()


# C. PostgreSQL CHECK constraints
def test_postgres_remaining_check_constraints() -> None:
    """Verify remaining CHECK constraints across restaurants, dishes, profiles, sessions, confirmations, and orders."""
    now = datetime.now(timezone.utc)
    with _isolated_integrity_schema(engine) as conn:
        with Session(bind=conn) as db:
            restaurant, dish = _create_catalog(db)
            user, _profile, cart = _create_user_with_cart(
                db, email="checks@example.com", restaurant_id=restaurant.id
            )
            conf = _make_confirmation(user.id, cart.id, "tok_checks")
            db.add(conf)
            db.flush()
            order = Order(
                id="ORD-CHK-1",
                user_id=user.id,
                restaurant_id=restaurant.id,
                confirmation_id=conf.id,
                status="PLACED",
                total_paise=15000,
                delivery_address="Addr",
                delivery_lat=12.97,
                delivery_lng=77.59,
                eta_minutes=20,
            )
            db.add(order)
            db.commit()

            def _expect_check_violation(fn: object) -> None:
                fn()  # type: ignore[operator]
                with pytest.raises(IntegrityError):
                    db.flush()
                db.rollback()

            # Restaurant price_band (1..4)
            _expect_check_violation(
                lambda: db.add(
                    Restaurant(
                        id="R_BAD1",
                        name="Bad Band",
                        city="Bengaluru",
                        cuisine="Healthy",
                        description="",
                        lat=12.9,
                        lng=77.5,
                        rating=4.0,
                        open_hours="10:00-22:00",
                        is_open=True,
                        price_band=5,
                    )
                )
            )
            # Dish veg_type, spice_level, price_paise, prep_minutes
            _expect_check_violation(
                lambda: db.add(
                    Dish(
                        id="D_BAD1",
                        restaurant_id=restaurant.id,
                        name="Bad Veg",
                        veg_type="vegan",
                        jain_friendly=False,
                        spice_level=1,
                        allergens=[],
                        price_paise=10000,
                        prep_minutes=10,
                        rating=4.0,
                    )
                )
            )
            _expect_check_violation(
                lambda: db.add(
                    Dish(
                        id="D_BAD2",
                        restaurant_id=restaurant.id,
                        name="Bad Spice",
                        veg_type="veg",
                        jain_friendly=False,
                        spice_level=6,
                        allergens=[],
                        price_paise=10000,
                        prep_minutes=10,
                        rating=4.0,
                    )
                )
            )
            _expect_check_violation(
                lambda: db.add(
                    Dish(
                        id="D_BAD3",
                        restaurant_id=restaurant.id,
                        name="Bad Price",
                        veg_type="veg",
                        jain_friendly=False,
                        spice_level=1,
                        allergens=[],
                        price_paise=0,
                        prep_minutes=10,
                        rating=4.0,
                    )
                )
            )
            _expect_check_violation(
                lambda: db.add(
                    Dish(
                        id="D_BAD4",
                        restaurant_id=restaurant.id,
                        name="Bad Prep",
                        veg_type="veg",
                        jain_friendly=False,
                        spice_level=1,
                        allergens=[],
                        price_paise=10000,
                        prep_minutes=0,
                        rating=4.0,
                    )
                )
            )
            # UserProfile default_budget_paise > 0
            u_bad = User(email="bad_budget@example.com", password_hash="x")
            db.add(u_bad)
            db.commit()
            _expect_check_violation(
                lambda: db.add(UserProfile(user_id=u_bad.id, diet="veg", default_budget_paise=0))
            )
            # ConversationSession effective_diet & max_budget_paise
            _expect_check_violation(
                lambda: db.add(
                    ConversationSession(
                        user_id=user.id,
                        effective_diet="paleo",
                        expires_at=now + timedelta(minutes=10),
                    )
                )
            )
            _expect_check_violation(
                lambda: db.add(
                    ConversationSession(
                        user_id=user.id,
                        max_budget_paise=0,
                        expires_at=now + timedelta(minutes=10),
                    )
                )
            )
            # OrderConfirmation total_paise >= 0
            _expect_check_violation(
                lambda: db.add(_make_confirmation(user.id, cart.id, "tok_neg", total_paise=-1))
            )
            # Order status, total_paise >= 0, eta_minutes > 0
            conf_extra = _make_confirmation(user.id, cart.id, "tok_ord_bad")
            db.add(conf_extra)
            db.commit()
            _expect_check_violation(
                lambda: db.add(
                    Order(
                        id="ORD-BAD-1",
                        user_id=user.id,
                        restaurant_id=restaurant.id,
                        confirmation_id=conf_extra.id,
                        status="SHIPPED",
                        total_paise=15000,
                        delivery_address="Addr",
                        delivery_lat=12.97,
                        delivery_lng=77.59,
                        eta_minutes=20,
                    )
                )
            )
            _expect_check_violation(
                lambda: db.add(
                    Order(
                        id="ORD-BAD-2",
                        user_id=user.id,
                        restaurant_id=restaurant.id,
                        confirmation_id=conf_extra.id,
                        status="PLACED",
                        total_paise=-1,
                        delivery_address="Addr",
                        delivery_lat=12.97,
                        delivery_lng=77.59,
                        eta_minutes=20,
                    )
                )
            )
            _expect_check_violation(
                lambda: db.add(
                    Order(
                        id="ORD-BAD-3",
                        user_id=user.id,
                        restaurant_id=restaurant.id,
                        confirmation_id=conf_extra.id,
                        status="PLACED",
                        total_paise=15000,
                        delivery_address="Addr",
                        delivery_lat=12.97,
                        delivery_lng=77.59,
                        eta_minutes=0,
                    )
                )
            )
            # OrderItem unit_price_paise > 0 and quantity > 0
            _expect_check_violation(
                lambda: db.add(
                    OrderItem(
                        order_id=order.id,
                        dish_id=dish.id,
                        dish_name_snapshot=dish.name,
                        unit_price_paise=0,
                        quantity=1,
                    )
                )
            )
            _expect_check_violation(
                lambda: db.add(
                    OrderItem(
                        order_id=order.id,
                        dish_id=dish.id,
                        dish_name_snapshot=dish.name,
                        unit_price_paise=15000,
                        quantity=0,
                    )
                )
            )


# D. Foreign-key deletion behaviour
def test_postgres_cascade_and_restrict_deletion_behavior() -> None:
    """Verify User->Profile/Cart/Session CASCADE and Dish/Cart/Session RESTRICT."""
    now = datetime.now(timezone.utc)
    with _isolated_integrity_schema(engine) as conn:
        with Session(bind=conn) as db:
            restaurant, dish = _create_catalog(db)

            # 1. User -> Profile / Cart / Session CASCADE (no confirmations/orders)
            u_cascade, _p, _c = _create_user_with_cart(
                db, email="cascade_u@example.com", restaurant_id=restaurant.id
            )
            db.add(
                ConversationSession(
                    user_id=u_cascade.id,
                    expires_at=now + timedelta(minutes=20),
                )
            )
            db.commit()
            uid = u_cascade.id
            db.execute(text("DELETE FROM users WHERE id = :uid"), {"uid": uid})
            db.commit()

            assert db.scalar(select(func.count()).select_from(UserProfile).where(UserProfile.user_id == uid)) == 0
            assert db.scalar(select(func.count()).select_from(Cart).where(Cart.user_id == uid)) == 0
            assert db.scalar(select(func.count()).select_from(ConversationSession).where(ConversationSession.user_id == uid)) == 0

            # 2. Dish -> CartItem / OrderItem RESTRICT; Cart -> Confirmation RESTRICT; Session -> Confirmation RESTRICT
            user, _prof, cart = _create_user_with_cart(
                db, email="restrict_u@example.com", restaurant_id=restaurant.id
            )
            sess = ConversationSession(
                user_id=user.id,
                effective_diet="veg",
                expires_at=now + timedelta(minutes=30),
            )
            db.add(sess)
            db.flush()
            db.add(CartItem(cart_id=cart.id, dish_id=dish.id, quantity=1))
            conf = _make_confirmation(
                user.id, cart.id, "tok_restrict", session_id=sess.id, session_version=sess.version
            )
            db.add(conf)
            db.flush()
            order = Order(
                id="ORD-RES-1",
                user_id=user.id,
                restaurant_id=restaurant.id,
                confirmation_id=conf.id,
                status="PLACED",
                total_paise=15000,
                delivery_address="Addr",
                delivery_lat=12.97,
                delivery_lng=77.59,
                eta_minutes=20,
            )
            db.add(order)
            db.flush()
            db.add(
                OrderItem(
                    order_id=order.id,
                    dish_id=dish.id,
                    dish_name_snapshot=dish.name,
                    unit_price_paise=dish.price_paise,
                    quantity=1,
                )
            )
            db.commit()

            # Dish referenced by CartItem / OrderItem cannot be deleted
            with pytest.raises(IntegrityError):
                db.execute(text("DELETE FROM dishes WHERE id = :did"), {"did": dish.id})
            db.rollback()

            # Cart referenced by OrderConfirmation cannot be deleted
            with pytest.raises(IntegrityError):
                db.execute(text("DELETE FROM carts WHERE id = :cid"), {"cid": cart.id})
            db.rollback()

            # ConversationSession referenced by OrderConfirmation cannot be deleted
            with pytest.raises(IntegrityError):
                db.execute(
                    text("DELETE FROM conversation_sessions WHERE id = :sid"), {"sid": sess.id}
                )
            db.rollback()


# E. ORM relationship traversal
def test_orm_relationship_traversal() -> None:
    """Verify forward and bidirectional ORM relationship navigation."""
    now = datetime.now(timezone.utc)
    with _isolated_integrity_schema(engine) as conn:
        with Session(bind=conn) as db:
            restaurant, dish = _create_catalog(db)
            user, profile, cart = _create_user_with_cart(
                db, email="orm_rel@example.com", restaurant_id=restaurant.id
            )
            sess = ConversationSession(user_id=user.id, expires_at=now + timedelta(minutes=30))
            db.add(sess)
            db.flush()
            cart_item = CartItem(cart_id=cart.id, dish_id=dish.id, quantity=2)
            db.add(cart_item)
            conf = _make_confirmation(
                user.id, cart.id, "tok_orm", session_id=sess.id, session_version=sess.version
            )
            db.add(conf)
            db.flush()
            order = Order(
                id="ORD-ORM-1",
                user_id=user.id,
                restaurant_id=restaurant.id,
                confirmation_id=conf.id,
                status="PLACED",
                total_paise=30000,
                delivery_address="Addr",
                delivery_lat=12.97,
                delivery_lng=77.59,
                eta_minutes=20,
            )
            db.add(order)
            db.flush()
            order_item = OrderItem(
                order_id=order.id,
                dish_id=dish.id,
                dish_name_snapshot=dish.name,
                unit_price_paise=15000,
                quantity=2,
            )
            db.add(order_item)
            db.commit()
            db.expire_all()

            loaded_user = db.get(User, user.id)
            assert loaded_user is not None
            assert loaded_user.profile is not None
            assert loaded_user.profile.user_id == profile.user_id
            assert loaded_user.profile.user.email == "orm_rel@example.com"
            assert loaded_user.cart is not None
            assert loaded_user.cart.restaurant is not None
            assert loaded_user.cart.restaurant.id == restaurant.id
            assert loaded_user.cart.items[0].dish.id == dish.id

            loaded_conf = db.get(OrderConfirmation, conf.id)
            assert loaded_conf is not None
            assert loaded_conf.session is not None
            assert loaded_conf.session.id == sess.id
            assert loaded_conf.order is not None
            assert loaded_conf.order.id == order.id
            assert loaded_conf.order.confirmation.id == conf.id
            assert loaded_conf.order.items[0].dish.id == dish.id


# F. Transaction rollback
def test_multi_table_transaction_rollback_leaves_no_partial_rows() -> None:
    """A mid-transaction failure across User/Cart/Confirmation/Order rolls back completely."""
    with _isolated_integrity_schema(engine) as conn:
        with Session(bind=conn) as db:
            restaurant, dish = _create_catalog(db)
            db.commit()

            user, _prof, cart = _create_user_with_cart(
                db, email="rollback_multi@example.com", restaurant_id=restaurant.id
            )
            conf = _make_confirmation(user.id, cart.id, "tok_rb")
            db.add(conf)
            db.flush()
            order = Order(
                id="ORD-RB-1",
                user_id=user.id,
                restaurant_id=restaurant.id,
                confirmation_id=conf.id,
                status="PLACED",
                total_paise=15000,
                delivery_address="Addr",
                delivery_lat=12.97,
                delivery_lng=77.59,
                eta_minutes=20,
            )
            db.add(order)
            db.flush()
            # Trigger IntegrityError on OrderItem (unit_price_paise=0 violates CHECK)
            db.add(
                OrderItem(
                    order_id=order.id,
                    dish_id=dish.id,
                    dish_name_snapshot=dish.name,
                    unit_price_paise=0,
                    quantity=1,
                )
            )
            with pytest.raises(IntegrityError):
                db.flush()
            db.rollback()

            assert db.scalar(select(func.count()).select_from(User)) == 0
            assert db.scalar(select(func.count()).select_from(UserProfile)) == 0
            assert db.scalar(select(func.count()).select_from(Cart)) == 0
            assert db.scalar(select(func.count()).select_from(OrderConfirmation)) == 0
            assert db.scalar(select(func.count()).select_from(Order)) == 0
            assert db.scalar(select(func.count()).select_from(OrderItem)) == 0


# G. Cross-user isolation
def test_cross_user_query_isolation() -> None:
    """User-scoped queries isolate carts, sessions, confirmations, and orders between users.

    Note: PostgreSQL foreign keys enforce referential integrity (valid user_id), while
    application-layer WHERE user_id == current_user.id filters enforce tenant isolation.
    """
    now = datetime.now(timezone.utc)
    with _isolated_integrity_schema(engine) as conn:
        with Session(bind=conn) as db:
            restaurant, _dish = _create_catalog(db)
            user_a, _pa, cart_a = _create_user_with_cart(
                db, email="iso_a@example.com", restaurant_id=restaurant.id
            )
            user_b, _pb, cart_b = _create_user_with_cart(
                db, email="iso_b@example.com", restaurant_id=restaurant.id
            )
            sess_a = ConversationSession(user_id=user_a.id, expires_at=now + timedelta(minutes=30))
            sess_b = ConversationSession(user_id=user_b.id, expires_at=now + timedelta(minutes=30))
            db.add_all([sess_a, sess_b])
            db.flush()
            conf_a = _make_confirmation(user_a.id, cart_a.id, "tok_iso_a")
            conf_b = _make_confirmation(user_b.id, cart_b.id, "tok_iso_b")
            db.add_all([conf_a, conf_b])
            db.flush()
            order_a = Order(
                id="ORD-ISO-A",
                user_id=user_a.id,
                restaurant_id=restaurant.id,
                confirmation_id=conf_a.id,
                status="PLACED",
                total_paise=15000,
                delivery_address="Addr A",
                delivery_lat=12.97,
                delivery_lng=77.59,
                eta_minutes=20,
            )
            order_b = Order(
                id="ORD-ISO-B",
                user_id=user_b.id,
                restaurant_id=restaurant.id,
                confirmation_id=conf_b.id,
                status="PLACED",
                total_paise=15000,
                delivery_address="Addr B",
                delivery_lat=12.97,
                delivery_lng=77.59,
                eta_minutes=20,
            )
            db.add_all([order_a, order_b])
            db.commit()

            # Scoped queries for User A must never return User B's records
            a_carts = db.scalars(select(Cart).where(Cart.user_id == user_a.id)).all()
            a_sessions = db.scalars(
                select(ConversationSession).where(ConversationSession.user_id == user_a.id)
            ).all()
            a_confs = db.scalars(
                select(OrderConfirmation).where(OrderConfirmation.user_id == user_a.id)
            ).all()
            a_orders = db.scalars(select(Order).where(Order.user_id == user_a.id)).all()

            assert [c.id for c in a_carts] == [cart_a.id]
            assert [s.id for s in a_sessions] == [sess_a.id]
            assert [c.id for c in a_confs] == [conf_a.id]
            assert [o.id for o in a_orders] == [order_a.id]

            # Direct lookup of User B's order/confirmation/session scoped to User A returns None
            assert db.scalar(
                select(Order).where(Order.id == order_b.id, Order.user_id == user_a.id)
            ) is None
            assert db.scalar(
                select(OrderConfirmation).where(
                    OrderConfirmation.confirmation_token == conf_b.confirmation_token,
                    OrderConfirmation.user_id == user_a.id,
                )
            ) is None
            assert db.scalar(
                select(ConversationSession).where(
                    ConversationSession.id == sess_b.id,
                    ConversationSession.user_id == user_a.id,
                )
            ) is None
