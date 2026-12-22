"""Pydantic v2 schemas for restaurant discovery and menu retrieval."""

import math

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.db.enums import VegType


class RestaurantSearchParams(BaseModel):
    """Query parameters for restaurant discovery."""

    model_config = ConfigDict(frozen=True)

    city: str | None = None
    cuisine: str | None = None
    query: str | None = None
    is_open: bool | None = True
    price_band: int | None = Field(default=None, ge=1, le=4)
    max_eta: int | None = Field(default=None, ge=6)
    delivery_lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    delivery_lng: float | None = Field(default=None, ge=-180.0, le=180.0)
    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0)

    @field_validator("delivery_lat", "delivery_lng", mode="after")
    @classmethod
    def _validate_finite_and_normalize(cls, value: float | None) -> float | None:
        if value is None:
            return None
        if not math.isfinite(value):
            raise ValueError("Coordinate must be a finite number")
        return round(float(value), 6)

    @model_validator(mode="after")
    def _validate_paired_coordinates(self) -> "RestaurantSearchParams":
        if (self.delivery_lat is None) != (self.delivery_lng is None):
            raise ValueError(
                "Both delivery_lat and delivery_lng must be provided together"
            )
        return self


class RestaurantSummary(BaseModel):
    """Restaurant search result item (omits untrusted description by default)."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    city: str
    cuisine: str
    lat: float
    lng: float
    rating: float
    open_hours: str
    is_open: bool
    price_band: int
    estimated_travel_minutes: int | None = None
    min_eta_minutes: int | None = None


class RestaurantListResponse(BaseModel):
    """Paginated restaurant search response."""

    items: list[RestaurantSummary]
    total: int = Field(ge=0)


class DishOut(BaseModel):
    """Dish representation with integer-paise pricing."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    restaurant_id: str
    name: str
    veg_type: VegType
    jain_friendly: bool
    spice_level: int = Field(ge=0, le=5)
    allergens: list[str]
    price_paise: int = Field(gt=0)
    prep_minutes: int = Field(gt=0)
    rating: float


class MenuResponse(BaseModel):
    """Restaurant details and filtered menu dishes."""

    restaurant: RestaurantSummary
    dishes: list[DishOut]
