"""Pydantic v2 schemas for cart requests and responses."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from app.db.enums import VegType


class AddToCartRequest(BaseModel):
    """Request payload for adding a dish to the user's cart."""

    model_config = ConfigDict(frozen=True)

    dish_id: str = Field(min_length=1, max_length=16)
    quantity: StrictInt = Field(ge=1, le=20)


class UpdateCartItemRequest(BaseModel):
    """Request payload for updating a cart item's quantity (0 removes)."""

    model_config = ConfigDict(frozen=True)

    quantity: StrictInt = Field(ge=0, le=20)


class CartRestaurantBrief(BaseModel):
    """Summary of the restaurant associated with an active cart."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    city: str
    is_open: bool


class CartItemOut(BaseModel):
    """Serialized cart line item with integer-paise pricing."""

    model_config = ConfigDict(from_attributes=True)

    dish_id: str
    name: str
    veg_type: VegType
    jain_friendly: bool
    spice_level: int = Field(ge=0, le=5)
    allergens: list[str]
    unit_price_paise: StrictInt = Field(gt=0)
    quantity: StrictInt = Field(ge=1, le=20)
    line_total_paise: StrictInt = Field(gt=0)


class CartOut(BaseModel):
    """Serialized user cart supporting both active and empty states."""

    model_config = ConfigDict(from_attributes=True)

    cart_id: UUID
    version: StrictInt = Field(ge=1)
    restaurant_id: str | None = None
    restaurant: CartRestaurantBrief | None = None
    items: list[CartItemOut] = Field(default_factory=list)
    total_paise: StrictInt = Field(ge=0)


class ClearCartResponse(BaseModel):
    """Response payload for clearing the user's cart."""

    cart_id: UUID
    version: StrictInt = Field(ge=1)
    cleared: bool
