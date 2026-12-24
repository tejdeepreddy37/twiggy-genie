"""Transactional order placement, deterministic status simulation, tracking, and cancellation."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.db.enums import OrderStatus
from app.db.models import (
    Cart,
    CartItem,
    ConversationSession,
    Dish,
    Order,
    OrderConfirmation,
    OrderItem,
    Restaurant,
    User,
    UserProfile,
)
from app.schemas.order import (
    CancelOrderResponse,
    OrderItemOut,
    OrderListResponse,
    OrderOut,
    PlaceOrderRequest,
)
from app.services.exceptions import (
    ConflictError,
    NotFoundError,
    RestrictionViolationError,
    ValidationDomainError,
)
from app.services.guardrail_service import GuardrailService
from app.services.order_confirmation_service import OrderConfirmationService

_STATUS_RANK: dict[OrderStatus, int] = {
    OrderStatus.PLACED: 0,
    OrderStatus.ACCEPTED: 1,
    OrderStatus.PREPARING: 2,
    OrderStatus.OUT_FOR_DELIVERY: 3,
    OrderStatus.DELIVERED: 4,
}
_CANCELLABLE_STATUSES: frozenset[OrderStatus] = frozenset(
    {OrderStatus.PLACED, OrderStatus.ACCEPTED, OrderStatus.PREPARING}
)


class OrderService:
    """Handles atomic order placement, deterministic tracking simulation, and cancellation."""

    def __init__(self, guardrail_service: GuardrailService | None = None) -> None:
        self._guardrail = guardrail_service or GuardrailService()

    @staticmethod
    def _normalize_utc(dt: datetime | None) -> datetime:
        current = dt or datetime.now(timezone.utc)
        if current.tzinfo is None:
            return current.replace(tzinfo=timezone.utc)
        return current

    @staticmethod
    def _validate_token(token: object) -> str:
        if not isinstance(token, str) or not token.strip() or len(token.strip()) > 64:
            raise ValidationDomainError(
                "Invalid confirmation token",
                code="INVALID_CONFIRMATION_TOKEN",
            )
        return token.strip()

    @staticmethod
    def _validate_order_id(order_id: object) -> str:
        if not isinstance(order_id, str) or not order_id.strip() or len(order_id.strip()) > 24:
            raise ValidationDomainError(
                "Invalid order_id",
                code="INVALID_ORDER_ID",
            )
        return order_id.strip()

    @staticmethod
    def _scope_idempotency_key(user_id: uuid.UUID, raw_key: str | None) -> tuple[str | None, int | None]:
        if raw_key is None:
            return None, None
        cleaned = raw_key.strip()
        if not cleaned or len(cleaned) > 64:
            raise ValidationDomainError(
                "idempotency_key must be between 1 and 64 characters",
                code="INVALID_IDEMPOTENCY_KEY",
            )
        digest = hashlib.sha256(f"{user_id}:{cleaned}".encode("utf-8")).digest()
        scoped_key = digest.hex()
        lock_key = int.from_bytes(digest[:8], byteorder="big", signed=True)
        return scoped_key, lock_key

    @staticmethod
    def _simulate_status(
        persisted_status: OrderStatus,
        created_at: datetime,
        prep_minutes: int,
        eta_minutes: int,
        now: datetime,
    ) -> OrderStatus:
        if persisted_status in (OrderStatus.CANCELLED, OrderStatus.DELIVERED):
            return persisted_status

        created_utc = (
            created_at.replace(tzinfo=timezone.utc)
            if created_at.tzinfo is None
            else created_at
        )
        elapsed = max(timedelta(0), now - created_utc)

        if elapsed >= timedelta(minutes=eta_minutes):
            candidate = OrderStatus.DELIVERED
        elif elapsed >= timedelta(minutes=prep_minutes):
            candidate = OrderStatus.OUT_FOR_DELIVERY
        elif elapsed >= timedelta(minutes=3):
            candidate = OrderStatus.PREPARING
        elif elapsed >= timedelta(minutes=1):
            candidate = OrderStatus.ACCEPTED
        else:
            candidate = OrderStatus.PLACED

        if _STATUS_RANK[candidate] > _STATUS_RANK[persisted_status]:
            return candidate
        return persisted_status

    @staticmethod
    def _build_order_out(
        order: Order,
        restaurant_name: str,
        prep_minutes: int,
        items: list[OrderItem],
    ) -> OrderOut:
        sorted_items = sorted(items, key=lambda i: i.dish_id)
        item_outs = [
            OrderItemOut(
                dish_id=item.dish_id,
                dish_name_snapshot=item.dish_name_snapshot,
                unit_price_paise=item.unit_price_paise,
                quantity=item.quantity,
                line_total_paise=item.unit_price_paise * item.quantity,
            )
            for item in sorted_items
        ]
        return OrderOut(
            id=order.id,
            restaurant_id=order.restaurant_id,
            restaurant_name=restaurant_name,
            status=OrderStatus(order.status),
            total_paise=order.total_paise,
            delivery_address=order.delivery_address,
            delivery_lat=order.delivery_lat,
            delivery_lng=order.delivery_lng,
            prep_minutes=prep_minutes,
            eta_minutes=order.eta_minutes,
            items=item_outs,
            created_at=order.created_at,
            updated_at=order.updated_at,
        )

    def _load_existing_order_out(
        self,
        db: Session,
        order: Order,
        confirmation: OrderConfirmation,
    ) -> OrderOut:
        operational = confirmation.snapshot_payload["operational"]
        restaurant_name = str(operational["restaurant_name"])
        prep_minutes = int(operational["prep_minutes"])
        items = list(
            db.scalars(
                select(OrderItem)
                .where(OrderItem.order_id == order.id)
                .order_by(OrderItem.dish_id)
                .execution_options(populate_existing=True)
            )
        )
        return self._build_order_out(order, restaurant_name, prep_minutes, items)

    def place_order(
        self,
        db: Session,
        user_id: uuid.UUID,
        request: PlaceOrderRequest,
        *,
        now: datetime | None = None,
    ) -> OrderOut:
        """Atomically validate confirmation snapshot, guardrails, and place an order."""
        clean_token = self._validate_token(request.confirmation_token)
        scoped_key, lock_key = self._scope_idempotency_key(user_id, request.idempotency_key)
        current_time = self._normalize_utc(now)

        # 0. Non-locking user-scoped discovery for lock-order IDs only
        discovered = db.execute(
            select(
                OrderConfirmation.id,
                OrderConfirmation.cart_id,
                OrderConfirmation.session_id,
            ).where(
                OrderConfirmation.confirmation_token == clean_token,
                OrderConfirmation.user_id == user_id,
            )
        ).one_or_none()
        if discovered is None:
            raise NotFoundError(
                "Order confirmation not found",
                code="CONFIRMATION_NOT_FOUND",
            )
        discovered_cart_id = discovered.cart_id
        discovered_session_id = discovered.session_id

        # 1. Lock User and UserProfile (FOR SHARE)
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

        # 2. Lock optional ConversationSession (FOR SHARE)
        session_row: ConversationSession | None = None
        if discovered_session_id is not None:
            session_row = db.scalar(
                select(ConversationSession)
                .where(
                    ConversationSession.id == discovered_session_id,
                    ConversationSession.user_id == user_id,
                )
                .with_for_update(read=True)
                .execution_options(populate_existing=True)
            )
            if session_row is None or session_row.expires_at <= current_time:
                raise ConflictError(
                    "Conversation session is missing or expired; please preview again",
                    code="STALE_CONFIRMATION",
                )

        # 3. Lock Cart and CartItems (FOR UPDATE)
        cart = db.scalar(
            select(Cart)
            .where(Cart.id == discovered_cart_id, Cart.user_id == user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if cart is None:
            raise ConflictError(
                "Cart no longer exists; please preview again",
                code="STALE_CONFIRMATION",
            )
        cart_items = list(
            db.scalars(
                select(CartItem)
                .where(CartItem.cart_id == cart.id)
                .order_by(CartItem.dish_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )

        # 4. Lock OrderConfirmation (FOR UPDATE) and revalidate discovery bindings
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
        if confirmation.cart_id != cart.id or confirmation.session_id != discovered_session_id:
            raise ConflictError(
                "Confirmation bindings changed; please preview again",
                code="STALE_CONFIRMATION",
            )

        # 5. Atomic idempotency check via transaction-scoped advisory lock + Orders
        if scoped_key is not None and lock_key is not None:
            db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": lock_key})
            existing_order = db.scalar(
                select(Order)
                .where(
                    Order.user_id == user_id,
                    Order.idempotency_key == scoped_key,
                )
                .with_for_update(read=True)
                .execution_options(populate_existing=True)
            )
            if existing_order is not None:
                if existing_order.confirmation_id != confirmation.id:
                    raise ConflictError(
                        "Idempotency key has already been used for a different confirmation",
                        code="IDEMPOTENCY_KEY_CONFLICT",
                    )
                return self._load_existing_order_out(db, existing_order, confirmation)

        # 6. Validate confirmation state, high-value consent, and version bindings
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
        if confirmation.requires_high_value_ack and confirmation.high_value_ack_granted_at is None:
            raise RestrictionViolationError(
                "Orders above ₹2,000 require explicit high-value acknowledgement",
                code="HIGH_VALUE_ACK_REQUIRED",
            )
        if profile.version != confirmation.profile_version:
            raise ConflictError(
                "User profile changed since preview; please preview again",
                code="STALE_CONFIRMATION",
            )
        if session_row is not None and session_row.version != confirmation.session_version:
            raise ConflictError(
                "Conversation session changed since preview; please preview again",
                code="STALE_CONFIRMATION",
            )
        if not cart_items or cart.version != confirmation.cart_version:
            raise ConflictError(
                "Cart changed since preview; please preview again",
                code="STALE_CONFIRMATION",
            )

        restrictions = self._guardrail.resolve_effective_restrictions(
            db,
            user_id,
            session_id=confirmation.session_id,
            now=current_time,
        )

        # 7. Lock Restaurants (FOR SHARE) then Dishes (FOR SHARE)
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

        item_rest_ids: set[str] = set()
        for item in cart_items:
            dish = locked_dishes.get(item.dish_id)
            if dish is None:
                raise NotFoundError(f"Dish {item.dish_id} not found", code="DISH_NOT_FOUND")
            if dish.restaurant_id not in locked_restaurants:
                raise NotFoundError(
                    f"Restaurant {dish.restaurant_id} not found",
                    code="RESTAURANT_NOT_FOUND",
                )
            item_rest_ids.add(dish.restaurant_id)

        if cart.restaurant_id is None or len(item_rest_ids) != 1:
            raise ConflictError(
                "Cart state is inconsistent; please preview again",
                code="STALE_CONFIRMATION",
            )
        if next(iter(item_rest_ids)) != cart.restaurant_id:
            raise ConflictError(
                "Cart restaurant mismatch; please preview again",
                code="STALE_CONFIRMATION",
            )
        restaurant = locked_restaurants.get(cart.restaurant_id)
        if restaurant is None:
            raise NotFoundError(
                f"Restaurant {cart.restaurant_id} not found",
                code="RESTAURANT_NOT_FOUND",
            )

        self._guardrail.assert_restaurant_open(restaurant)

        total_paise = 0
        canonical_items: list[tuple[str, int, int]] = []
        for item in cart_items:
            dish = locked_dishes[item.dish_id]
            self._guardrail.assert_dish_allowed(dish, restrictions)
            total_paise += dish.price_paise * item.quantity
            canonical_items.append((dish.id, item.quantity, dish.price_paise))

        self._guardrail.assert_within_budget(total_paise, restrictions)

        canonical_orig = confirmation.snapshot_payload["canonical"]
        delivery_address = str(canonical_orig["delivery_address"])
        delivery_lat = float(canonical_orig["delivery_lat"])
        delivery_lng = float(canonical_orig["delivery_lng"])

        recomputed_snapshot = OrderConfirmationService.build_canonical_snapshot(
            user_id=user_id,
            cart_id=cart.id,
            cart_version=cart.version,
            profile_version=profile.version,
            session_id=confirmation.session_id,
            session_version=confirmation.session_version,
            effective_restrictions=restrictions,
            delivery_address=delivery_address,
            delivery_lat=delivery_lat,
            delivery_lng=delivery_lng,
            items=canonical_items,
            total_paise=total_paise,
        )
        recomputed_hash = OrderConfirmationService.compute_snapshot_hash(recomputed_snapshot)
        if (
            recomputed_hash != confirmation.snapshot_hash
            or total_paise != confirmation.total_paise
        ):
            raise ConflictError(
                "Order snapshot changed since preview; please preview again",
                code="STALE_CONFIRMATION",
            )

        # 8. Persist Order & OrderItems using immutable preview ETA/prep metadata
        operational = confirmation.snapshot_payload["operational"]
        prep_minutes = int(operational["prep_minutes"])
        eta_minutes = int(operational["eta_minutes"])

        order_id = f"ORD-{secrets.token_hex(10).upper()}"
        order = Order(
            id=order_id,
            user_id=user_id,
            restaurant_id=restaurant.id,
            confirmation_id=confirmation.id,
            idempotency_key=scoped_key,
            status=OrderStatus.PLACED.value,
            total_paise=total_paise,
            delivery_address=delivery_address,
            delivery_lat=delivery_lat,
            delivery_lng=delivery_lng,
            eta_minutes=eta_minutes,
            created_at=current_time,
            updated_at=current_time,
        )
        db.add(order)

        order_items: list[OrderItem] = []
        for item in cart_items:
            dish = locked_dishes[item.dish_id]
            oi = OrderItem(
                order_id=order_id,
                dish_id=dish.id,
                dish_name_snapshot=dish.name,
                unit_price_paise=dish.price_paise,
                quantity=item.quantity,
            )
            db.add(oi)
            order_items.append(oi)

        confirmation.used_at = current_time
        for item in cart_items:
            db.delete(item)
        cart.restaurant_id = None
        cart.version += 1
        db.flush()

        restaurant_name = str(operational["restaurant_name"])
        return self._build_order_out(order, restaurant_name, prep_minutes, order_items)

    def _lock_order_graph(
        self,
        db: Session,
        user_id: uuid.UUID,
        clean_order_id: str,
    ) -> tuple[Order, OrderConfirmation, Restaurant, list[OrderItem]]:
        # 0. Non-locking user-scoped discovery for IDs
        discovered = db.execute(
            select(Order.confirmation_id, Order.restaurant_id).where(
                Order.id == clean_order_id,
                Order.user_id == user_id,
            )
        ).one_or_none()
        if discovered is None:
            raise NotFoundError("Order not found", code="ORDER_NOT_FOUND")

        discovered_dish_ids = sorted(
            set(
                db.scalars(
                    select(OrderItem.dish_id).where(OrderItem.order_id == clean_order_id)
                ).all()
            )
        )

        # 1. Lock OrderConfirmation (FOR SHARE)
        confirmation = db.scalar(
            select(OrderConfirmation)
            .where(
                OrderConfirmation.id == discovered.confirmation_id,
                OrderConfirmation.user_id == user_id,
            )
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
        if confirmation is None:
            raise NotFoundError("Order confirmation not found", code="CONFIRMATION_NOT_FOUND")

        # 2. Lock Order (FOR UPDATE) and revalidate
        order = db.scalar(
            select(Order)
            .where(Order.id == clean_order_id, Order.user_id == user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if order is None:
            raise NotFoundError("Order not found", code="ORDER_NOT_FOUND")
        if order.confirmation_id != confirmation.id:
            raise ConflictError("Order confirmation binding mismatch", code="ORDER_INCONSISTENT_STATE")

        # 3. Lock Restaurant (FOR SHARE)
        restaurant = db.scalar(
            select(Restaurant)
            .where(Restaurant.id == order.restaurant_id)
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
        if restaurant is None:
            raise NotFoundError(
                f"Restaurant {order.restaurant_id} not found",
                code="RESTAURANT_NOT_FOUND",
            )

        # 4. Lock required Dishes (FOR SHARE) in sorted order
        locked_dishes: dict[str, Dish] = {}
        if discovered_dish_ids:
            locked_dishes = {
                d.id: d
                for d in db.scalars(
                    select(Dish)
                    .where(Dish.id.in_(discovered_dish_ids))
                    .order_by(Dish.id)
                    .with_for_update(read=True)
                    .execution_options(populate_existing=True)
                )
            }

        # 5. Consistent OrderItem read
        items = list(
            db.scalars(
                select(OrderItem)
                .where(OrderItem.order_id == order.id)
                .order_by(OrderItem.dish_id)
                .execution_options(populate_existing=True)
            )
        )
        for item in items:
            if item.dish_id not in locked_dishes:
                raise NotFoundError(f"Dish {item.dish_id} not found", code="DISH_NOT_FOUND")

        return order, confirmation, restaurant, items

    def track_order(
        self,
        db: Session,
        user_id: uuid.UUID,
        order_id: str,
        *,
        now: datetime | None = None,
    ) -> OrderOut:
        """Advance and return the authenticated user's order using deterministic simulation."""
        clean_order_id = self._validate_order_id(order_id)
        current_time = self._normalize_utc(now)

        order, confirmation, restaurant, items = self._lock_order_graph(
            db, user_id, clean_order_id
        )
        operational = confirmation.snapshot_payload["operational"]
        prep_minutes = int(operational["prep_minutes"])
        restaurant_name = str(operational["restaurant_name"])
        persisted = OrderStatus(order.status)
        simulated = self._simulate_status(
            persisted,
            order.created_at,
            prep_minutes,
            order.eta_minutes,
            current_time,
        )
        if simulated != persisted:
            order.status = simulated.value
            order.updated_at = current_time
            db.flush()

        return self._build_order_out(order, restaurant_name, prep_minutes, items)

    def cancel_order(
        self,
        db: Session,
        user_id: uuid.UUID,
        order_id: str,
        *,
        now: datetime | None = None,
    ) -> CancelOrderResponse:
        """Cancel an owned order in PLACED/ACCEPTED/PREPARING, or report rejection cleanly."""
        clean_order_id = self._validate_order_id(order_id)
        current_time = self._normalize_utc(now)

        order, confirmation, _, _ = self._lock_order_graph(db, user_id, clean_order_id)
        prep_minutes = int(confirmation.snapshot_payload["operational"]["prep_minutes"])
        persisted = OrderStatus(order.status)
        simulated = self._simulate_status(
            persisted,
            order.created_at,
            prep_minutes,
            order.eta_minutes,
            current_time,
        )

        if simulated == OrderStatus.CANCELLED:
            return CancelOrderResponse(
                order_id=order.id,
                cancelled=True,
                status=OrderStatus.CANCELLED,
                refunded_paise=0,
                simulated_order_total_paise=order.total_paise,
                reason="Order already cancelled; no payment captured",
            )

        if simulated in _CANCELLABLE_STATUSES:
            order.status = OrderStatus.CANCELLED.value
            order.updated_at = current_time
            db.flush()
            return CancelOrderResponse(
                order_id=order.id,
                cancelled=True,
                status=OrderStatus.CANCELLED,
                refunded_paise=0,
                simulated_order_total_paise=order.total_paise,
                reason="Cancelled (simulated; no payment captured)",
            )

        if simulated != persisted:
            order.status = simulated.value
            order.updated_at = current_time
            db.flush()

        return CancelOrderResponse(
            order_id=order.id,
            cancelled=False,
            status=simulated,
            refunded_paise=0,
            simulated_order_total_paise=order.total_paise,
            reason=f"Order cannot be cancelled in state {simulated.value}",
        )

    def list_orders(
        self,
        db: Session,
        user_id: uuid.UUID,
        *,
        now: datetime | None = None,
    ) -> OrderListResponse:
        """List all orders owned by the authenticated user with monotonic status simulation."""
        current_time = self._normalize_utc(now)

        # 0. Non-locking user-scoped discovery for global lock order
        discovered = db.execute(
            select(Order.id, Order.confirmation_id)
            .where(Order.user_id == user_id)
            .order_by(Order.created_at.desc(), Order.id.desc())
        ).all()
        if not discovered:
            return OrderListResponse(items=[], total=0)

        conf_ids = sorted({row.confirmation_id for row in discovered})
        discovered_order_ids = [row.id for row in discovered]

        # 1. Lock OrderConfirmations (FOR SHARE) in sorted order before Orders
        confirmations = {
            c.id: c
            for c in db.scalars(
                select(OrderConfirmation)
                .where(
                    OrderConfirmation.id.in_(conf_ids),
                    OrderConfirmation.user_id == user_id,
                )
                .order_by(OrderConfirmation.id)
                .with_for_update(read=True)
                .execution_options(populate_existing=True)
            )
        }

        # 2. Lock Orders (FOR UPDATE) in deterministic order
        orders = list(
            db.scalars(
                select(Order)
                .where(
                    Order.id.in_(discovered_order_ids),
                    Order.user_id == user_id,
                )
                .order_by(Order.created_at.desc(), Order.id.desc())
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )
        if not orders:
            return OrderListResponse(items=[], total=0)

        order_ids = [o.id for o in orders]
        all_items = list(
            db.scalars(
                select(OrderItem)
                .where(OrderItem.order_id.in_(order_ids))
                .order_by(OrderItem.order_id, OrderItem.dish_id)
                .execution_options(populate_existing=True)
            )
        )
        items_by_order: dict[str, list[OrderItem]] = {}
        for item in all_items:
            items_by_order.setdefault(item.order_id, []).append(item)

        out_items: list[OrderOut] = []
        status_updated = False
        for order in orders:
            confirmation = confirmations.get(order.confirmation_id)
            if confirmation is None:
                raise NotFoundError(
                    "Order confirmation not found",
                    code="CONFIRMATION_NOT_FOUND",
                )
            operational = confirmation.snapshot_payload["operational"]
            prep_minutes = int(operational["prep_minutes"])
            restaurant_name = str(operational["restaurant_name"])
            persisted = OrderStatus(order.status)
            simulated = self._simulate_status(
                persisted,
                order.created_at,
                prep_minutes,
                order.eta_minutes,
                current_time,
            )
            if simulated != persisted:
                order.status = simulated.value
                order.updated_at = current_time
                status_updated = True
            out_items.append(
                self._build_order_out(
                    order,
                    restaurant_name,
                    prep_minutes,
                    items_by_order.get(order.id, []),
                )
            )

        if status_updated:
            db.flush()

        return OrderListResponse(items=out_items, total=len(out_items))
