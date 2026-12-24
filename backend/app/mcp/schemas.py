"""Strict Pydantic v2 input schemas for the eight MCP tools (never accept user_id)."""

from __future__ import annotations

import math
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    field_validator,
    model_validator,
)

from app.db.enums import VegType


def _validate_finite_coord(value: float | None) -> float | None:
    if value is None:
        return None
    if not math.isfinite(value):
        raise ValueError("Coordinate must be a finite number")
    return round(float(value), 6)


class SearchRestaurantsInput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    city: str | None = None
    cuisine: str | None = None
    query: str | None = None
    open_only: StrictBool = True
    price_band: StrictInt | None = Field(default=None, ge=1, le=4)
    limit: StrictInt = Field(default=10, ge=1, le=100)
    max_eta: StrictInt | None = Field(default=None, ge=6)
    delivery_lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    delivery_lng: float | None = Field(default=None, ge=-180.0, le=180.0)
    session_id: UUID | None = None

    @field_validator("delivery_lat", "delivery_lng", mode="after")
    @classmethod
    def _validate_coords(cls, value: float | None) -> float | None:
        return _validate_finite_coord(value)

    @model_validator(mode="after")
    def _validate_paired_coords(self) -> "SearchRestaurantsInput":
        if (self.delivery_lat is None) != (self.delivery_lng is None):
            raise ValueError("Both delivery_lat and delivery_lng must be provided together")
        return self


class GetMenuInput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    restaurant_id: str = Field(min_length=1, max_length=16)
    apply_profile_filters: StrictBool = True
    veg_type: VegType | None = None
    jain_friendly: StrictBool | None = None
    max_spice: StrictInt | None = Field(default=None, ge=0, le=5)
    exclude_allergens: list[str] = Field(default_factory=list)
    session_id: UUID | None = None


class AddToCartInput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    dish_id: str = Field(min_length=1, max_length=16)
    quantity: StrictInt = Field(ge=1, le=20)
    session_id: UUID | None = None


class ViewCartInput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class PreviewOrderInput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    delivery_address: str | None = Field(default=None, max_length=500)
    delivery_lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    delivery_lng: float | None = Field(default=None, ge=-180.0, le=180.0)
    session_id: UUID | None = None

    @field_validator("delivery_lat", "delivery_lng", mode="after")
    @classmethod
    def _validate_coords(cls, value: float | None) -> float | None:
        return _validate_finite_coord(value)

    @model_validator(mode="after")
    def _validate_paired_coords(self) -> "PreviewOrderInput":
        if (self.delivery_lat is None) != (self.delivery_lng is None):
            raise ValueError("Both delivery_lat and delivery_lng must be provided together")
        return self


class PlaceOrderInput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    confirmation_token: str = Field(min_length=1, max_length=64)
    high_value_acknowledged: StrictBool = False
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=64)


class TrackOrderInput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    order_id: str = Field(min_length=1, max_length=24)


class CancelOrderInput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    order_id: str = Field(min_length=1, max_length=24)
    reason: str | None = Field(default=None, max_length=200)
