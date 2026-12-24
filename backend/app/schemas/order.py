"""Pydantic v2 schemas for order placement, tracking, and cancellation."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from app.db.enums import OrderStatus


class PlaceOrderRequest(BaseModel):
    """Request payload for placing an order from a valid confirmation token."""

    model_config = ConfigDict(frozen=True)

    confirmation_token: str = Field(min_length=1, max_length=64)
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=64)


class OrderItemOut(BaseModel):
    """Serialized immutable order line item."""

    model_config = ConfigDict(frozen=True, from_attributes=True)

    dish_id: str
    dish_name_snapshot: str
    unit_price_paise: StrictInt = Field(gt=0)
    quantity: StrictInt = Field(gt=0)
    line_total_paise: StrictInt = Field(gt=0)


class OrderOut(BaseModel):
    """Serialized order with immutable ETA, items, and simulated lifecycle status."""

    model_config = ConfigDict(frozen=True)

    id: str
    restaurant_id: str
    restaurant_name: str
    status: OrderStatus
    total_paise: StrictInt = Field(ge=0)
    delivery_address: str
    delivery_lat: float = Field(ge=-90.0, le=90.0)
    delivery_lng: float = Field(ge=-180.0, le=180.0)
    prep_minutes: StrictInt = Field(gt=0)
    eta_minutes: StrictInt = Field(gt=0)
    items: list[OrderItemOut]
    created_at: datetime
    updated_at: datetime


class CancelOrderResponse(BaseModel):
    """Structured cancellation result preserving simulated status and zero payment refund."""

    model_config = ConfigDict(frozen=True)

    order_id: str
    cancelled: bool
    status: OrderStatus
    refunded_paise: StrictInt = Field(ge=0)
    simulated_order_total_paise: StrictInt = Field(ge=0)
    reason: str | None = None


class OrderListResponse(BaseModel):
    """Paginated/wrapped list of orders belonging to the authenticated user."""

    model_config = ConfigDict(frozen=True)

    items: list[OrderOut]
    total: StrictInt = Field(ge=0)
