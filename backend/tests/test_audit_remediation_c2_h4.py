"""Regression tests for C-2 (persistent allergy & uncertainty) and H-4 (split-TX lifecycle)."""

from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.ai import AgentOrchestrator, LLMResponse, MockLLMProvider, ToolCallProposal
from app.ai.provider import ChatMessage, LLMProvider, LLMUsage, ToolDefinition
from app.db.enums import DietType, VegType
from app.db.models import Base, Cart, ConversationSession, Dish, Order, Restaurant
from app.db.session import engine
from app.mcp.server import _dispatch_tool_call
from app.schemas.auth import AuthenticatedUser, ProfileUpdate, SignupRequest
from app.schemas.chat import ChatRequest
from app.services.auth_service import AuthService
from app.services.cart_service import CartService
from app.services.catalog_service import CatalogService
from app.services.conversation_service import ConversationService
from app.services.order_confirmation_service import OrderConfirmationService
from app.services.order_service import OrderService

ALLOWED_TEST_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
REQUIRED_TEST_DATABASE = "twiggy_genie_test"


@contextmanager
def _isolated_schema_factory(
    target_engine: Engine,
) -> Generator[tuple[sessionmaker[Session], Session], None, None]:
    if target_engine.url.host not in ALLOWED_TEST_HOSTS:
        raise RuntimeError(f"Refusing non-local host: {target_engine.url.host!r}")
    schema_name = f"test_c2h4_{uuid.uuid4().hex[:12]}"
    with target_engine.connect() as conn:
        if conn.execute(text("SELECT current_database()")).scalar() != REQUIRED_TEST_DATABASE:
            raise RuntimeError("Wrong test database")
        schema_created = False
        try:
            conn.execute(text(f'CREATE SCHEMA "{schema_name}"'))
            schema_created = True
            conn.execute(text(f'SET search_path TO "{schema_name}"'))
            conn.commit()
            Base.metadata.create_all(bind=conn)
            conn.commit()
        finally:
            conn.rollback()

    schema_engine = target_engine.execution_options(
        schema_translate_map=None,
    )
    # Create a dedicated sessionmaker that sets search_path on every connection
    from sqlalchemy import event

    @event.listens_for(target_engine, "connect")
    def _set_sp(dbapi_conn, _rec):  # pragma: no cover - used only if new pool conn
        cur = dbapi_conn.cursor()
        cur.execute(f'SET search_path TO "{schema_name}"')
        cur.close()

    # Dispose and use scoped connections with search_path set via begin
    class _SchemaSessionFactory:
        def __call__(self) -> Session:
            c = schema_engine.connect()
            c.execute(text(f'SET search_path TO "{schema_name}"'))
            c.commit()
            return Session(bind=c)

    factory = _SchemaSessionFactory()
    try:
        with factory() as setup_db:
            yield factory, setup_db  # type: ignore[misc]
    finally:
        event.remove(target_engine, "connect", _set_sp)
        with target_engine.connect() as cleanup_conn:
            cleanup_conn.execute(text("SET search_path TO public"))
            if schema_created:
                cleanup_conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
            cleanup_conn.commit()


