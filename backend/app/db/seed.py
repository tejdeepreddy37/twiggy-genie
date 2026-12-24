"""Validated, idempotent PostgreSQL dataset seed loader for Twiggy Genie."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.db.enums import VegType
from app.db.models.catalog import Dish, Restaurant
from app.db.session import SessionLocal

DEFAULT_DATA_DIR = (
    Path(__file__).resolve().parents[3] / "data" / "extracted" / "twiggy_genie_v1"
)
EXPECTED_RESTAURANT_COUNT = 120
EXPECTED_DISH_COUNT = 3000
ALLOWED_ALLERGENS = frozenset(
    {"dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"}
)
_BATCH_SIZE = 500


class DatasetValidationError(ValueError):
    """Raised when dataset files or records fail pre-transaction validation."""


@dataclass(frozen=True)
class SeedResult:
    """Summary of an idempotent catalog seed run."""

    restaurants_upserted: int
    dishes_upserted: int


class RestaurantSeedRecord(BaseModel):
    """Validated restaurant record from restaurants.json."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=16)
    name: str = Field(min_length=1, max_length=200)
    city: str = Field(min_length=1, max_length=100)
    cuisine: str = Field(min_length=1, max_length=100)
    description: str
    lat: float
    lng: float
    rating: float = Field(ge=0.0, le=5.0)
    open_hours: str = Field(min_length=1, max_length=32)
    is_open: bool
    price_band: int = Field(ge=1, le=4)

    @field_validator("is_open", mode="before")
    @classmethod
    def _strict_bool(cls, value: Any) -> bool:
        if not isinstance(value, bool):
            raise ValueError("is_open must be a boolean")
        return value

    @field_validator("price_band", mode="before")
    @classmethod
    def _strict_int_price_band(cls, value: Any) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("price_band must be an integer")
        return value


