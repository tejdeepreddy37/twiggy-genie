"""P1/P2 regression tests for Claude audit findings H-1, H-2, H-3, and M-4."""

from __future__ import annotations

import uuid
from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.ai import AgentOrchestrator, LLMResponse, MockLLMProvider, ToolCallProposal
from app.db.enums import DietType, VegType
from app.db.models import Base, Cart, CartItem, ConversationSession, Dish, Order, Restaurant
from app.db.session import engine
from app.mcp.server import _dispatch_tool_call
from app.schemas.auth import AuthenticatedUser, ProfileUpdate, SignupRequest
from app.schemas.chat import ChatRequest
from app.schemas.order_confirmation import OrderPreviewRequest
from app.services.auth_service import AuthService
from app.services.conversation_service import ConversationService
from app.services.order_confirmation_service import OrderConfirmationService


@contextmanager
def _isolated_p1_schema(target_engine: Engine) -> Generator[Session, None, None]:
    if target_engine.url.host not in {"localhost", "127.0.0.1", "::1"}:
        raise RuntimeError(f"Refusing non-local host: {target_engine.url.host!r}")
    schema_name = f"test_p1_{uuid.uuid4().hex[:12]}"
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


def _create_user(db: Session, *, diet: DietType = DietType.VEG) -> AuthenticatedUser:
    auth_svc = AuthService()
    signup = auth_svc.signup(
        db,
        SignupRequest(
            email=f"p1-{uuid.uuid4().hex[:8]}@example.com",
            password="StrongPassword123!",
            city="Bengaluru",
            diet=diet,
            allergens=[],
        ),
    )
    auth_svc.update_profile(
        db,
        signup.user.id,
        ProfileUpdate(
            city="Bengaluru",
            diet=diet,
            allergens=[],
            default_address="1 MG Road, Bengaluru",
            default_lat=12.9716,
            default_lng=77.5946,
        ),
    )
    return AuthenticatedUser(
        user_id=signup.user.id,
        scope="user",
        expires_at=signup.expires_at,
    )


def _seed_catalog(db: Session, *, price_paise: int = 250000) -> tuple[Restaurant, Dish]:
    rest = Restaurant(
        id=f"rp1{uuid.uuid4().hex[:6]}",
        name="P1 Kitchen",
        city="Bengaluru",
        cuisine="North Indian",
        description="Test restaurant",
        price_band=3,
        rating=4.6,
        open_hours="08:00-23:00",
        is_open=True,
        lat=12.9716,
        lng=77.5946,
    )
    dish = Dish(
        id=f"dp1{uuid.uuid4().hex[:6]}",
        restaurant_id=rest.id,
        name="Feast Platter",
        veg_type=VegType.VEG,
        jain_friendly=False,
        spice_level=2,
        allergens=[],
        price_paise=price_paise,
        prep_minutes=20,
        rating=4.6,
    )
    db.add_all([rest, dish])
    db.flush()
    return rest, dish


def test_h1_h2_provider_error_sets_failed_turn_status_and_preserves_on_replay() -> None:
    with _isolated_p1_schema(engine) as db:
        db.begin()
        user = _create_user(db)
        db.commit()

        llm = MockLLMProvider(
            scripted_responses=[
                LLMResponse(text="Provider unavailable", finish_reason="error"),
            ]
        )
        svc = ConversationService(default_executor=AgentOrchestrator(llm_provider=llm))

        db.begin()
        r1 = svc.process_chat_turn(
            db,
            user,
            ChatRequest(message="Find veg food", client_message_id="retry-err-1"),
        )
        db.commit()
        assert r1.turn_status == "failed"

        # H-2: Replaying same client_message_id MUST preserve turn_status='failed'
        db.begin()
        r2 = svc.process_chat_turn(
            db,
            user,
            ChatRequest(
                session_id=r1.session_id,
                message="Find veg food",
                client_message_id="retry-err-1",
            ),
        )
        db.commit()
        assert r2.deduplicated is True
        assert r2.turn_status == "failed"


