"""Shopping cart REST endpoints scoped to the authenticated user."""

from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.deps import get_cart_service, get_current_user, get_db_tx
from app.schemas.auth import AuthenticatedUser
from app.schemas.cart import (
    AddToCartRequest,
    CartOut,
    ClearCartResponse,
    UpdateCartItemRequest,
)
from app.services.cart_service import CartService

router = APIRouter(prefix="/cart", tags=["cart"])


@router.get(
    "",
    response_model=CartOut,
    status_code=status.HTTP_200_OK,
)
def view_cart(
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db_tx),
    cart_service: CartService = Depends(get_cart_service),
) -> CartOut:
    """Return the authenticated user's cart."""
    return cart_service.view_cart(db, current_user.user_id)


@router.post(
    "/items",
    response_model=CartOut,
    status_code=status.HTTP_200_OK,
)
def add_cart_item(
    payload: AddToCartRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db_tx),
    cart_service: CartService = Depends(get_cart_service),
) -> CartOut:
    """Add a dish to the authenticated user's cart."""
    result = cart_service.add_to_cart(
        db,
        current_user.user_id,
        payload.dish_id,
        payload.quantity,
    )
    db.commit()
    return result


@router.patch(
    "/items/{dish_id}",
    response_model=CartOut,
    status_code=status.HTTP_200_OK,
)
def update_cart_item(
    dish_id: str,
    payload: UpdateCartItemRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db_tx),
    cart_service: CartService = Depends(get_cart_service),
) -> CartOut:
    """Update a cart item's quantity (quantity=0 removes the item)."""
    result = cart_service.update_item_quantity(
        db,
        current_user.user_id,
        dish_id,
        payload.quantity,
    )
    db.commit()
    return result


@router.delete(
    "/items/{dish_id}",
    response_model=CartOut,
    status_code=status.HTTP_200_OK,
)
def remove_cart_item(
    dish_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db_tx),
    cart_service: CartService = Depends(get_cart_service),
) -> CartOut:
    """Remove a dish from the authenticated user's cart."""
    result = cart_service.remove_item(db, current_user.user_id, dish_id)
    db.commit()
    return result


@router.delete(
    "",
    response_model=ClearCartResponse,
    status_code=status.HTTP_200_OK,
)
def clear_cart(
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db_tx),
    cart_service: CartService = Depends(get_cart_service),
) -> ClearCartResponse:
    """Clear all items from the authenticated user's cart."""
    result = cart_service.clear_cart(db, current_user.user_id)
    db.commit()
    return result
