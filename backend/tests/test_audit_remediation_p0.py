"""P0 regression tests for Claude audit findings C-1, C-2, C-3, and M-3."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.ai.safety_policy import (
    extract_restriction_updates_from_message,
    is_explicit_cancel_confirmation_turn,
    is_explicit_confirmation_turn,
)
from app.ai.tool_executor import ControlledMCPToolExecutor
from app.db.enums import DietType, VegType
from app.db.models import (
    Base,
    Cart,
    CartItem,
    ConversationSession,
    Dish,
    Order,
    OrderConfirmation,
    Restaurant,
    User,
    UserProfile,
)
from app.db.session import engine
from app.schemas.auth import AuthenticatedUser
from app.schemas.chat import ConversationMessageOut
from app.schemas.order import PlaceOrderRequest
from app.schemas.order_confirmation import OrderPreviewRequest
from app.services.order_confirmation_service import OrderConfirmationService
from app.services.order_service import OrderService


@contextmanager
def _isolated_p0_schema(target_engine: Engine) -> Generator[Session, None, None]:
    if target_engine.url.host not in {"localhost", "127.0.0.1", "::1"}:
        raise RuntimeError(f"Refusing non-local host: {target_engine.url.host!r}")
    schema_name = f"test_p0_{uuid4().hex[:12]}"
    with target_engine.connect() as conn:
        if conn.execute(text("SELECT current_database()")).scalar() != "twiggy_genie_test":
            raise RuntimeError("Wrong test database")
        schema_created = False
        try:
            conn.execute(text(f'CREATE SCHEMA "{schema_name}"'))
            schema_created = True
            conn.execute(text(f'SET search_path TO "{schema_name}"'))
            conn.commit()
            Base.metadata.create_all(bind=conn)
            conn.commit()
            with Session(bind=conn) as db:
                yield db
        finally:
            conn.rollback()
            conn.execute(text("SET search_path TO public"))
            if schema_created:
                conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
            conn.commit()


@pytest.fixture()
def db_session() -> Generator[Session, None, None]:
    with _isolated_p0_schema(engine) as db:
        yield db


# --- C-1: Explicit order confirmation must reject questions, edits, and trailing clauses ---


@pytest.mark.parametrize(
    "message",
    [
        "Is my order confirmed?",
        "How do I confirm this?",
        "yes but make it two",
        "do it tomorrow",
        "Yes, show me desserts first",
        "please order me something else",
        "confirm?",
        "can you proceed with something spicy",
        "yes, add a coke",
        "approved if it arrives in 10 minutes",
        "go ahead and change the address",
        "yes no maybe",
        "please order a different biryani",
        "I want to confirm the restaurant rating",
    ],
)
def test_c1_ambiguous_or_modified_messages_are_not_confirmations(message: str) -> None:
    assert is_explicit_confirmation_turn(message) is False


@pytest.mark.parametrize(
    "message",
    [
        "yes",
        "Yes!",
        "yes.",
        "confirm",
        "confirmed",
        "go ahead",
        "proceed",
        "place the order",
        "place my order",
        "i confirm",
        "yes, confirm",
        "yes, please",
        "yes go ahead",
        "approve",
        "confirm order",
    ],
)
def test_c1_short_whole_message_affirmatives_are_accepted(message: str) -> None:
    assert is_explicit_confirmation_turn(message) is True


# --- C-2: Allergen negation, synonyms, and diet phrasings ---


def test_c2_negated_allergen_is_not_added_or_flagged() -> None:
    extracted = extract_restriction_updates_from_message("I'm not allergic to peanuts")
    assert extracted.uncertain_allergen_reason is None
    assert (
        extracted.session_update is None
        or "peanut" not in extracted.session_update.extra_allergens
    )


def test_c2_negated_unknown_allergen_does_not_fail_closed() -> None:
    extracted = extract_restriction_updates_from_message("I am not allergic to kiwi")
    assert extracted.uncertain_allergen_reason is None


def test_c2_common_nut_fish_sesame_allergens_detected() -> None:
    nuts = extract_restriction_updates_from_message("I am allergic to nuts")
    assert nuts.session_update is not None
    assert "tree_nut" in nuts.session_update.extra_allergens

    fish = extract_restriction_updates_from_message("I have a fish allergy")
    assert fish.uncertain_allergen_reason is not None or (
        fish.session_update is not None and "fish" in fish.session_update.extra_allergens
    )

    sesame = extract_restriction_updates_from_message("allergic to sesame")
    assert sesame.uncertain_allergen_reason is not None or (
        sesame.session_update is not None and "sesame" in sesame.session_update.extra_allergens
    )


def test_c2_common_diet_phrasings_detected() -> None:
    for phrase, expected in [
        ("I'm vegetarian", DietType.VEG),
        ("i am veg", DietType.VEG),
        ("no meat please", DietType.VEG),
        ("I'm jain", DietType.JAIN),
        ("jain", DietType.JAIN),
        ("I'm eggetarian", DietType.EGGETARIAN),
    ]:
        extracted = extract_restriction_updates_from_message(phrase)
        assert extracted.session_update is not None, f"missed diet in {phrase!r}"
        assert extracted.session_update.effective_diet == expected, f"wrong diet for {phrase!r}"


# --- M-3: Budget regex must ignore hyphenated time units and match more phrasings ---


def test_m3_budget_ignores_hyphenated_time_window() -> None:
    extracted = extract_restriction_updates_from_message(
        "I want dinner within 30-minute window"
    )
    assert (
        extracted.session_update is None
        or extracted.session_update.max_budget_paise is None
    )


@pytest.mark.parametrize(
    ("message", "expected_paise"),
    [
        ("my budget is 300", 30000),
        ("less than 300", 30000),
        ("300 rupees max", 30000),
        ("under 300, veg", 30000),
        ("within ₹450", 45000),
        ("under 1,250.50", 125050),
    ],
)
def test_m3_budget_additional_phrasings(message: str, expected_paise: int) -> None:
    extracted = extract_restriction_updates_from_message(message)
    assert extracted.session_update is not None, f"missed budget in {message!r}"
    assert extracted.session_update.max_budget_paise == expected_paise


# --- C-3: cancel_order must require explicit consent bound to exact order_id ---


def _seed_placed_order(db_session: Session) -> tuple[AuthenticatedUser, ConversationSession, Order]:
    from app.schemas.auth import ProfileUpdate, SignupRequest
    from app.services.auth_service import AuthService

    auth_svc = AuthService()
    signup = auth_svc.signup(
        db_session,
        SignupRequest(
            email=f"c3-{uuid4().hex[:8]}@example.com",
            password="StrongPassword123!",
            city="Bengaluru",
            diet=DietType.VEG,
            allergens=[],
        ),
    )
    auth_svc.update_profile(
        db_session,
        signup.user.id,
        ProfileUpdate(
            city="Bengaluru",
            diet=DietType.VEG,
            allergens=[],
            default_address="1 MG Road, Bengaluru",
            default_lat=12.9716,
            default_lng=77.5946,
        ),
    )
    rest = Restaurant(
        id=f"rc3{uuid4().hex[:6]}",
        name="C3 Kitchen",
        city="Bengaluru",
        cuisine="South Indian",
        description="Test restaurant",
        price_band=2,
        rating=4.5,
        open_hours="08:00-23:00",
        is_open=True,
        lat=12.9716,
        lng=77.5946,
    )
    dish = Dish(
        id=f"dc3{uuid4().hex[:6]}",
        restaurant_id=rest.id,
        name="Masala Dosa",
        veg_type=VegType.VEG,
        jain_friendly=False,
        spice_level=2,
        allergens=[],
        price_paise=15000,
        prep_minutes=15,
        rating=4.5,
    )
    conv = ConversationSession(
        user_id=signup.user.id,
        effective_diet=DietType.VEG,
        extra_allergens=[],
        version=1,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=24),
    )
    db_session.add_all([rest, dish, conv])
    db_session.flush()

    cart = Cart(user_id=signup.user.id, restaurant_id=rest.id, version=1)
    db_session.add(cart)
    db_session.flush()
    db_session.add(
        CartItem(cart_id=cart.id, dish_id=dish.id, quantity=1)
    )
    db_session.flush()

    preview = OrderConfirmationService().preview_order(
        db_session,
        signup.user.id,
        OrderPreviewRequest(
            delivery_address="1 MG Road, Bengaluru",
            delivery_lat=12.9716,
            delivery_lng=77.5946,
        ),
        session_id=conv.id,
    )
    order = OrderService().place_order(
        db_session,
        signup.user.id,
        PlaceOrderRequest(
            confirmation_token=preview.confirmation_token,
            idempotency_key=f"idem-{uuid4().hex[:8]}",
        ),
    )
    db_session.flush()
    auth_user = AuthenticatedUser(
        user_id=signup.user.id,
        scope="user",
        expires_at=signup.expires_at,
    )
    return auth_user, conv, db_session.scalar(select(Order).where(Order.id == order.id))


def test_c3_cancel_order_blocked_without_explicit_confirmation(db_session: Session) -> None:
    auth_user, conv, order = _seed_placed_order(db_session)
    executor = ControlledMCPToolExecutor(
        db=db_session,
        auth_user=auth_user,
        session_id=conv.id,
        history=[],
        user_message="where is my food?",
    )
    outcome = executor.execute_tool("cancel_order", {"order_id": str(order.id)})
    assert outcome.is_error is True
    assert outcome.payload["error"]["code"] == "CANCEL_CONFIRMATION_REQUIRED"


def test_c3_cancel_order_blocked_when_order_id_not_confirmed_in_prompt(db_session: Session) -> None:
    auth_user, conv, order = _seed_placed_order(db_session)
    other_id = str(uuid4())
    now = datetime.now(timezone.utc)
    history = [
        ConversationMessageOut(
            id=uuid4(),
            session_id=conv.id,
            sequence_no=1,
            role="assistant",
            content=f"Do you want me to cancel order {other_id}?",
            created_at=now - timedelta(seconds=10),
        )
    ]
    executor = ControlledMCPToolExecutor(
        db=db_session,
        auth_user=auth_user,
        session_id=conv.id,
        history=history,
        user_message="yes, cancel it",
    )
    outcome = executor.execute_tool("cancel_order", {"order_id": str(order.id)})
    assert outcome.is_error is True
    assert outcome.payload["error"]["code"] == "CANCEL_CONFIRMATION_REQUIRED"


def test_c3_cancel_order_allowed_with_explicit_confirmation_for_exact_order(
    db_session: Session,
) -> None:
    auth_user, conv, order = _seed_placed_order(db_session)
    now = datetime.now(timezone.utc)
    history = [
        ConversationMessageOut(
            id=uuid4(),
            session_id=conv.id,
            sequence_no=1,
            role="assistant",
            content=f"Are you sure you want to cancel order {order.id}?",
            created_at=now - timedelta(seconds=10),
        )
    ]
    executor = ControlledMCPToolExecutor(
        db=db_session,
        auth_user=auth_user,
        session_id=conv.id,
        history=history,
        user_message="yes, cancel order",
    )
    outcome = executor.execute_tool("cancel_order", {"order_id": str(order.id)})
    assert outcome.is_error is False
    assert outcome.payload["status"] == "CANCELLED"
    assert is_explicit_cancel_confirmation_turn("yes, cancel order") is True


# --- H-5: High-value second confirmation allows "yes" then "yes" on distinct turn ---


def test_h5_high_value_yes_then_yes_succeeds_after_warning(db_session: Session) -> None:
    from app.schemas.auth import ProfileUpdate, SignupRequest
    from app.services.auth_service import AuthService

    auth_svc = AuthService()
    signup = auth_svc.signup(
        db_session,
        SignupRequest(
            email=f"h5-{uuid4().hex[:8]}@example.com",
            password="StrongPassword123!",
            city="Bengaluru",
            diet=DietType.VEG,
            allergens=[],
        ),
    )
    auth_svc.update_profile(
        db_session,
        signup.user.id,
        ProfileUpdate(
            city="Bengaluru",
            diet=DietType.VEG,
            allergens=[],
            default_address="1 MG Road, Bengaluru",
            default_lat=12.9716,
            default_lng=77.5946,
        ),
    )
    rest = Restaurant(
        id=f"rh5{uuid4().hex[:6]}",
        name="H5 Feast",
        city="Bengaluru",
        cuisine="North Indian",
        description="Test feast restaurant",
        price_band=3,
        rating=4.7,
        open_hours="08:00-23:00",
        is_open=True,
        lat=12.9716,
        lng=77.5946,
    )
    dish = Dish(
        id=f"dh5{uuid4().hex[:6]}",
        restaurant_id=rest.id,
        name="Royal Thali",
        veg_type=VegType.VEG,
        jain_friendly=False,
        spice_level=2,
        allergens=[],
        price_paise=250000,
        prep_minutes=20,
        rating=4.7,
    )
    conv = ConversationSession(
        user_id=signup.user.id,
        effective_diet=DietType.VEG,
        extra_allergens=[],
        version=1,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=24),
    )
    db_session.add_all([rest, dish, conv])
    db_session.flush()

    cart = Cart(user_id=signup.user.id, restaurant_id=rest.id, version=1)
    db_session.add(cart)
    db_session.flush()
    db_session.add(
        CartItem(cart_id=cart.id, dish_id=dish.id, quantity=1)
    )
    db_session.flush()

    preview = OrderConfirmationService().preview_order(
        db_session,
        signup.user.id,
        OrderPreviewRequest(
            delivery_address="1 MG Road, Bengaluru",
            delivery_lat=12.9716,
            delivery_lng=77.5946,
        ),
        session_id=conv.id,
    )
    assert preview.requires_high_value_ack is True

    auth_user = AuthenticatedUser(
        user_id=signup.user.id,
        scope="user",
        expires_at=signup.expires_at,
    )
    now = datetime.now(timezone.utc)

    # First "yes" after plain preview (no high-value warning yet) must NOT place the order
    plain_history = [
        ConversationMessageOut(
            id=uuid4(),
            session_id=conv.id,
            sequence_no=1,
            role="assistant",
            content="Order preview ready: Royal Thali total ₹2,500.00. Confirm?",
            created_at=now,
        ),
    ]
    exec1 = ControlledMCPToolExecutor(
        db=db_session,
        auth_user=auth_user,
        session_id=conv.id,
        history=plain_history,
        user_message="yes",
    )
    out1 = exec1.execute_tool("place_order", {"confirmation_token": preview.confirmation_token})
    assert out1.is_error is True
    assert out1.payload["error"]["code"] == "HIGH_VALUE_SECOND_ACK_REQUIRED"

    # Second "yes" after explicit high-value warning must succeed even though text is also "yes"
    warned_history = [
        *plain_history,
        ConversationMessageOut(
            id=uuid4(),
            session_id=conv.id,
            sequence_no=2,
            role="user",
            content="yes",
            created_at=now + timedelta(seconds=1),
        ),
        ConversationMessageOut(
            id=uuid4(),
            session_id=conv.id,
            sequence_no=3,
            role="assistant",
            content="This is a high-value order above ₹2,000 totalling ₹2,500.00. Please confirm again to place it.",
            created_at=now + timedelta(seconds=2),
        ),
    ]
    exec2 = ControlledMCPToolExecutor(
        db=db_session,
        auth_user=auth_user,
        session_id=conv.id,
        history=warned_history,
        user_message="yes",
    )
    out2 = exec2.execute_tool("place_order", {"confirmation_token": preview.confirmation_token})
    assert out2.is_error is False
    assert out2.payload["status"] == "PLACED"