def test_h3_first_message_retry_without_session_id_deduplicates_session() -> None:
    with _isolated_p1_schema(engine) as db:
        db.begin()
        user = _create_user(db)
        db.commit()

        llm = MockLLMProvider(
            scripted_responses=[
                LLMResponse(text="Hello! How can I help?", finish_reason="stop"),
                LLMResponse(text="Should not be called", finish_reason="stop"),
            ]
        )
        svc = ConversationService(default_executor=AgentOrchestrator(llm_provider=llm))

        db.begin()
        r1 = svc.process_chat_turn(
            db,
            user,
            ChatRequest(message="Hi Genie", client_message_id="first-msg-dedup-1"),
        )
        db.commit()

        # Retry with session_id=None and same client_message_id
        db.begin()
        r2 = svc.process_chat_turn(
            db,
            user,
            ChatRequest(message="Hi Genie", client_message_id="first-msg-dedup-1"),
        )
        db.commit()

        assert r2.deduplicated is True
        assert r2.session_id == r1.session_id
        assert r2.user_message_id == r1.user_message_id
        session_count = int(
            db.scalar(
                select(func.count(ConversationSession.id)).where(
                    ConversationSession.user_id == user.user_id
                )
            )
            or 0
        )
        assert session_count == 1


def test_h1_partial_status_when_error_follows_successful_add_to_cart() -> None:
    with _isolated_p1_schema(engine) as db:
        db.begin()
        user = _create_user(db)
        _rest, dish = _seed_catalog(db, price_paise=25000)
        dish_id = dish.id
        db.commit()

        llm = MockLLMProvider(
            scripted_responses=[
                LLMResponse(
                    tool_calls=[
                        ToolCallProposal(
                            id="atc-1",
                            name="add_to_cart",
                            arguments={"dish_id": dish_id, "quantity": 1},
                        )
                    ],
                    finish_reason="tool_calls",
                ),
                LLMResponse(text="Upstream 429 rate limit", finish_reason="error"),
            ]
        )
        svc = ConversationService(default_executor=AgentOrchestrator(llm_provider=llm))

        res = svc.process_chat_turn(
            db,
            user,
            ChatRequest(message="Add feast platter"),
        )
        db.commit()

        assert res.turn_status == "partial"
        assert "review your cart" in res.reply.lower()
        assert any(a.tool_name == "add_to_cart" and a.status == "ok" for a in res.tool_actions)


def test_m4_mcp_place_order_rejects_unacknowledged_high_value_even_with_flag() -> None:
    with _isolated_p1_schema(engine) as db:
        db.begin()
        user = _create_user(db)
        rest, dish = _seed_catalog(db, price_paise=250000)
        cart = Cart(user_id=user.user_id, restaurant_id=rest.id, version=1)
        db.add(cart)
        db.flush()
        db.add(CartItem(cart_id=cart.id, dish_id=dish.id, quantity=1))
        db.flush()
        preview = OrderConfirmationService().preview_order(
            db,
            user.user_id,
            OrderPreviewRequest(
                delivery_address="1 MG Road, Bengaluru",
                delivery_lat=12.9716,
                delivery_lng=77.5946,
            ),
        )
        assert preview.requires_high_value_ack is True

        # Passing high_value_acknowledged=True directly via MCP MUST NOT bypass persisted server ack
        from app.services.cart_service import CartService
        from app.services.catalog_service import CatalogService
        from app.services.order_service import OrderService

        tool_res = _dispatch_tool_call(
            "place_order",
            {
                "confirmation_token": preview.confirmation_token,
                "high_value_acknowledged": True,
                "idempotency_key": f"m4-{uuid.uuid4().hex[:8]}",
            },
            auth_user=user,
            db=db,
            catalog_service=CatalogService(),
            cart_service=CartService(),
            confirmation_service=OrderConfirmationService(),
            order_service=OrderService(),
        )
        assert tool_res.get("isError") is True
        err_code = tool_res["structuredContent"]["error"]["code"]
        assert "HIGH_VALUE" in err_code
        assert int(db.scalar(select(func.count(Order.id))) or 0) == 0