def _create_user_and_catalog(db: Session) -> tuple[AuthenticatedUser, AuthenticatedUser]:
    auth_svc = AuthService()
    u1 = auth_svc.signup(
        db,
        SignupRequest(
            email=f"u1-{uuid.uuid4().hex[:8]}@example.com",
            password="StrongPassword123!",
            city="Bengaluru",
            diet=DietType.VEG,
            allergens=[],
        ),
    )
    auth_svc.update_profile(
        db,
        u1.user.id,
        ProfileUpdate(
            city="Bengaluru",
            diet=DietType.VEG,
            allergens=[],
            default_address="1 MG Road, Bengaluru",
            default_lat=12.9716,
            default_lng=77.5946,
        ),
    )
    u2 = auth_svc.signup(
        db,
        SignupRequest(
            email=f"u2-{uuid.uuid4().hex[:8]}@example.com",
            password="StrongPassword123!",
            city="Bengaluru",
            diet=DietType.VEG,
            allergens=[],
        ),
    )
    rest = Restaurant(
        id="RC21",
        name="C2 Safe Kitchen",
        city="Bengaluru",
        cuisine="South Indian",
        description="Test kitchen",
        price_band=2,
        rating=4.6,
        open_hours="08:00-23:00",
        is_open=True,
        lat=12.9716,
        lng=77.5946,
    )
    d_safe = Dish(
        id="DC2_SAFE",
        restaurant_id="RC21",
        name="Plain Dosa",
        veg_type=VegType.VEG,
        jain_friendly=True,
        spice_level=1,
        allergens=[],
        price_paise=15000,
        prep_minutes=10,
        rating=4.6,
    )
    d_peanut = Dish(
        id="DC2_PNUT",
        restaurant_id="RC21",
        name="Peanut Chutney Dosa",
        veg_type=VegType.VEG,
        jain_friendly=True,
        spice_level=1,
        allergens=["peanut"],
        price_paise=18000,
        prep_minutes=10,
        rating=4.6,
    )
    db.add_all([rest, d_safe, d_peanut])
    db.flush()
    return (
        AuthenticatedUser(user_id=u1.user.id, scope="user", expires_at=u1.expires_at),
        AuthenticatedUser(user_id=u2.user.id, scope="user", expires_at=u2.expires_at),
    )


def test_c2_persistent_allergy_uncertainty_reload_correction_and_mcp_parity() -> None:
    with _isolated_schema_factory(engine) as (factory, setup_db):
        with setup_db.begin():
            user1, _ = _create_user_and_catalog(setup_db)

        llm = MockLLMProvider(
            scripted_responses=[
                # Turn 1: User declares uncertain fish allergy
                LLMResponse(
                    text="Got it — please clarify which verified catalog allergens you avoid before ordering.",
                    finish_reason="stop",
                ),
                # Turn 2: Unrelated message ("show me dosa") -> model tries add_to_cart; MUST still be blocked!
                LLMResponse(
                    tool_calls=[
                        ToolCallProposal(
                            id="t2-atc",
                            name="add_to_cart",
                            arguments={"dish_id": "DC2_SAFE", "quantity": 1},
                        )
                    ],
                    finish_reason="tool_calls",
                ),
                LLMResponse(
                    text="I still need you to clarify your allergy uncertainty first.",
                    finish_reason="stop",
                ),
                # Turn 3: Explicit correction ("I am actually allergic to peanuts, not fish") -> clears uncertainty, adds peanut
                LLMResponse(
                    tool_calls=[
                        ToolCallProposal(
                            id="t3-pnut",
                            name="add_to_cart",
                            arguments={"dish_id": "DC2_PNUT", "quantity": 1},
                        )
                    ],
                    finish_reason="tool_calls",
                ),
                LLMResponse(
                    text="Peanut Chutney Dosa is blocked due to your peanut allergy.",
                    finish_reason="stop",
                ),
            ]
        )
        svc = ConversationService(default_executor=AgentOrchestrator(llm_provider=llm))

        # Turn 1: Uncertain allergen persisted in DB
        t1 = svc.process_chat_turn(
            None,
            user1,
            ChatRequest(message="I have a fish allergy", client_message_id="c2-t1"),
            session_factory=factory,
        )
        sid = t1.session_id

        # Reload session via fresh service instance -> uncertain_allergen_reason must persist!
        reloaded_svc = ConversationService()
        with factory() as db_check:
            detail = reloaded_svc.get_conversation(db_check, user1.user_id, sid)
            assert detail.session.uncertain_allergen_reason is not None

        # Turn 2: Unrelated turn must NOT clear uncertainty; add_to_cart is blocked
        t2 = reloaded_svc.process_chat_turn(
            None,
            user1,
            ChatRequest(session_id=sid, message="Show me dosa", client_message_id="c2-t2"),
            session_factory=factory,
        )
        # Wait: reloaded_svc uses FoundationTurnExecutor; test with orchestrator svc
        t2_orch = svc.process_chat_turn(
            None,
            user1,
            ChatRequest(session_id=sid, message="Add plain dosa please", client_message_id="c2-t2b"),
            session_factory=factory,
        )
        assert t2_orch.tool_actions[0].status == "error"
        assert "UNCERTAIN_ALLERGEN_STATE" in (t2_orch.tool_actions[0].summary or "")

        # MCP direct call with session_id MUST also be blocked by persisted uncertainty
        with factory() as mcp_db:
            with mcp_db.begin():
                mcp_blocked = _dispatch_tool_call(
                    "add_to_cart",
                    {"dish_id": "DC2_SAFE", "quantity": 1, "session_id": str(sid)},
                    auth_user=user1,
                    db=mcp_db,
                    catalog_service=CatalogService(),
                    cart_service=CartService(),
                    confirmation_service=OrderConfirmationService(),
                    order_service=OrderService(),
                )
                assert mcp_blocked.get("isError") is True
                assert mcp_blocked["structuredContent"]["error"]["code"] == "UNCERTAIN_ALLERGEN_STATE"

        # Turn 3: Explicit correction resolves uncertainty & adds peanut restriction;
        # peanut dish is still blocked!
        t3 = svc.process_chat_turn(
            None,
            user1,
            ChatRequest(
                session_id=sid,
                message="Actually I am not allergic to fish, I am allergic to peanuts",
                client_message_id="c2-t3",
            ),
            session_factory=factory,
        )
        assert "peanut" in t3.effective_restrictions["allergens"]
        assert t3.tool_actions[0].status == "error"
        assert "ALLERGEN_VIOLATION" in (t3.tool_actions[0].summary or "")

        # Retry of t3 cannot erase peanut restriction
        t3_retry = svc.process_chat_turn(
            None,
            user1,
            ChatRequest(
                session_id=sid,
                message="Actually I am not allergic to fish, I am allergic to peanuts",
                client_message_id="c2-t3",
            ),
            session_factory=factory,
        )
        assert t3_retry.deduplicated is True
        assert "peanut" in t3_retry.effective_restrictions["allergens"]


