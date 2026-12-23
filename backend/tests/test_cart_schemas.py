"""Focused tests for Pydantic v2 cart schemas."""

import uuid
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.db.enums import VegType
from app.schemas.cart import (
    AddToCartRequest,
    CartItemOut,
    CartOut,
    CartRestaurantBrief,
    ClearCartResponse,
    UpdateCartItemRequest,
)


def test_add_to_cart_request_valid_and_invalid_inputs() -> None:
    """AddToCartRequest enforces dish_id bounds and strict integer quantity 1..20."""
    valid = AddToCartRequest(dish_id="D0001", quantity=1)
    assert valid.dish_id == "D0001"
    assert valid.quantity == 1
    assert AddToCartRequest(dish_id="D0001", quantity=20).quantity == 20

    for bad_dish_id in ("", "D" * 17):
        with pytest.raises(ValidationError):
            AddToCartRequest(dish_id=bad_dish_id, quantity=1)

    for bad_qty in (0, -1, 21, True, False, 1.0, 1.5, "1"):
        with pytest.raises(ValidationError):
            AddToCartRequest(dish_id="D0001", quantity=bad_qty)  # type: ignore[arg-type]


def test_update_cart_item_request_valid_and_invalid_inputs() -> None:
    """UpdateCartItemRequest enforces strict integer quantity 0..20."""
    assert UpdateCartItemRequest(quantity=0).quantity == 0
    assert UpdateCartItemRequest(quantity=20).quantity == 20

    for bad_qty in (-1, 21, True, False, 2.0, 2.5, "2"):
        with pytest.raises(ValidationError):
            UpdateCartItemRequest(quantity=bad_qty)  # type: ignore[arg-type]


def test_cart_restaurant_brief_from_attributes() -> None:
    """CartRestaurantBrief validates from ORM-like attributes."""
    obj = SimpleNamespace(id="R001", name="Chaat Hub 1", city="Bengaluru", is_open=True)
    brief = CartRestaurantBrief.model_validate(obj)
    assert brief.id == "R001"
    assert brief.is_open is True


def test_cart_out_empty_and_populated_and_clear_response() -> None:
    """CartOut supports empty and populated states; ClearCartResponse validates fields."""
    cid = uuid.uuid4()
    empty = CartOut(cart_id=cid, version=1, total_paise=0)
    assert empty.restaurant_id is None
    assert empty.restaurant is None
    assert empty.items == []
    assert empty.total_paise == 0

    item = CartItemOut(
        dish_id="D0001",
        name="Mysore Masala Dosa",
        veg_type=VegType.VEG,
        jain_friendly=False,
        spice_level=4,
        allergens=[],
        unit_price_paise=34300,
        quantity=2,
        line_total_paise=68600,
    )
    populated = CartOut(
        cart_id=cid,
        version=2,
        restaurant_id="R001",
        restaurant=CartRestaurantBrief(
            id="R001", name="Chaat Hub 1", city="Bengaluru", is_open=True
        ),
        items=[item],
        total_paise=68600,
    )
    assert populated.items[0].veg_type == VegType.VEG
    assert populated.total_paise == 68600

    cleared = ClearCartResponse(cart_id=cid, version=3, cleared=True)
    assert cleared.cleared is True
    assert cleared.version == 3
