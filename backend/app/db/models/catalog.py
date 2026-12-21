"""Restaurant and Dish catalog ORM models."""

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class Restaurant(Base):
    """Seeded restaurant entity preserving competition IDs (R001-R120)."""

    __tablename__ = "restaurants"
    __table_args__ = (
        CheckConstraint(
            "price_band >= 1 AND price_band <= 4",
            name="ck_restaurants_price_band",
        ),
        Index("ix_restaurants_city_rating", "city", "rating"),
        Index("ix_restaurants_cuisine", "cuisine"),
    )

    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    city: Mapped[str] = mapped_column(String(100), nullable=False)
    cuisine: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lng: Mapped[float] = mapped_column(Float, nullable=False)
    rating: Mapped[float] = mapped_column(Float, nullable=False)
    open_hours: Mapped[str] = mapped_column(String(32), nullable=False)
    is_open: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    price_band: Mapped[int] = mapped_column(SmallInteger, nullable=False)

    dishes: Mapped[list["Dish"]] = relationship(
        back_populates="restaurant",
        passive_deletes=True,
    )


class Dish(Base):
    """Seeded dish entity preserving competition IDs (D0001-D3000)."""

    __tablename__ = "dishes"
    __table_args__ = (
        CheckConstraint(
            "veg_type IN ('veg', 'egg', 'nonveg')",
            name="ck_dishes_veg_type",
        ),
        CheckConstraint(
            "spice_level >= 0 AND spice_level <= 5",
            name="ck_dishes_spice_level",
        ),
        CheckConstraint(
            "price_paise > 0",
            name="ck_dishes_price_paise",
        ),
        CheckConstraint(
            "prep_minutes > 0",
            name="ck_dishes_prep_minutes",
        ),
        CheckConstraint(
            "jsonb_typeof(allergens) = 'array'",
            name="ck_dishes_allergens_array",
        ),
    )

    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(
        String(16),
        ForeignKey("restaurants.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    veg_type: Mapped[str] = mapped_column(String(16), nullable=False)
    jain_friendly: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    spice_level: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    allergens: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    price_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    prep_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    rating: Mapped[float] = mapped_column(Float, nullable=False)

    restaurant: Mapped["Restaurant"] = relationship(back_populates="dishes")