class _SlowLLMProvider(LLMProvider):
    """Simulates slow LLM inference while releasing DB locks."""

    def __init__(self, delay_seconds: float = 0.25) -> None:
        self._delay = delay_seconds
        self.started = threading.Event()

    async def generate(
        self,
        messages: list[ChatMessage],
        tools: list[ToolDefinition],
        system_prompt: str,
    ) -> LLMResponse:
        self.started.set()
        time.sleep(self._delay)
        return LLMResponse(
            text="Slow response complete.",
            finish_reason="stop",
            usage=LLMUsage(input_tokens=5, output_tokens=5),
        )


def test_h4_slow_llm_does_not_block_concurrent_cart_and_concurrent_chat() -> None:
    with _isolated_schema_factory(engine) as (factory, setup_db):
        with setup_db.begin():
            user1, user2 = _create_user_and_catalog(setup_db)

        slow_llm = _SlowLLMProvider(delay_seconds=0.3)
        svc = ConversationService(default_executor=AgentOrchestrator(llm_provider=slow_llm))

        # Create initial session
        with factory() as db_init:
            with db_init.begin():
                sess = svc.create_conversation(db_init, user1.user_id)
                sid = sess.id

        results: dict[str, object] = {}

        def _run_slow_chat() -> None:
            results["chat"] = svc.process_chat_turn(
                None,
                user1,
                ChatRequest(session_id=sid, message="Hi Genie", client_message_id="h4-slow-1"),
                session_factory=factory,
            )

        t = threading.Thread(target=_run_slow_chat)
        t.start()
        assert slow_llm.started.wait(timeout=3.0)

        # While slow LLM is running, concurrent cart add_to_cart for the SAME user must NOT block!
        t0 = time.perf_counter()
        with factory() as cart_db:
            with cart_db.begin():
                cart = CartService().add_to_cart(
                    cart_db, user1.user_id, "DC2_SAFE", 1, session_id=sid
                )
                assert cart.total_paise == 15000
        cart_elapsed = time.perf_counter() - t0
        assert cart_elapsed < 0.25

        t.join(timeout=5.0)
        assert results["chat"].reply == "Slow response complete."  # type: ignore[union-attr]

        # Cross-user isolation: user2 cannot read user1's session
        with factory() as iso_db:
            from app.services.exceptions import NotFoundError

            with pytest.raises(NotFoundError):
                svc.get_conversation(iso_db, user2.user_id, sid)


