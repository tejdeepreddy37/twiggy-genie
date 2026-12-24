"""Order preview, high-value acknowledgement, placement, tracking, and cancellation routes."""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends, status
from sqlalchemy.orm import Session

from app.api.deps import (
    get_current_user,
    get_db_tx,
    get_order_confirmation_service,
    get_order_service,
)
from app.schemas.auth import AuthenticatedUser
from app.schemas.order import (
    CancelOrderResponse,
    OrderListResponse,
    OrderOut,
    PlaceOrderRequest,
)
from app.schemas.order_confirmation import (
    HighValueAckResponse,
    OrderPreviewRequest,
    OrderPreviewResponse,
)
from app.services.order_confirmation_service import OrderConfirmationService
from app.services.order_service import OrderService

router = APIRouter(tags=["orders"])


@router.post(
    "/orders/preview",
    response_model=OrderPreviewResponse,
    status_code=status.HTTP_200_OK,
)
def preview_order(
    payload: OrderPreviewRequest | None = Body(default=None),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db_tx),
    confirmation_service: OrderConfirmationService = Depends(get_order_confirmation_service),
) -> OrderPreviewResponse:
    """Generate an immutable order preview and confirmation token for the user's cart."""
    result = confirmation_service.preview_order(
        db,
        current_user.user_id,
        payload,
        allow_city_center_fallback=False,
    )
    db.commit()
    return result


@router.post(
    "/order-confirmations/{confirmation_token}/acknowledge-high-value",
    response_model=HighValueAckResponse,
    status_code=status.HTTP_200_OK,
)
def acknowledge_high_value(
    confirmation_token: str,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db_tx),
    confirmation_service: OrderConfirmationService = Depends(get_order_confirmation_service),
) -> HighValueAckResponse:
    """Record explicit server-side high-value (> ₹2,000) acknowledgement."""
    result = confirmation_service.acknowledge_high_value(
        db,
        current_user.user_id,
        confirmation_token,
    )
    db.commit()
    return result


@router.post(
    "/orders",
    response_model=OrderOut,
    status_code=status.HTTP_201_CREATED,
)
def place_order(
    payload: PlaceOrderRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db_tx),
    order_service: OrderService = Depends(get_order_service),
) -> OrderOut:
    """Place an order from a valid, confirmed, and acknowledged confirmation token."""
    result = order_service.place_order(db, current_user.user_id, payload)
    db.commit()
    return result


@router.get(
    "/orders",
    response_model=OrderListResponse,
    status_code=status.HTTP_200_OK,
)
def list_orders(
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db_tx),
    order_service: OrderService = Depends(get_order_service),
) -> OrderListResponse:
    """List all orders belonging to the authenticated user."""
    return order_service.list_orders(db, current_user.user_id)


@router.get(
    "/orders/{order_id}",
    response_model=OrderOut,
    status_code=status.HTTP_200_OK,
)
def track_order(
    order_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db_tx),
    order_service: OrderService = Depends(get_order_service),
) -> OrderOut:
    """Track an owned order and return its deterministic simulated status."""
    return order_service.track_order(db, current_user.user_id, order_id)


@router.post(
    "/orders/{order_id}/cancel",
    response_model=CancelOrderResponse,
    status_code=status.HTTP_200_OK,
)
def cancel_order(
    order_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db_tx),
    order_service: OrderService = Depends(get_order_service),
) -> CancelOrderResponse:
    """Cancel an eligible order in PLACED, ACCEPTED, or PREPARING state."""
    result = order_service.cancel_order(db, current_user.user_id, order_id)
    db.commit()
    return result
