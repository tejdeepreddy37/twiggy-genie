"""Order preview and high-value confirmation acknowledgement service."""

from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    Cart,
    CartItem,
    ConversationSession,
    Dish,
    OrderConfirmation,
    Restaurant,
    User,
    UserProfile,
)
from app.schemas.cart import CartRestaurantBrief
from app.schemas.guardrail import EffectiveRestrictions
from app.schemas.order_confirmation import (
    HighValueAckResponse,
    OrderPreviewItemOut,
    OrderPreviewRequest,
    OrderPreviewResponse,
)
from app.services.eta_service import EtaService
from app.services.exceptions import (
    ConflictError,
    NotFoundError,
    ValidationDomainError,
)
from app.services.guardrail_service import GuardrailService

CONFIRMATION_TTL = timedelta(minutes=5)
HIGH_VALUE_THRESHOLD_PAISE = 200_000


class OrderConfirmationService:
    """Generates immutable, time-limited order confirmations and records high-value acks."""

    def __init__(
        self,
        guardrail_service: GuardrailService | None = None,
        eta_service: EtaService | None = None,
    ) -> None:
        self._guardrail = guardrail_service or GuardrailService()
        self._eta = eta_service or EtaService()

    @staticmethod
    def _normalize_utc(dt: datetime | None) -> datetime:
        current = dt or datetime.now(timezone.utc)
        if current.tzinfo is None:
            return current.replace(tzinfo=timezone.utc)
        return current

    @staticmethod
    def build_canonical_snapshot(
        *,
        user_id: uuid.UUID,
        cart_id: uuid.UUID,
        cart_version: int,
        profile_version: int,
        session_id: uuid.UUID | None,
        session_version: int | None,
        effective_restrictions: EffectiveRestrictions,
        delivery_address: str,
        delivery_lat: float,
        delivery_lng: float,
        items: Sequence[tuple[str, int, int]],
        total_paise: int,
    ) -> dict[str, Any]:
        """Build the exact canonical snapshot dictionary defined in ARCHITECTURE.md Section 8."""
        sorted_items = [
            {
                "dish_id": dish_id,
                "quantity": quantity,
                "unit_price_paise": unit_price_paise,
            }
            for dish_id, quantity, unit_price_paise in sorted(items, key=lambda row: row[0])
        ]
        return {
            "user_id": str(user_id),
            "cart_id": str(cart_id),
            "cart_version": cart_version,
            "profile_version": profile_version,
            "session_id": str(session_id) if session_id is not None else None,
            "session_version": session_version,
            "effective_restrictions": {
                "diet": effective_restrictions.diet.value,
                "allergens": list(effective_restrictions.allergens),
                "max_budget_paise": effective_restrictions.max_budget_paise,
            },
            "delivery_address": delivery_address,
            "delivery_lat": round(float(delivery_lat), 6),
            "delivery_lng": round(float(delivery_lng), 6),
            "items": sorted_items,
            "total_paise": total_paise,
        }

    @staticmethod
    def compute_snapshot_hash(canonical_snapshot: dict[str, Any]) -> str:
        """Compute deterministic SHA-256 hex digest of the canonical snapshot."""
        encoded = json.dumps(
            canonical_snapshot,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    @staticmethod
    def _resolve_delivery_address(
        request_address: str | None,
        profile: UserProfile,
        *,
        allow_city_center_fallback: bool,
    ) -> str:
        if request_address is not None:
            cleaned = request_address.strip()
            if not cleaned:
                raise ValidationDomainError(
                    "Delivery address cannot be blank",
                    code="DELIVERY_ADDRESS_REQUIRED",
                )
            return cleaned
        if profile.default_address is not None and profile.default_address.strip():
            return profile.default_address.strip()
        if allow_city_center_fallback and profile.default_city and profile.default_city.strip():
            return f"{profile.default_city.strip()} City Center"
        raise ValidationDomainError(
            "Delivery address is required",
            code="DELIVERY_ADDRESS_REQUIRED",
        )

    def preview_order(
        self,
        db: Session,
        user_id: uuid.UUID,
        request: OrderPreviewRequest | None = None,
        *,
        session_id: uuid.UUID | None = None,
        allow_city_center_fallback: bool = False,
        now: datetime | None = None,
    ) -> OrderPreviewResponse:
        """Validate cart, guardrails, and ETA; persist an immutable OrderConfirmation."""
        req = request or OrderPreviewRequest()
        current_time = self._normalize_utc(now)

        # 1. Lock User / UserProfile (FOR SHARE)
        user = db.scalar(
            select(User)
            .where(User.id == user_id)
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
        if user is None:
            raise NotFoundError("User not found", code="USER_NOT_FOUND")

        profile = db.scalar(
            select(UserProfile)
            .where(UserProfile.user_id == user_id)
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
        if profile is None:
            raise NotFoundError("User profile not found", code="PROFILE_NOT_FOUND")

        # 2. Lock optional ConversationSession (FOR SHARE) and resolve restrictions
        session_version: int | None = None
        if session_id is not None:
            session_row = db.scalar(
                select(ConversationSession)
                .where(
                    ConversationSession.id == session_id,
                    ConversationSession.user_id == user_id,
                )
                .with_for_update(read=True)
                .execution_options(populate_existing=True)
            )
            if session_row is None:
                raise NotFoundError(
                    "Conversation session not found",
                    code="SESSION_NOT_FOUND",
                )
            session_version = session_row.version

        restrictions = self._guardrail.resolve_effective_restrictions(
            db,
            user_id,
            session_id=session_id,
            now=current_time,
        )

        # 3. Lock Cart (FOR SHARE)
        cart = db.scalar(
            select(Cart)
            .where(Cart.user_id == user_id)
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
        if cart is None:
            raise ValidationDomainError("Cart is empty", code="EMPTY_CART")

        # 4. Lock CartItem rows ordered by dish_id (FOR SHARE)
        cart_items = list(
            db.scalars(
                select(CartItem)
                .where(CartItem.cart_id == cart.id)
                .order_by(CartItem.dish_id)
                .with_for_update(read=True)
                .execution_options(populate_existing=True)
            )
        )
        if not cart_items:
            raise ValidationDomainError("Cart is empty", code="EMPTY_CART")

        # 5. Discover restaurant IDs and lock Restaurant rows ordered by ID (FOR SHARE)
        dish_ids = sorted(item.dish_id for item in cart_items)
        discovered_rest_ids = {
            row.restaurant_id
            for row in db.execute(
                select(Dish.restaurant_id).where(Dish.id.in_(dish_ids))
            ).all()
        }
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

        # 6. Lock Dish rows ordered by ID (FOR SHARE)
        locked_dishes: dict[str, Dish] = {
            d.id: d
            for d in db.scalars(
                select(Dish)
                .where(Dish.id.in_(dish_ids))
                .order_by(Dish.id)
                .with_for_update(read=True)
                .execution_options(populate_existing=True)
            )
        }

        # Validate single-restaurant integrity & dish/restaurant existence
        item_restaurant_ids: set[str] = set()
        for item in cart_items:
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
            item_restaurant_ids.add(dish.restaurant_id)

        if cart.restaurant_id is None:
            raise ConflictError(
                "Cart contains items without an associated restaurant",
                code="CART_INCONSISTENT_STATE",
            )
        if len(item_restaurant_ids) != 1:
            raise ConflictError(
                "Cart items belong to multiple restaurants",
                code="CART_INCONSISTENT_STATE",
            )
        item_rest_id = next(iter(item_restaurant_ids))
        if item_rest_id != cart.restaurant_id:
            raise ConflictError(
                f"Cart items belong to restaurant {item_rest_id}, expected {cart.restaurant_id}",
                code="RESTAURANT_CONFLICT",
            )

        restaurant = locked_restaurants.get(cart.restaurant_id)
        if restaurant is None:
            raise NotFoundError(
                f"Restaurant {cart.restaurant_id} not found",
                code="RESTAURANT_NOT_FOUND",
            )

        # Guardrails: restaurant open, dish diet/allergens, total budget
        self._guardrail.assert_restaurant_open(restaurant)

        total_paise = 0
        canonical_items: list[tuple[str, int, int]] = []
        preview_items: list[OrderPreviewItemOut] = []
        operational_items: list[dict[str, Any]] = []
        prep_minutes_list: list[int] = []

        for item in cart_items:
            dish = locked_dishes[item.dish_id]
            self._guardrail.assert_dish_allowed(dish, restrictions)
            line_total_paise = dish.price_paise * item.quantity
            total_paise += line_total_paise
            prep_minutes_list.append(dish.prep_minutes)
            canonical_items.append((dish.id, item.quantity, dish.price_paise))
            preview_items.append(
                OrderPreviewItemOut(
                    dish_id=dish.id,
                    name=dish.name,
                    quantity=item.quantity,
                    unit_price_paise=dish.price_paise,
                    line_total_paise=line_total_paise,
                    prep_minutes=dish.prep_minutes,
                )
            )
            operational_items.append(
                {
                    "dish_id": dish.id,
                    "name": dish.name,
                    "quantity": item.quantity,
                    "unit_price_paise": dish.price_paise,
                    "line_total_paise": line_total_paise,
                    "prep_minutes": dish.prep_minutes,
                }
            )

        self._guardrail.assert_within_budget(total_paise, restrictions)

        # Delivery coordinates, address, and ETA
        coords = self._eta.resolve_delivery_coordinates(
            lat=req.delivery_lat,
            lng=req.delivery_lng,
            profile_lat=profile.default_lat,
            profile_lng=profile.default_lng,
            city=profile.default_city,
            allow_city_center_fallback=allow_city_center_fallback,
        )
        delivery_address = self._resolve_delivery_address(
            req.delivery_address,
            profile,
            allow_city_center_fallback=allow_city_center_fallback,
        )
        eta = self._eta.calculate_eta(
            rest_lat=restaurant.lat,
            rest_lng=restaurant.lng,
            del_lat=coords.lat,
            del_lng=coords.lng,
            prep_minutes_list=prep_minutes_list,
        )

        # Build separated canonical & operational snapshots
        canonical_snapshot = self.build_canonical_snapshot(
            user_id=user_id,
            cart_id=cart.id,
            cart_version=cart.version,
            profile_version=profile.version,
            session_id=session_id,
            session_version=session_version,
            effective_restrictions=restrictions,
            delivery_address=delivery_address,
            delivery_lat=coords.lat,
            delivery_lng=coords.lng,
            items=canonical_items,
            total_paise=total_paise,
        )
        snapshot_hash = self.compute_snapshot_hash(canonical_snapshot)
        operational_snapshot: dict[str, Any] = {
            "restaurant_id": restaurant.id,
            "restaurant_name": restaurant.name,
            "prep_minutes": eta.prep_minutes,
            "travel_minutes": eta.travel_minutes,
            "eta_minutes": eta.eta_minutes,
            "items": operational_items,
        }

        confirmation_token = secrets.token_urlsafe(32)
        expires_at = current_time + CONFIRMATION_TTL
        requires_high_value_ack = total_paise > HIGH_VALUE_THRESHOLD_PAISE

        confirmation = OrderConfirmation(
            confirmation_token=confirmation_token,
            user_id=user_id,
            cart_id=cart.id,
            cart_version=cart.version,
            profile_version=profile.version,
            session_id=session_id,
            session_version=session_version,
            effective_restrictions=canonical_snapshot["effective_restrictions"],
            snapshot_hash=snapshot_hash,
            snapshot_payload={
                "canonical": canonical_snapshot,
                "operational": operational_snapshot,
            },
            total_paise=total_paise,
            requires_high_value_ack=requires_high_value_ack,
            high_value_ack_granted_at=None,
            expires_at=expires_at,
            used_at=None,
        )
        db.add(confirmation)
        db.flush()

        return OrderPreviewResponse(
            confirmation_token=confirmation_token,
            snapshot_hash=snapshot_hash,
            cart_version=cart.version,
            profile_version=profile.version,
            session_id=session_id,
            session_version=session_version,
            effective_restrictions=restrictions,
            restaurant=CartRestaurantBrief.model_validate(restaurant),
            items=preview_items,
            total_paise=total_paise,
            delivery_address=delivery_address,
            delivery_lat=coords.lat,
            delivery_lng=coords.lng,
            eta=eta,
            requires_high_value_ack=requires_high_value_ack,
            expires_at=expires_at,
        )

    def acknowledge_high_value(
        self,
        db: Session,
        user_id: uuid.UUID,
        confirmation_token: str,
        *,
        now: datetime | None = None,
    ) -> HighValueAckResponse:
        """Record explicit server-side high-value acknowledgement for an owned confirmation."""
        if not isinstance(confirmation_token, str) or not confirmation_token.strip() or len(confirmation_token.strip()) > 64:
            raise ValidationDomainError(
                "Invalid confirmation token",
                code="INVALID_CONFIRMATION_TOKEN",
            )
        clean_token = confirmation_token.strip()
        current_time = self._normalize_utc(now)

        confirmation = db.scalar(
            select(OrderConfirmation)
            .where(
                OrderConfirmation.confirmation_token == clean_token,
                OrderConfirmation.user_id == user_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if confirmation is None:
            raise NotFoundError(
                "Order confirmation not found",
                code="CONFIRMATION_NOT_FOUND",
            )
        if confirmation.used_at is not None:
            raise ConflictError(
                "Order confirmation has already been used",
                code="CONFIRMATION_ALREADY_USED",
            )
        if confirmation.expires_at <= current_time:
            raise ConflictError(
                "Order confirmation has expired",
                code="CONFIRMATION_EXPIRED",
            )
        if not confirmation.requires_high_value_ack:
            raise ValidationDomainError(
                "Order confirmation does not require high-value acknowledgement",
                code="HIGH_VALUE_ACK_NOT_REQUIRED",
            )

        if confirmation.high_value_ack_granted_at is None:
            confirmation.high_value_ack_granted_at = current_time
            db.flush()

        return HighValueAckResponse(
            confirmation_token=confirmation.confirmation_token,
            snapshot_hash=confirmation.snapshot_hash,
            acknowledged=True,
            high_value_ack_granted_at=confirmation.high_value_ack_granted_at,
        )