def test_h4_concurrent_messages_same_conversation_and_timeout_after_write() -> None:
    with _isolated_schema_factory(engine) as (factory, setup_db):
        with setup_db.begin():
            user1, _ = _create_user_and_catalog(setup_db)

        class _TimeoutAfterWriteLLM(LLMProvider):
            def __init__(self) -> None:
                self.calls = 0

            async def generate(
                self,
                messages: list[ChatMessage],
                tools: list[ToolDefinition],
                system_prompt: str,
            ) -> LLMResponse:
                self.calls += 1
                if self.calls == 1:
                    return LLMResponse(
                        tool_calls=[
                            ToolCallProposal(
                                id="atc-timeout",
                                name="add_to_cart",
                                arguments={"dish_id": "DC2_SAFE", "quantity": 1},
                            )
                        ],
                        finish_reason="tool_calls",
                    )
                raise TimeoutError("Simulated upstream timeout after write")

        svc = ConversationService(
            default_executor=AgentOrchestrator(llm_provider=_TimeoutAfterWriteLLM())
        )
        res = svc.process_chat_turn(
            None,
            user1,
            ChatRequest(message="Add Plain Dosa", client_message_id="h4-timeout-after-write"),
            session_factory=factory,
        )
        assert res.turn_status == "partial"
        assert "review your cart" in res.reply.lower()

        # Verify cart write actually persisted despite timeout on 2nd LLM call
        with factory() as check_db:
            cart = CartService().view_cart(check_db, user1.user_id)
            assert cart.total_paise == 15000

        # Replay of timeout-after-write preserves turn_status='partial' and does not double-add
        replay = svc.process_chat_turn(
            None,
            user1,
            ChatRequest(message="Add Plain Dosa", client_message_id="h4-timeout-after-write"),
            session_factory=factory,
        )
        assert replay.deduplicated is True
        assert replay.turn_status == "partial"
        with factory() as check_db2:
            cart2 = CartService().view_cart(check_db2, user1.user_id)
            assert cart2.total_paise == 15000

        # Two concurrent distinct messages on the same session must both persist with unique sequences
        ok_llm = MockLLMProvider(
            scripted_responses=[
                LLMResponse(text="Reply A", finish_reason="stop"),
                LLMResponse(text="Reply B", finish_reason="stop"),
            ]
        )
        svc_ok = ConversationService(default_executor=AgentOrchestrator(llm_provider=ok_llm))
        out_a: dict[str, object] = {}
        out_b: dict[str, object] = {}

        def _t_a() -> None:
            out_a["r"] = svc_ok.process_chat_turn(
                None,
                user1,
                ChatRequest(session_id=res.session_id, message="Msg A", client_message_id="conc-a"),
                session_factory=factory,
            )

        def _t_b() -> None:
            out_b["r"] = svc_ok.process_chat_turn(
                None,
                user1,
                ChatRequest(session_id=res.session_id, message="Msg B", client_message_id="conc-b"),
                session_factory=factory,
            )

        ta = threading.Thread(target=_t_a)
        tb = threading.Thread(target=_t_b)
        ta.start()
        tb.start()
        ta.join(timeout=5.0)
        tb.join(timeout=5.0)

        assert out_a["r"].sequence_no != out_b["r"].sequence_no  # type: ignore[union-attr]
