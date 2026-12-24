"""Focused tests for SQLAlchemy 2.x ORM models, constraints, and PostgreSQL behavior."""

import uuid
from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import Integer, inspect, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import (
    Base,
    Cart,
    CartItem,
    ConversationMessage,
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

ALLOWED_TEST_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
REQUIRED_TEST_DATABASE = "twiggy_genie_test"

EXPECTED_TABLES = {
    "users",
    "user_profiles",
    "restaurants",
    "dishes",
    "carts",
    "cart_items",
    "conversation_sessions",
    "conversation_messages",
    "order_confirmations",
    "orders",
    "order_items",
}


def _assert_safe_test_connection(conn: Connection, target_engine: Engine) -> None:
    """Verify host and live PostgreSQL database without relying on Python assert."""
    if target_engine.url.host not in ALLOWED_TEST_HOSTS:
        raise RuntimeError(
            f"Refusing to run schema test on non-local host: {target_engine.url.host!r}"
        )
    current_db = conn.execute(text("SELECT current_database()")).scalar()
    if current_db != REQUIRED_TEST_DATABASE:
        raise RuntimeError(
            f"Refusing to run schema test on database {current_db!r}; "
            f"expected {REQUIRED_TEST_DATABASE!r}"
        )


@contextmanager
def _isolated_schema(
    target_engine: Engine,
    *,
    create_tables: bool = True,
) -> Generator[tuple[Connection, str], None, None]:
    """Create a uniquely named temporary schema, run DDL, and clean up safely."""
    schema_name = f"test_m12_{uuid.uuid4().hex[:12]}"
    if not schema_name.startswith("test_m12_") or schema_name == "public":
        raise RuntimeError(f"Refusing invalid temporary schema name: {schema_name!r}")

    with target_engine.connect() as conn:
        _assert_safe_test_connection(conn, target_engine)
        primary_exc: BaseException | None = None
        schema_created = False
        try:
            conn.execute(text(f'CREATE SCHEMA "{schema_name}"'))
            schema_created = True
            conn.execute(text(f'SET search_path TO "{schema_name}"'))
            conn.commit()
            if create_tables:
                Base.metadata.create_all(bind=conn)
                conn.commit()
            yield conn, schema_name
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


def _seed_base_entities(
    db: Session,
    *,
    restaurant_id: str = "R001",
    dish_id: str = "D0001",
    email: str | None = None,
) -> tuple[User, Restaurant, Dish, Cart]:
    """Insert a minimal valid user, profile, restaurant, dish, and cart."""
    user = User(
        email=email or f"user_{uuid.uuid4().hex[:8]}@example.com",
        password_hash="hashed-password",
    )
    profile = UserProfile(user=user, diet="veg", allergens=[])
    restaurant = Restaurant(
        id=restaurant_id,
        name="Test Kitchen",
        city="Bengaluru",
        cuisine="South Indian",
        description="Fresh dosas",
        lat=12.9716,
        lng=77.5946,
        rating=4.5,
        open_hours="09:00-22:00",
        is_open=True,
        price_band=2,
    )
    dish = Dish(
        id=dish_id,
        restaurant_id=restaurant_id,
        name="Masala Dosa",
        veg_type="veg",
        jain_friendly=False,
        spice_level=2,
        allergens=[],
        price_paise=18000,
        prep_minutes=15,
        rating=4.4,
    )
    cart = Cart(user=user, restaurant_id=restaurant_id)
    db.add_all([user, profile, restaurant, dish, cart])
    db.flush()
    return user, restaurant, dish, cart


def test_all_required_models_registered() -> None:
    """All 11 architecture tables are imported and registered on Base.metadata."""
    assert len(EXPECTED_TABLES) == 11
    assert set(Base.metadata.tables.keys()) == EXPECTED_TABLES
    assert User.__tablename__ == "users"
    assert UserProfile.__tablename__ == "user_profiles"
    assert Restaurant.__tablename__ == "restaurants"
    assert Dish.__tablename__ == "dishes"
    assert Cart.__tablename__ == "carts"
    assert CartItem.__tablename__ == "cart_items"
    assert ConversationSession.__tablename__ == "conversation_sessions"
    assert ConversationMessage.__tablename__ == "conversation_messages"
    assert OrderConfirmation.__tablename__ == "order_confirmations"
    assert Order.__tablename__ == "orders"
    assert OrderItem.__tablename__ == "order_items"


def test_foreign_keys_and_relationships() -> None:
    """Foreign keys and ORM relationships match ARCHITECTURE.md."""
    tables = Base.metadata.tables

    def fk_targets(table_name: str) -> set[str]:
        return {fk.target_fullname for fk in tables[table_name].foreign_keys}

    assert fk_targets("user_profiles") == {"users.id"}
    assert fk_targets("dishes") == {"restaurants.id"}
    assert fk_targets("carts") == {"users.id", "restaurants.id"}
    assert fk_targets("cart_items") == {"carts.id", "dishes.id"}
    assert fk_targets("conversation_sessions") == {"users.id"}
    assert fk_targets("order_confirmations") == {
        "users.id",
        "carts.id",
        "conversation_sessions.id",
    }
    assert fk_targets("orders") == {
        "users.id",
        "restaurants.id",
        "order_confirmations.id",
    }
    assert fk_targets("order_items") == {"orders.id", "dishes.id"}

    assert Order.confirmation.property.mapper.class_ is OrderConfirmation
    assert OrderConfirmation.order.property.mapper.class_ is Order
    assert Cart.items.property.mapper.class_ is CartItem
    assert Restaurant.dishes.property.mapper.class_ is Dish


def test_unique_constraints_and_indexes() -> None:
    """Required unique constraints and indexes exist."""
    tables = Base.metadata.tables

    assert tables["users"].c.email.unique is True
    assert tables["carts"].c.user_id.unique is True
    assert tables["order_confirmations"].c.confirmation_token.unique is True
    assert tables["orders"].c.confirmation_id.unique is True
    assert tables["orders"].c.idempotency_key.unique is True

    cart_item_uniques = {
        tuple(c.columns.keys())
        for c in tables["cart_items"].constraints
        if c.__class__.__name__ == "UniqueConstraint"
    }
    assert ("cart_id", "dish_id") in cart_item_uniques

    assert tables["dishes"].c.restaurant_id.index is True
    assert tables["orders"].c.user_id.index is True
    assert tables["order_confirmations"].c.user_id.index is True

    restaurant_indexes = {
        idx.name: [col.name for col in idx.columns]
        for idx in tables["restaurants"].indexes
    }
    assert restaurant_indexes.get("ix_restaurants_city_rating") == ["city", "rating"]
    assert restaurant_indexes.get("ix_restaurants_cuisine") == ["cuisine"]

    cart_restaurant_fks = [
        fk
        for fk in tables["carts"].foreign_keys
        if fk.target_fullname == "restaurants.id"
    ]
    assert len(cart_restaurant_fks) == 1
    assert cart_restaurant_fks[0].ondelete == "RESTRICT"


def test_monetary_and_jsonb_column_types() -> None:
    """All 6 monetary columns use exact Integer (paise) and JSON fields use JSONB."""
    tables = Base.metadata.tables
    monetary_columns = [
        tables["user_profiles"].c.default_budget_paise,
        tables["dishes"].c.price_paise,
        tables["conversation_sessions"].c.max_budget_paise,
        tables["order_confirmations"].c.total_paise,
        tables["orders"].c.total_paise,
        tables["order_items"].c.unit_price_paise,
    ]
    assert len(monetary_columns) == 6
    for col in monetary_columns:
        assert type(col.type) is Integer, (
            f"{col.table.name}.{col.name} must be exact Integer, got {type(col.type).__name__}"
        )

    assert isinstance(tables["user_profiles"].c.allergens.type, JSONB)
    assert isinstance(tables["dishes"].c.allergens.type, JSONB)
    assert isinstance(tables["conversation_sessions"].c.extra_allergens.type, JSONB)
    assert isinstance(tables["order_confirmations"].c.effective_restrictions.type, JSONB)
    assert isinstance(tables["order_confirmations"].c.snapshot_payload.type, JSONB)


def test_nullability_rules() -> None:
    """Critical nullable and non-nullable rules match the architecture."""
    tables = Base.metadata.tables

    assert tables["users"].c.email.nullable is False
    assert tables["user_profiles"].c.default_budget_paise.nullable is True
    assert tables["carts"].c.restaurant_id.nullable is True
    assert tables["conversation_sessions"].c.effective_diet.nullable is True
    assert tables["order_confirmations"].c.session_id.nullable is True
    assert tables["order_confirmations"].c.session_version.nullable is True
    assert tables["order_confirmations"].c.high_value_ack_granted_at.nullable is True
    assert tables["order_confirmations"].c.used_at.nullable is True
    assert tables["order_confirmations"].c.snapshot_hash.nullable is False
    assert tables["orders"].c.idempotency_key.nullable is True


def test_metadata_creates_schema_in_isolated_test_schema() -> None:
    """Verify Base.metadata creates all 10 tables in an isolated schema without touching public."""
    with engine.connect() as baseline_conn:
        public_tables_before = set(inspect(baseline_conn).get_table_names(schema="public"))

    with _isolated_schema(engine) as (conn, schema_name):
        inspector = inspect(conn)
        assert set(inspector.get_table_names(schema=schema_name)) == EXPECTED_TABLES
        assert any(
            fk["referred_table"] == "restaurants"
            and fk["options"].get("ondelete") == "RESTRICT"
            for fk in inspector.get_foreign_keys("carts", schema=schema_name)
        )
        assert {
            idx["name"]
            for idx in inspector.get_indexes("restaurants", schema=schema_name)
        } >= {"ix_restaurants_city_rating", "ix_restaurants_cuisine"}
        assert set(inspector.get_table_names(schema="public")) == public_tables_before


def test_isolated_schema_cleans_up_after_failure() -> None:
    """Temporary schema is dropped and original exception is preserved on failure."""
    captured_schema: str | None = None
    with pytest.raises(RuntimeError, match="deliberate failure"):
        with _isolated_schema(engine) as (conn, schema_name):
            captured_schema = schema_name
            # Trigger an aborted transaction in PostgreSQL before raising
            with pytest.raises(IntegrityError):
                conn.execute(text("INSERT INTO users (id, email, password_hash) VALUES (NULL, NULL, NULL)"))
            raise RuntimeError("deliberate failure")

    assert captured_schema is not None
    with engine.connect() as verify_conn:
        exists = verify_conn.execute(
            text("SELECT 1 FROM information_schema.schemata WHERE schema_name = :s"),
            {"s": captured_schema},
        ).scalar()
        assert exists is None


def test_isolated_schema_cleans_up_when_setup_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Temporary schema is dropped and original exception is preserved if setup DDL fails."""

    def _fail_create_all(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("simulated setup DDL failure")

    monkeypatch.setattr(Base.metadata, "create_all", _fail_create_all)

    with pytest.raises(RuntimeError, match="simulated setup DDL failure"):
        with _isolated_schema(engine):
            pass  # pragma: no cover

    with engine.connect() as verify_conn:
        leftover = verify_conn.execute(
            text("SELECT schema_name FROM information_schema.schemata WHERE schema_name LIKE 'test_m12_%'")
        ).fetchall()
        assert leftover == []


def test_jsonb_shape_constraints_enforced_in_postgres() -> None:
    """JSONB array/object CHECK constraints allow valid empty values and reject wrong shapes/null."""
    now = datetime.now(timezone.utc)
    with _isolated_schema(engine) as (conn, _schema):
        with Session(bind=conn) as db:
            user, _restaurant, _dish, cart = _seed_base_entities(db)
            db.commit()

            # Valid empty array on ConversationSession and valid empty object on OrderConfirmation
            sess = ConversationSession(
                user_id=user.id,
                extra_allergens=[],
                expires_at=now + timedelta(minutes=30),
            )
            conf = OrderConfirmation(
                confirmation_token="tok_valid_empty",
                user_id=user.id,
                cart_id=cart.id,
                cart_version=1,
                profile_version=1,
                effective_restrictions={},
                snapshot_hash="a" * 64,
                snapshot_payload={},
                total_paise=18000,
                expires_at=now + timedelta(minutes=5),
            )
            db.add_all([sess, conf])
            db.commit()

            # Wrong shape: object in UserProfile.allergens (expects array)
            bad_user = User(email="bad_shape@example.com", password_hash="x")
            db.add(bad_user)
            db.flush()
            db.add(UserProfile(user_id=bad_user.id, allergens={"peanut": True}))  # type: ignore[arg-type]
            with pytest.raises(IntegrityError):
                db.flush()
            db.rollback()

            # JSON null in Dish.allergens
            with pytest.raises(IntegrityError):
                db.execute(
                    text(
                        "INSERT INTO dishes (id, restaurant_id, name, veg_type, jain_friendly, "
                        "spice_level, allergens, price_paise, prep_minutes, rating) "
                        "VALUES ('D9999', 'R001', 'Bad Dish', 'veg', false, 1, 'null'::jsonb, 10000, 10, 4.0)"
                    )
                )
            db.rollback()

            # Wrong shape: array in OrderConfirmation.snapshot_payload (expects object)
            db.add(
                OrderConfirmation(
                    confirmation_token="tok_bad_payload",
                    user_id=user.id,
                    cart_id=cart.id,
                    cart_version=1,
                    profile_version=1,
                    effective_restrictions={},
                    snapshot_hash="b" * 64,
                    snapshot_payload=["not", "an", "object"],  # type: ignore[arg-type]
                    total_paise=18000,
                    expires_at=now + timedelta(minutes=5),
                )
            )
            with pytest.raises(IntegrityError):
                db.flush()
            db.rollback()

            # Wrong shape: object in ConversationSession.extra_allergens (expects array)
            db.add(
                ConversationSession(
                    user_id=user.id,
                    extra_allergens={"peanut": True},  # type: ignore[arg-type]
                    expires_at=now + timedelta(minutes=30),
                )
            )
            with pytest.raises(IntegrityError):
                db.flush()
            db.rollback()

            # Wrong shape: array in OrderConfirmation.effective_restrictions (expects object)
            db.add(
                OrderConfirmation(
                    confirmation_token="tok_bad_restrictions",
                    user_id=user.id,
                    cart_id=cart.id,
                    cart_version=1,
                    profile_version=1,
                    effective_restrictions=["peanut"],  # type: ignore[arg-type]
                    snapshot_hash="c" * 64,
                    snapshot_payload={},
                    total_paise=18000,
                    expires_at=now + timedelta(minutes=5),
                )
            )
            with pytest.raises(IntegrityError):
                db.flush()
            db.rollback()


def test_order_confirmation_session_binding_constraint() -> None:
    """OrderConfirmation requires session_id and session_version to be both NULL or both non-NULL."""
    now = datetime.now(timezone.utc)
    with _isolated_schema(engine) as (conn, _schema):
        with Session(bind=conn) as db:
            user, _restaurant, _dish, cart = _seed_base_entities(db)
            sess = ConversationSession(
                user_id=user.id,
                effective_diet="veg",
                extra_allergens=["peanut"],
                version=2,
                expires_at=now + timedelta(minutes=30),
            )
            db.add(sess)
            db.commit()

            # Valid: both NULL
            db.add(
                OrderConfirmation(
                    confirmation_token="tok_no_session",
                    user_id=user.id,
                    cart_id=cart.id,
                    cart_version=1,
                    profile_version=1,
                    session_id=None,
                    session_version=None,
                    effective_restrictions={"diet": "veg"},
                    snapshot_hash="c" * 64,
                    snapshot_payload={"total_paise": 18000},
                    total_paise=18000,
                    expires_at=now + timedelta(minutes=5),
                )
            )
            # Valid: both non-NULL
            db.add(
                OrderConfirmation(
                    confirmation_token="tok_with_session",
                    user_id=user.id,
                    cart_id=cart.id,
                    cart_version=1,
                    profile_version=1,
                    session_id=sess.id,
                    session_version=sess.version,
                    effective_restrictions={"diet": "veg", "allergens": ["peanut"]},
                    snapshot_hash="d" * 64,
                    snapshot_payload={"total_paise": 18000},
                    total_paise=18000,
                    expires_at=now + timedelta(minutes=5),
                )
            )
            db.commit()

            # Invalid: session_id set without session_version
            db.add(
                OrderConfirmation(
                    confirmation_token="tok_half_1",
                    user_id=user.id,
                    cart_id=cart.id,
                    cart_version=1,
                    profile_version=1,
                    session_id=sess.id,
                    session_version=None,
                    effective_restrictions={},
                    snapshot_hash="e" * 64,
                    snapshot_payload={},
                    total_paise=18000,
                    expires_at=now + timedelta(minutes=5),
                )
            )
            with pytest.raises(IntegrityError):
                db.flush()
            db.rollback()

            # Invalid: session_version set without session_id
            db.add(
                OrderConfirmation(
                    confirmation_token="tok_half_2",
                    user_id=user.id,
                    cart_id=cart.id,
                    cart_version=1,
                    profile_version=1,
                    session_id=None,
                    session_version=2,
                    effective_restrictions={},
                    snapshot_hash="f" * 64,
                    snapshot_payload={},
                    total_paise=18000,
                    expires_at=now + timedelta(minutes=5),
                )
            )
            with pytest.raises(IntegrityError):
                db.flush()
            db.rollback()


def test_postgres_check_unique_cascade_and_restrict_constraints() -> None:
    """Verify CHECK, UNIQUE, ON DELETE CASCADE, and ON DELETE RESTRICT in PostgreSQL."""
    now = datetime.now(timezone.utc)
    with _isolated_schema(engine) as (conn, _schema):
        with Session(bind=conn) as db:
            user, restaurant, dish, cart = _seed_base_entities(db)
            db.commit()

            # CHECK constraint: invalid CartItem quantity <= 0
            db.add(CartItem(cart_id=cart.id, dish_id=dish.id, quantity=0))
            with pytest.raises(IntegrityError):
                db.flush()
            db.rollback()

            # CHECK constraint: invalid UserProfile diet
            bad_diet_user = User(email="diet_check@example.com", password_hash="x")
            db.add(bad_diet_user)
            db.flush()
            db.add(UserProfile(user_id=bad_diet_user.id, diet="keto"))
            with pytest.raises(IntegrityError):
                db.flush()
            db.rollback()

            # UNIQUE(cart_id, dish_id)
            db.add(CartItem(cart_id=cart.id, dish_id=dish.id, quantity=1))
            db.commit()
            db.add(CartItem(cart_id=cart.id, dish_id=dish.id, quantity=2))
            with pytest.raises(IntegrityError):
                db.flush()
            db.rollback()

            # ON DELETE RESTRICT: Restaurant referenced by Cart/Dish cannot be deleted
            with pytest.raises(IntegrityError):
                db.execute(text("DELETE FROM restaurants WHERE id = :rid"), {"rid": restaurant.id})
            db.rollback()

            # Confirmation + Order + UNIQUE(orders.confirmation_id)
            conf = OrderConfirmation(
                confirmation_token="tok_order_1",
                user_id=user.id,
                cart_id=cart.id,
                cart_version=1,
                profile_version=1,
                effective_restrictions={"diet": "veg"},
                snapshot_hash="1" * 64,
                snapshot_payload={"total_paise": 18000},
                total_paise=18000,
                expires_at=now + timedelta(minutes=5),
            )
            db.add(conf)
            db.flush()

            order = Order(
                id="ORD-0001",
                user_id=user.id,
                restaurant_id=restaurant.id,
                confirmation_id=conf.id,
                status="PLACED",
                total_paise=18000,
                delivery_address="MG Road, Bengaluru",
                delivery_lat=12.9716,
                delivery_lng=77.5946,
                eta_minutes=25,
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

            # Duplicate orders.confirmation_id rejected
            db.add(
                Order(
                    id="ORD-0002",
                    user_id=user.id,
                    restaurant_id=restaurant.id,
                    confirmation_id=conf.id,
                    status="PLACED",
                    total_paise=18000,
                    delivery_address="MG Road, Bengaluru",
                    delivery_lat=12.9716,
                    delivery_lng=77.5946,
                    eta_minutes=25,
                )
            )
            with pytest.raises(IntegrityError):
                db.flush()
            db.rollback()

            # ON DELETE RESTRICT: User with historical order cannot be deleted
            with pytest.raises(IntegrityError):
                db.execute(text("DELETE FROM users WHERE id = :uid"), {"uid": user.id})
            db.rollback()

            # ON DELETE CASCADE: Order -> OrderItem
            order_id = order.id
            db.execute(text("DELETE FROM orders WHERE id = :oid"), {"oid": order_id})
            db.commit()
            remaining_order_items = db.execute(
                text("SELECT count(*) FROM order_items WHERE order_id = :oid"),
                {"oid": order_id},
            ).scalar()
            assert remaining_order_items == 0

            # ON DELETE CASCADE: Cart -> CartItem (using a cart without confirmations)
            cascade_user = User(email="cascade_cart@example.com", password_hash="x")
            db.add(cascade_user)
            db.flush()
            cascade_cart = Cart(user_id=cascade_user.id, restaurant_id=restaurant.id)
            db.add(cascade_cart)
            db.flush()
            db.add(CartItem(cart_id=cascade_cart.id, dish_id=dish.id, quantity=2))
            db.commit()

            cascade_cart_id = cascade_cart.id
            db.execute(text("DELETE FROM carts WHERE id = :cid"), {"cid": cascade_cart_id})
            db.commit()
            remaining_cart_items = db.execute(
                text("SELECT count(*) FROM cart_items WHERE cart_id = :cid"),
                {"cid": cascade_cart_id},
            ).scalar()
            assert remaining_cart_items == 0
