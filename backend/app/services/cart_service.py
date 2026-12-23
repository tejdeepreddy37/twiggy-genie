"""Transactional, user-scoped shopping cart domain service."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.db.enums import VegType
from app.db.models import Cart, CartItem, Dish, Restaurant, User
from app.schemas.cart import (
    CartItemOut,
    CartOut,
    CartRestaurantBrief,
    ClearCartResponse,
)
from app.services.exceptions import (
    ConflictError,
    NotFoundError,
    ValidationDomainError,
)
from app.services.guardrail_service import GuardrailService

MAX_ITEM_QUANTITY = 20


class CartService:
    """Manages per-user single-restaurant carts with strict locking and guardrails."""

    def __init__(self, guardrail_service: GuardrailService | None = None) -> None:
        self._guardrail = guardrail_service or GuardrailService()

    @staticmethod
    def _validate_strict_int(
        value: object,
        *,
        min_value: int,
        max_value: int,
        field_name: str = "quantity",
    ) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValidationDomainError(
                f"{field_name} must be an integer",
                code="INVALID_QUANTITY",
            )
        if value < min_value or value > max_value:
            raise ValidationDomainError(
                f"{field_name} must be between {min_value} and {max_value}",
                code="INVALID_QUANTITY",
            )
        return value

    @staticmethod
    def _validate_dish_id(dish_id: object) -> str:
        if not isinstance(dish_id, str):
            raise ValidationDomainError(
                "dish_id must be a string",
                code="INVALID_DISH_ID",
            )
        cleaned = dish_id.strip()
        if not cleaned or len(cleaned) > 16:
            raise ValidationDomainError(
                "dish_id must be between 1 and 16 characters",
                code="INVALID_DISH_ID",
            )
        return cleaned

    @staticmethod
    def _ensure_user_exists(db: Session, user_id: uuid.UUID) -> User:
        user = db.scalar(select(User).where(User.id == user_id))
        if user is None:
            raise NotFoundError("User not found", code="USER_NOT_FOUND")
        return user

    @staticmethod
    def _insert_cart_if_missing(db: Session, user_id: uuid.UUID) -> None:
        stmt = (
            pg_insert(Cart)
            .values(
                id=uuid.uuid4(),
                user_id=user_id,
                restaurant_id=None,
                version=1,
            )
            .on_conflict_do_nothing(index_elements=[Cart.user_id])
        )
        db.execute(stmt)

    def _get_or_create_cart(
        self,
        db: Session,
        user_id: uuid.UUID,
        *,
        for_update: bool = False,
        for_share: bool = False,
    ) -> Cart:
        self._insert_cart_if_missing(db, user_id)
        stmt = (
            select(Cart)
            .where(Cart.user_id == user_id)
            .execution_options(populate_existing=True)
        )
        if for_update:
            stmt = stmt.with_for_update()
        elif for_share:
            stmt = stmt.with_for_update(read=True)
        cart = db.scalar(stmt)
        if cart is None:
            raise NotFoundError("Cart not found", code="CART_NOT_FOUND")
        return cart

    @staticmethod
    def _lock_cart_items(db: Session, cart_id: uuid.UUID) -> list[CartItem]:
        return list(
            db.scalars(
                select(CartItem)
                .where(CartItem.cart_id == cart_id)
                .order_by(CartItem.dish_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )

    def _lock_and_revalidate_catalog(
        self,
        db: Session,
        cart: Cart,
        existing_items: list[CartItem],
        target_dish_id: str,
        *,
        restrictions,
    ) -> tuple[Restaurant, dict[str, Dish]]:
        existing_dish_ids = {item.dish_id for item in existing_items}
        all_dish_ids = sorted(existing_dish_ids | {target_dish_id})

        discovered_rows = db.execute(
            select(Dish.id, Dish.restaurant_id).where(Dish.id.in_(all_dish_ids))
        ).all()
        discovered_rest_ids = {row.restaurant_id for row in discovered_rows}
        if cart.restaurant_id is not None:
            discovered_rest_ids.add(cart.restaurant_id)

        sorted_rest_ids = sorted(discovered_rest_ids)
        locked_restaurants: dict[str, Restaurant] = {}
        if sorted_rest_ids:
            locked_restaurants = {
                r.id: r
                for r in db.scalars(
                    select(Restaurant)
                    .where(Restaurant.id.in_(sorted_rest_ids))
                    .order_by(Restaurant.id)
                    .with_for_update(read=True)
                    .execution_options(populate_existing=True)
                )
            }

        locked_dishes: dict[str, Dish] = {
            d.id: d
            for d in db.scalars(
                select(Dish)
                .where(Dish.id.in_(all_dish_ids))
                .order_by(Dish.id)
                .with_for_update(read=True)
                .execution_options(populate_existing=True)
            )
        }

        target_dish = locked_dishes.get(target_dish_id)
        if target_dish is None:
            raise NotFoundError(
                f"Dish {target_dish_id} not found",
                code="DISH_NOT_FOUND",
            )

        target_restaurant = locked_restaurants.get(target_dish.restaurant_id)
        if target_restaurant is None:
            raise NotFoundError(
                f"Restaurant {target_dish.restaurant_id} not found",
                code="RESTAURANT_NOT_FOUND",
            )

        existing_item_restaurant_ids: set[str] = set()
        for item in existing_items:
            dish = locked_dishes.get(item.dish_id)
            if dish is None:
                raise NotFoundError(
                    f"Dish {item.dish_id} not found",
                    code="DISH_NOT_FOUND",
                )
            if dish.restaurant_id not in locked_restaurants:
                raise NotFoundError(
                    f"Restaurant {dish.restaurant_id} not found",
                    code="RESTAURANT_NOT_FOUND",
                )
            existing_item_restaurant_ids.add(dish.restaurant_id)

        if existing_items:
            if cart.restaurant_id is None:
                raise ConflictError(
                    "Cart contains items without an associated restaurant",
                    code="CART_INCONSISTENT_STATE",
                )
            if len(existing_item_restaurant_ids) != 1:
                raise ConflictError(
                    "Cart items belong to multiple restaurants",
                    code="CART_INCONSISTENT_STATE",
                )
            existing_restaurant_id = next(iter(existing_item_restaurant_ids))
            if existing_restaurant_id != cart.restaurant_id:
                raise ConflictError(
                    f"Cart items belong to restaurant {existing_restaurant_id}, "
                    f"expected {cart.restaurant_id}",
                    code="RESTAURANT_CONFLICT",
                )

        if cart.restaurant_id is not None and target_dish.restaurant_id != cart.restaurant_id:
            raise ConflictError(
                "Cart already contains items from another restaurant; clear cart before switching",
                code="RESTAURANT_CONFLICT",
            )

        self._guardrail.assert_restaurant_open(target_restaurant)

        for item in existing_items:
            self._guardrail.assert_dish_allowed(locked_dishes[item.dish_id], restrictions)
        self._guardrail.assert_dish_allowed(target_dish, restrictions)

        return target_restaurant, locked_dishes

    @staticmethod
    def _build_cart_out(
        cart: Cart,
        restaurant: Restaurant | None,
        items: list[CartItem],
        dishes_by_id: dict[str, Dish],
    ) -> CartOut:
        sorted_items = sorted(items, key=lambda i: i.dish_id)
        item_outs: list[CartItemOut] = []
        total_paise = 0

        for item in sorted_items:
            dish = dishes_by_id[item.dish_id]
            line_total = dish.price_paise * item.quantity
            total_paise += line_total
            item_outs.append(
                CartItemOut(
                    dish_id=dish.id,
                    name=dish.name,
                    veg_type=VegType(dish.veg_type),
                    jain_friendly=dish.jain_friendly,
                    spice_level=dish.spice_level,
                    allergens=list(dish.allergens),
                    unit_price_paise=dish.price_paise,
                    quantity=item.quantity,
                    line_total_paise=line_total,
                )
            )

        restaurant_brief = (
            CartRestaurantBrief.model_validate(restaurant)
            if restaurant is not None
            else None
        )
        return CartOut(
            cart_id=cart.id,
            version=cart.version,
            restaurant_id=cart.restaurant_id,
            restaurant=restaurant_brief,
            items=item_outs,
            total_paise=total_paise,
        )

    def _load_cart_out(self, db: Session, cart: Cart) -> CartOut:
        items = list(
            db.scalars(
                select(CartItem)
                .where(CartItem.cart_id == cart.id)
                .order_by(CartItem.dish_id)
                .execution_options(populate_existing=True)
            )
        )
        restaurant: Restaurant | None = None
        if cart.restaurant_id is not None:
            restaurant = db.scalar(
                select(Restaurant)
                .where(Restaurant.id == cart.restaurant_id)
                .execution_options(populate_existing=True)
            )
        dishes_by_id: dict[str, Dish] = {}
        if items:
            dish_ids = [item.dish_id for item in items]
            dishes_by_id = {
                d.id: d
                for d in db.scalars(
                    select(Dish)
                    .where(Dish.id.in_(dish_ids))
                    .execution_options(populate_existing=True)
                )
            }
        return self._build_cart_out(cart, restaurant, items, dishes_by_id)

    def view_cart(self, db: Session, user_id: uuid.UUID) -> CartOut:
        """Return the authenticated user's cart, creating an empty cart if needed."""
        self._ensure_user_exists(db, user_id)
        cart = self._get_or_create_cart(db, user_id, for_share=True)
        return self._load_cart_out(db, cart)

    def add_to_cart(
        self,
        db: Session,
        user_id: uuid.UUID,
        dish_id: str,
        quantity: int,
        *,
        session_id: uuid.UUID | None = None,
    ) -> CartOut:
        """Add a dish to the user's cart with strict locking, single-restaurant, and guardrail checks."""
        clean_dish_id = self._validate_dish_id(dish_id)
        valid_qty = self._validate_strict_int(quantity, min_value=1, max_value=MAX_ITEM_QUANTITY)

        self._ensure_user_exists(db, user_id)
        restrictions = self._guardrail.resolve_effective_restrictions(
            db, user_id, session_id=session_id
        )

        cart = self._get_or_create_cart(db, user_id, for_update=True)
        existing_items = self._lock_cart_items(db, cart.id)

        target_restaurant, locked_dishes = self._lock_and_revalidate_catalog(
            db,
            cart,
            existing_items,
            clean_dish_id,
            restrictions=restrictions,
        )

        items_by_dish = {item.dish_id: item for item in existing_items}
        existing_item = items_by_dish.get(clean_dish_id)
        if existing_item is not None:
            new_quantity = existing_item.quantity + valid_qty
            if new_quantity > MAX_ITEM_QUANTITY:
                raise ValidationDomainError(
                    f"Accumulated quantity for dish {clean_dish_id} cannot exceed {MAX_ITEM_QUANTITY}",
                    code="MAX_QUANTITY_EXCEEDED",
                )
            existing_item.quantity = new_quantity
        else:
            if cart.restaurant_id is None:
                cart.restaurant_id = target_restaurant.id
            new_item = CartItem(
                cart_id=cart.id,
                dish_id=clean_dish_id,
                quantity=valid_qty,
            )
            db.add(new_item)
            existing_items.append(new_item)

        cart.version += 1
        db.flush()

        return self._build_cart_out(cart, target_restaurant, existing_items, locked_dishes)

    def update_item_quantity(
        self,
        db: Session,
        user_id: uuid.UUID,
        dish_id: str,
        quantity: int,
        *,
        session_id: uuid.UUID | None = None,
    ) -> CartOut:
        """Update an existing cart item's quantity, or remove it if quantity is 0."""
        clean_dish_id = self._validate_dish_id(dish_id)
        valid_qty = self._validate_strict_int(quantity, min_value=0, max_value=MAX_ITEM_QUANTITY)

        if valid_qty == 0:
            return self.remove_item(db, user_id, clean_dish_id)

        self._ensure_user_exists(db, user_id)
        restrictions = self._guardrail.resolve_effective_restrictions(
            db, user_id, session_id=session_id
        )

        cart = self._get_or_create_cart(db, user_id, for_update=True)
        existing_items = self._lock_cart_items(db, cart.id)

        items_by_dish = {item.dish_id: item for item in existing_items}
        target_item = items_by_dish.get(clean_dish_id)
        if target_item is None:
            raise NotFoundError(
                f"Dish {clean_dish_id} is not in the cart",
                code="CART_ITEM_NOT_FOUND",
            )

        target_restaurant, locked_dishes = self._lock_and_revalidate_catalog(
            db,
            cart,
            existing_items,
            clean_dish_id,
            restrictions=restrictions,
        )

        if target_item.quantity == valid_qty:
            return self._build_cart_out(cart, target_restaurant, existing_items, locked_dishes)

        target_item.quantity = valid_qty
        cart.version += 1
        db.flush()

        return self._build_cart_out(cart, target_restaurant, existing_items, locked_dishes)

    def remove_item(
        self,
        db: Session,
        user_id: uuid.UUID,
        dish_id: str,
    ) -> CartOut:
        """Remove a dish from the cart, always allowed regardless of restaurant or restriction state."""
        clean_dish_id = self._validate_dish_id(dish_id)
        self._ensure_user_exists(db, user_id)

        cart = self._get_or_create_cart(db, user_id, for_update=True)
        existing_items = self._lock_cart_items(db, cart.id)

        target_item = next((i for i in existing_items if i.dish_id == clean_dish_id), None)
        if target_item is None:
            raise NotFoundError(
                f"Dish {clean_dish_id} is not in the cart",
                code="CART_ITEM_NOT_FOUND",
            )

        db.delete(target_item)
        remaining_items = [i for i in existing_items if i.dish_id != clean_dish_id]
        if not remaining_items:
            cart.restaurant_id = None
        cart.version += 1
        db.flush()

        return self._load_cart_out(db, cart)

    def clear_cart(self, db: Session, user_id: uuid.UUID) -> ClearCartResponse:
        """Clear all items from the cart; no-op when already empty."""
        self._ensure_user_exists(db, user_id)

        cart = self._get_or_create_cart(db, user_id, for_update=True)
        existing_items = self._lock_cart_items(db, cart.id)

        if not existing_items and cart.restaurant_id is None:
            return ClearCartResponse(
                cart_id=cart.id,
                version=cart.version,
                cleared=False,
            )

        for item in existing_items:
            db.delete(item)
        cart.restaurant_id = None
        cart.version += 1
        db.flush()

        return ClearCartResponse(
            cart_id=cart.id,
            version=cart.version,
            cleared=True,
        )
