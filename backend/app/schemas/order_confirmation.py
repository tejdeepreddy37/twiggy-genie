"""Pydantic v2 schemas for order preview and high-value confirmation acknowledgement."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from app.schemas.cart import CartRestaurantBrief
from app.schemas.eta import EtaBreakdown
from app.schemas.guardrail import EffectiveRestrictions


class OrderPreviewRequest(BaseModel):
    """Request payload for preview_order (never exposes eval fallback flags)."""

    model_config = ConfigDict(frozen=True)

    delivery_address: str | None = Field(default=None, max_length=500)
    delivery_lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    delivery_lng: float | None = Field(default=None, ge=-180.0, le=180.0)


class OrderPreviewItemOut(BaseModel):
    """Immutable line item inside an order preview response."""

    model_config = ConfigDict(frozen=True)

    dish_id: str
    name: str
    quantity: StrictInt = Field(ge=1, le=20)
    unit_price_paise: StrictInt = Field(gt=0)
    line_total_paise: StrictInt = Field(gt=0)
    prep_minutes: StrictInt = Field(gt=0)


class OrderPreviewResponse(BaseModel):
    """Order preview response backed by an immutable OrderConfirmation snapshot."""

    model_config = ConfigDict(frozen=True)

    confirmation_token: str
    snapshot_hash: str
    cart_version: StrictInt = Field(ge=1)
    profile_version: StrictInt = Field(ge=1)
    session_id: UUID | None = None
    session_version: StrictInt | None = Field(default=None, ge=1)
    effective_restrictions: EffectiveRestrictions
    restaurant: CartRestaurantBrief
    items: list[OrderPreviewItemOut]
    total_paise: StrictInt = Field(ge=0)
    delivery_address: str
    delivery_lat: float = Field(ge=-90.0, le=90.0)
    delivery_lng: float = Field(ge=-180.0, le=180.0)
    eta: EtaBreakdown
    requires_high_value_ack: bool
    expires_at: datetime


class HighValueAckResponse(BaseModel):
    """Response payload confirming server-side high-value acknowledgement."""

    model_config = ConfigDict(frozen=True)

    confirmation_token: str
    snapshot_hash: str
    acknowledged: bool
    high_value_ack_granted_at: datetime
