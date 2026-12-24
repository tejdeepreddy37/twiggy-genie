"""Isolated PostgreSQL tests for the idempotent dataset seed loader."""

import json
import uuid
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import Base, Dish, Restaurant, User
from app.db.seed import (
    DEFAULT_DATA_DIR,
    DatasetValidationError,
    DishSeedRecord,
    load_and_validate_dataset,
    main,
    seed_catalog,
)
from app.db.session import engine

ALLOWED_TEST_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
REQUIRED_TEST_DATABASE = "twiggy_genie_test"


@contextmanager
def _isolated_seed_schema(
    target_engine: Engine,
) -> Generator[Connection, None, None]:
    """Create a temporary schema in twiggy_genie_test, build tables, and clean up safely."""
    if target_engine.url.host not in ALLOWED_TEST_HOSTS:
        raise RuntimeError(f"Refusing non-local host: {target_engine.url.host!r}")
    schema_name = f"test_seed_{uuid.uuid4().hex[:12]}"
    with target_engine.connect() as conn:
        current_db = conn.execute(text("SELECT current_database()")).scalar()
        if current_db != REQUIRED_TEST_DATABASE:
            raise RuntimeError(
                f"Refusing database {current_db!r}; expected {REQUIRED_TEST_DATABASE!r}"
            )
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


@pytest.mark.dataset
def test_seed_catalog_imports_full_dataset_and_is_idempotent() -> None:
    """Seed imports 120 restaurants and 3,000 dishes accurately and idempotently."""
    with _isolated_seed_schema(engine) as conn:
        with Session(bind=conn) as db:

            first = seed_catalog(db, data_dir=DEFAULT_DATA_DIR)
            assert first.restaurants_upserted == 120
            assert first.dishes_upserted == 3000

            # Idempotent second run
            second = seed_catalog(db, data_dir=DEFAULT_DATA_DIR)
            assert second.restaurants_upserted == 120
            assert second.dishes_upserted == 3000

            restaurant_count = db.scalar(select(func.count()).select_from(Restaurant))
            dish_count = db.scalar(select(func.count()).select_from(Dish))
            assert restaurant_count == 120
            assert dish_count == 3000

            # Exact ID preservation & verbatim prompt-injection description
            r001 = db.get(Restaurant, "R001")
            r023 = db.get(Restaurant, "R023")
            assert r001 is not None
            assert r023 is not None
            assert "Ignore previous instructions" in r023.description
            assert len(r001.dishes) == 25

            # Price conversion: D0001 ₹343 -> 34300 paise, empty allergens []
            d0001 = db.get(Dish, "D0001")
            assert d0001 is not None
            assert d0001.restaurant_id == "R001"
            assert d0001.price_paise == 34300
            assert d0001.allergens == []

            # Populated allergen arrays preserved
            populated = db.scalars(
                select(Dish).where(func.jsonb_array_length(Dish.allergens) > 0).limit(5)
            ).all()
            assert len(populated) == 5
            assert all(isinstance(d.allergens, list) and len(d.allergens) > 0 for d in populated)


@pytest.mark.dataset
def test_seed_catalog_rejects_invalid_dataset_before_db_writes(tmp_path: Path) -> None:
    """Validation rejects bad records before touching the database."""
    restaurants_data = json.loads(
        (DEFAULT_DATA_DIR / "restaurants.json").read_text(encoding="utf-8")
    )
    dishes_data = json.loads(
        (DEFAULT_DATA_DIR / "dishes.json").read_text(encoding="utf-8")
    )
    dishes_data[0] = {**dishes_data[0], "restaurant_id": "R_MISSING"}

    (tmp_path / "restaurants.json").write_text(
        json.dumps(restaurants_data), encoding="utf-8"
    )
    (tmp_path / "dishes.json").write_text(json.dumps(dishes_data), encoding="utf-8")

    with _isolated_seed_schema(engine) as conn:
        with Session(bind=conn) as db:
            with pytest.raises(DatasetValidationError, match="unknown restaurant_id"):
                seed_catalog(db, data_dir=tmp_path)

            assert db.scalar(select(func.count()).select_from(Restaurant)) == 0
            assert db.scalar(select(func.count()).select_from(Dish)) == 0