class DishSeedRecord(BaseModel):
    """Validated dish record from dishes.json."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=16)
    restaurant_id: str = Field(min_length=1, max_length=16)
    name: str = Field(min_length=1, max_length=200)
    veg_type: VegType
    jain_friendly: bool
    spice_level: int = Field(ge=0, le=5)
    allergens: list[str]
    price: int = Field(gt=0)
    prep_minutes: int = Field(gt=0)
    rating: float = Field(ge=0.0, le=5.0)

    @field_validator("jain_friendly", mode="before")
    @classmethod
    def _strict_bool(cls, value: Any) -> bool:
        if not isinstance(value, bool):
            raise ValueError("jain_friendly must be a boolean")
        return value

    @field_validator("spice_level", "price", "prep_minutes", mode="before")
    @classmethod
    def _strict_int(cls, value: Any) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("field must be an integer")
        return value

    @field_validator("allergens", mode="before")
    @classmethod
    def _strict_allergen_list(cls, value: Any) -> list[str]:
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            raise ValueError("allergens must be a list of strings")
        unsupported = sorted(set(value) - ALLOWED_ALLERGENS)
        if unsupported:
            raise ValueError(f"unsupported allergen(s): {', '.join(unsupported)}")
        return value


def _load_json_list(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        raise DatasetValidationError(f"Dataset file not found: {path}")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise DatasetValidationError(f"Invalid JSON in {path.name}: {exc}") from exc
    if not isinstance(payload, list):
        raise DatasetValidationError(f"Expected JSON array in {path.name}")
    return payload


def load_and_validate_dataset(
    data_dir: Path,
) -> tuple[list[RestaurantSeedRecord], list[DishSeedRecord]]:
    """Load and validate all restaurants and dishes before opening a DB transaction."""
    if not data_dir.is_dir():
        raise DatasetValidationError(
            f"Dataset directory not found: {data_dir}. "
            "Expected official Twiggy Genie dataset under data/extracted/twiggy_genie_v1/."
        )
    raw_restaurants = _load_json_list(data_dir / "restaurants.json")
    raw_dishes = _load_json_list(data_dir / "dishes.json")

    if len(raw_restaurants) != EXPECTED_RESTAURANT_COUNT:
        raise DatasetValidationError(
            f"Expected {EXPECTED_RESTAURANT_COUNT} restaurants, got {len(raw_restaurants)}"
        )
    if len(raw_dishes) != EXPECTED_DISH_COUNT:
        raise DatasetValidationError(
            f"Expected {EXPECTED_DISH_COUNT} dishes, got {len(raw_dishes)}"
        )

    restaurants: list[RestaurantSeedRecord] = []
    restaurant_ids: set[str] = set()
    for idx, item in enumerate(raw_restaurants):
        try:
            record = RestaurantSeedRecord.model_validate(item)
        except Exception as exc:
            raise DatasetValidationError(
                f"Invalid restaurant record at index {idx}: {exc}"
            ) from exc
        if record.id in restaurant_ids:
            raise DatasetValidationError(f"Duplicate restaurant id: {record.id}")
        restaurant_ids.add(record.id)
        restaurants.append(record)

    dishes: list[DishSeedRecord] = []
    dish_ids: set[str] = set()
    for idx, item in enumerate(raw_dishes):
        try:
            record = DishSeedRecord.model_validate(item)
        except Exception as exc:
            raise DatasetValidationError(
                f"Invalid dish record at index {idx}: {exc}"
            ) from exc
        if record.id in dish_ids:
            raise DatasetValidationError(f"Duplicate dish id: {record.id}")
        if record.restaurant_id not in restaurant_ids:
            raise DatasetValidationError(
                f"Dish {record.id} references unknown restaurant_id {record.restaurant_id!r}"
            )
        dish_ids.add(record.id)
        dishes.append(record)

    return restaurants, dishes


def _upsert_restaurants(session: Session, records: list[RestaurantSeedRecord]) -> None:
    rows = [
        {
            "id": r.id,
            "name": r.name,
            "city": r.city,
            "cuisine": r.cuisine,
            "description": r.description,
            "lat": r.lat,
            "lng": r.lng,
            "rating": r.rating,
            "open_hours": r.open_hours,
            "is_open": r.is_open,
            "price_band": r.price_band,
        }
        for r in records
    ]
    for start in range(0, len(rows), _BATCH_SIZE):
        batch = rows[start : start + _BATCH_SIZE]
        stmt = pg_insert(Restaurant).values(batch)
        stmt = stmt.on_conflict_do_update(
            index_elements=[Restaurant.id],
            set_={
                "name": stmt.excluded.name,
                "city": stmt.excluded.city,
                "cuisine": stmt.excluded.cuisine,
                "description": stmt.excluded.description,
                "lat": stmt.excluded.lat,
                "lng": stmt.excluded.lng,
                "rating": stmt.excluded.rating,
                "open_hours": stmt.excluded.open_hours,
                "is_open": stmt.excluded.is_open,
                "price_band": stmt.excluded.price_band,
            },
        )
        session.execute(stmt)


def _upsert_dishes(session: Session, records: list[DishSeedRecord]) -> None:
    rows = [
        {
            "id": d.id,
            "restaurant_id": d.restaurant_id,
            "name": d.name,
            "veg_type": d.veg_type.value,
            "jain_friendly": d.jain_friendly,
            "spice_level": d.spice_level,
            "allergens": d.allergens,
            "price_paise": d.price * 100,
            "prep_minutes": d.prep_minutes,
            "rating": d.rating,
        }
        for d in records
    ]
    for start in range(0, len(rows), _BATCH_SIZE):
        batch = rows[start : start + _BATCH_SIZE]
        stmt = pg_insert(Dish).values(batch)
        stmt = stmt.on_conflict_do_update(
            index_elements=[Dish.id],
            set_={
                "restaurant_id": stmt.excluded.restaurant_id,
                "name": stmt.excluded.name,
                "veg_type": stmt.excluded.veg_type,
                "jain_friendly": stmt.excluded.jain_friendly,
                "spice_level": stmt.excluded.spice_level,
                "allergens": stmt.excluded.allergens,
                "price_paise": stmt.excluded.price_paise,
                "prep_minutes": stmt.excluded.prep_minutes,
                "rating": stmt.excluded.rating,
            },
        )
        session.execute(stmt)


def seed_catalog(
    session: Session,
    data_dir: Path | str | None = None,
) -> SeedResult:
    """Validate dataset files and atomically upsert restaurants and dishes."""
    resolved_dir = Path(data_dir) if data_dir is not None else DEFAULT_DATA_DIR
    restaurants, dishes = load_and_validate_dataset(resolved_dir)

    tx_ctx = session.begin_nested() if session.in_transaction() else session.begin()
    with tx_ctx:
        _upsert_restaurants(session, restaurants)
        _upsert_dishes(session, dishes)

    return SeedResult(
        restaurants_upserted=len(restaurants),
        dishes_upserted=len(dishes),
    )


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for seeding the catalog into the configured PostgreSQL database."""
    parser = argparse.ArgumentParser(description="Seed Twiggy Genie catalog into PostgreSQL.")
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=DEFAULT_DATA_DIR,
        help="Path to extracted twiggy_genie_v1 directory.",
    )
    parser.add_argument(
        "--confirm-db",
        type=str,
        default=None,
        help="Explicit target database name confirmation (must match SELECT current_database()).",
    )
    args = parser.parse_args(argv)

    try:
        with SessionLocal() as session:
            current_db = session.execute(text("SELECT current_database()")).scalar()
            session.rollback()
            print(f"Target database: {current_db}")
            if not args.confirm_db or args.confirm_db != current_db:
                print(
                    "Refusing to seed: --confirm-db is missing or does not match "
                    f"target database {current_db!r}.",
                    file=sys.stderr,
                )
                return 1
            result = seed_catalog(session, data_dir=args.data_dir)
    except Exception as exc:
        print(f"Seed failed ({exc.__class__.__name__}): {exc}", file=sys.stderr)
        return 1

    print(
        f"Seed succeeded: {result.restaurants_upserted} restaurants, "
        f"{result.dishes_upserted} dishes upserted."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
