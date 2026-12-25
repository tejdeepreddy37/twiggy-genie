"""Isolated PostgreSQL integration test for Alembic migrations."""

import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Dish, Restaurant, User, UserProfile
from app.db.session import engine

ALLOWED_TEST_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
REQUIRED_TEST_DATABASE = "twiggy_genie_test"
EXPECTED_REVISION = "c2b2c3d4e5f7"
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


def test_alembic_upgrade_head_in_isolated_schema(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Run actual alembic upgrade head in an isolated schema and verify ORM usability."""
    if engine.url.host not in ALLOWED_TEST_HOSTS:
        raise RuntimeError(f"Refusing non-local host: {engine.url.host!r}")

    schema_name = f"test_mig_{uuid.uuid4().hex[:12]}"
    backend_dir = Path(__file__).resolve().parents[1]
    alembic_cfg = Config(str(backend_dir / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(backend_dir / "alembic"))

    base_url = engine.url.render_as_string(hide_password=False)
    separator = "&" if "?" in base_url else "?"
    isolated_url = f"{base_url}{separator}options=-csearch_path%3D{schema_name}"

    with engine.connect() as admin_conn:
        current_db = admin_conn.execute(text("SELECT current_database()")).scalar()
        if current_db != REQUIRED_TEST_DATABASE:
            raise RuntimeError(
                f"Refusing database {current_db!r}; expected {REQUIRED_TEST_DATABASE!r}"
            )

        primary_exc: BaseException | None = None
        schema_created = False
        try:
            admin_conn.execute(text(f'CREATE SCHEMA "{schema_name}"'))
            admin_conn.commit()
            schema_created = True

            monkeypatch.setenv("DATABASE_URL", isolated_url)
            get_settings.cache_clear()

            command.upgrade(alembic_cfg, "head")

            mig_engine = create_engine(isolated_url)
            try:
                with mig_engine.connect() as mig_conn:
                    applied_rev = mig_conn.execute(
                        text(f'SELECT version_num FROM "{schema_name}".alembic_version')
                    ).scalar()
                    assert applied_rev == EXPECTED_REVISION

                    tables = set(inspect(mig_conn).get_table_names(schema=schema_name))
                    assert EXPECTED_TABLES.issubset(tables)

                    # Verify migration-created schema is usable by the ORM
                    with Session(bind=mig_conn) as db:
                        user = User(email="mig_user@example.com", password_hash="hashed")
                        profile = UserProfile(user=user, diet="veg", allergens=[])
                        restaurant = Restaurant(
                            id="R801",
                            name="Migration Bistro",
                            city="Bengaluru",
                            cuisine="South Indian",
                            description="Test",
                            lat=12.97,
                            lng=77.59,
                            rating=4.5,
                            open_hours="09:00-22:00",
                            is_open=True,
                            price_band=2,
                        )
                        dish = Dish(
                            id="D8001",
                            restaurant_id="R801",
                            name="Migration Dosa",
                            veg_type="veg",
                            jain_friendly=True,
                            spice_level=2,
                            allergens=[],
                            price_paise=12000,
                            prep_minutes=15,
                            rating=4.3,
                        )
                        db.add_all([user, profile, restaurant, dish])
                        db.commit()

                        loaded = db.get(Dish, "D8001")
                        assert loaded is not None
                        assert loaded.restaurant.name == "Migration Bistro"
            finally:
                mig_engine.dispose()
        except BaseException as exc:
            primary_exc = exc
            raise
        finally:
            get_settings.cache_clear()
            try:
                admin_conn.rollback()
                if schema_created:
                    admin_conn.execute(
                        text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE')
                    )
                admin_conn.commit()
            except Exception:
                if primary_exc is None:
                    raise