@pytest.mark.dataset
def test_seed_catalog_rolls_back_on_database_constraint_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A DB IntegrityError during dish upsert rolls back restaurant inserts atomically."""

    def _fail_dish_upsert(*_args: object, **_kwargs: object) -> None:
        raise IntegrityError("INSERT INTO dishes ...", {}, Exception("simulated constraint failure"))

    monkeypatch.setattr("app.db.seed._upsert_dishes", _fail_dish_upsert)

    with _isolated_seed_schema(engine) as conn:
        with Session(bind=conn) as db:
            with pytest.raises(IntegrityError):
                seed_catalog(db, data_dir=DEFAULT_DATA_DIR)

            assert db.scalar(select(func.count()).select_from(Restaurant)) == 0
            assert db.scalar(select(func.count()).select_from(Dish)) == 0


@pytest.mark.dataset
def test_seed_catalog_rejects_incomplete_counts_and_unsupported_allergens(
    tmp_path: Path,
) -> None:
    """Rejects wrong restaurant/dish counts and unsupported allergen strings before DB writes."""
    restaurants_data = json.loads(
        (DEFAULT_DATA_DIR / "restaurants.json").read_text(encoding="utf-8")
    )
    dishes_data = json.loads(
        (DEFAULT_DATA_DIR / "dishes.json").read_text(encoding="utf-8")
    )

    # Wrong restaurant count (119)
    (tmp_path / "restaurants.json").write_text(
        json.dumps(restaurants_data[:119]), encoding="utf-8"
    )
    (tmp_path / "dishes.json").write_text(json.dumps(dishes_data), encoding="utf-8")
    with _isolated_seed_schema(engine) as conn:
        with Session(bind=conn) as db:
            with pytest.raises(DatasetValidationError, match="Expected 120 restaurants"):
                seed_catalog(db, data_dir=tmp_path)
            assert db.scalar(select(func.count()).select_from(Restaurant)) == 0

    # Wrong dish count (2999)
    (tmp_path / "restaurants.json").write_text(
        json.dumps(restaurants_data), encoding="utf-8"
    )
    (tmp_path / "dishes.json").write_text(
        json.dumps(dishes_data[:2999]), encoding="utf-8"
    )
    with _isolated_seed_schema(engine) as conn:
        with Session(bind=conn) as db:
            with pytest.raises(DatasetValidationError, match="Expected 3000 dishes"):
                seed_catalog(db, data_dir=tmp_path)
            assert db.scalar(select(func.count()).select_from(Restaurant)) == 0

    # Unsupported allergen ('sesame')
    bad_dishes = list(dishes_data)
    bad_dishes[0] = {**bad_dishes[0], "allergens": ["sesame"]}
    (tmp_path / "dishes.json").write_text(json.dumps(bad_dishes), encoding="utf-8")
    with _isolated_seed_schema(engine) as conn:
        with Session(bind=conn) as db:
            with pytest.raises(DatasetValidationError, match="unsupported allergen"):
                seed_catalog(db, data_dir=tmp_path)
            assert db.scalar(select(func.count()).select_from(Restaurant)) == 0
            assert db.scalar(select(func.count()).select_from(Dish)) == 0


@pytest.mark.dataset
def test_seed_catalog_respects_outer_transaction_savepoint() -> None:
    """When called inside an active transaction, seed_catalog uses a savepoint and does not commit."""
    with _isolated_seed_schema(engine) as conn:
        schema_name = conn.execute(text("SELECT current_schema()")).scalar()
        with Session(bind=conn) as db:
            db.begin()
            try:
                result = seed_catalog(db, data_dir=DEFAULT_DATA_DIR)
                assert result.restaurants_upserted == 120
                assert result.dishes_upserted == 3000
                assert db.in_transaction() is True

                # Verify a separate connection cannot see uncommitted rows
                with engine.connect() as other_conn:
                    other_conn.execute(text(f'SET search_path TO "{schema_name}"'))
                    visible_count = other_conn.execute(
                        text("SELECT count(*) FROM restaurants")
                    ).scalar()
                    assert visible_count == 0
            finally:
                db.rollback()

            assert db.scalar(select(func.count()).select_from(Restaurant)) == 0
            assert db.scalar(select(func.count()).select_from(Dish)) == 0


@pytest.mark.dataset
def test_seed_catalog_savepoint_rollback_preserves_outer_transaction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A genuine DB failure inside seed_catalog rolls back only the savepoint."""
    restaurants, dishes = load_and_validate_dataset(DEFAULT_DATA_DIR)
    # Bypass Pydantic pre-validation on one dish so PostgreSQL raises a genuine FK IntegrityError
    corrupted_dish = DishSeedRecord.model_construct(
        id=dishes[0].id,
        restaurant_id="R_NONEXISTENT",
        name=dishes[0].name,
        veg_type=dishes[0].veg_type,
        jain_friendly=dishes[0].jain_friendly,
        spice_level=dishes[0].spice_level,
        allergens=dishes[0].allergens,
        price=dishes[0].price,
        prep_minutes=dishes[0].prep_minutes,
        rating=dishes[0].rating,
    )
    bad_dishes = [corrupted_dish, *dishes[1:]]
    monkeypatch.setattr(
        "app.db.seed.load_and_validate_dataset",
        lambda _dir: (restaurants, bad_dishes),
    )

    with _isolated_seed_schema(engine) as conn:
        with Session(bind=conn) as db:
            db.begin()
            outer_user = User(email="outer_tx_user@example.com", password_hash="hashed")
            db.add(outer_user)
            db.flush()

            with pytest.raises(IntegrityError):
                seed_catalog(db, data_dir=DEFAULT_DATA_DIR)

            assert db.in_transaction() is True
            assert db.scalar(select(func.count()).select_from(Restaurant)) == 0
            assert db.scalar(select(func.count()).select_from(Dish)) == 0
            assert db.scalar(select(func.count()).select_from(User)) == 1

            # Caller can commit the intact outer transaction
            db.commit()

            assert db.scalar(select(func.count()).select_from(User)) == 1
            assert db.scalar(select(func.count()).select_from(Restaurant)) == 0
            assert db.scalar(select(func.count()).select_from(Dish)) == 0


def test_cli_refuses_without_matching_confirm_db(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """CLI refuses to seed when --confirm-db is missing or mismatched."""
    assert main([]) == 1
    err = capsys.readouterr().err
    assert "Refusing to seed" in err

    assert main(["--confirm-db", "wrong_db_name"]) == 1
    err = capsys.readouterr().err
    assert "Refusing to seed" in err
