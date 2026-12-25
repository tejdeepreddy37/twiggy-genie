"""Model-independent agent orchestrator executing bounded MCP tool-calling turns."""

from __future__ import annotations

import asyncio
import concurrent.futures
import json
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.provider import ChatMessage, LLMProvider, LLMResponse
from app.ai.safety_policy import (
    assistant_presents_preview,
    build_system_prompt,
    extract_restriction_updates_from_message,
)
from app.ai.tool_executor import ControlledMCPToolExecutor, get_mcp_tool_definitions
from app.db.models import Cart, OrderConfirmation
from app.observability import log_transport_event
from app.schemas.auth import AuthenticatedUser
from app.schemas.chat import ConversationMessageOut
from app.schemas.guardrail import EffectiveRestrictions
from app.schemas.session import ConversationSessionOut
from app.services.cart_service import CartService
from app.services.catalog_service import CatalogService
from app.services.conversation_service import ChatTurnExecutor, ChatTurnResult
from app.services.exceptions import DomainError
from app.services.order_confirmation_service import OrderConfirmationService
from app.services.order_service import OrderService
from app.services.session_service import ConversationSessionService

DEFAULT_MAX_ITERATIONS = 10
DEFAULT_MAX_TOOL_CALLS = 12
DEFAULT_MAX_INPUT_TOKENS = 8192


def _estimate_text_tokens(text: str) -> int:
    """Conservative ~4 chars/token estimate (works offline without provider RPC)."""
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


def _estimate_message_tokens(msg: ChatMessage) -> int:
    tokens = 8 + _estimate_text_tokens(msg.content)
    if msg.tool_name:
        tokens += _estimate_text_tokens(msg.tool_name)
    for tc in msg.tool_calls:
        tokens += 12 + _estimate_text_tokens(tc.name)
        tokens += _estimate_text_tokens(
            json.dumps(tc.arguments, sort_keys=True, separators=(",", ":"))
        )
    return tokens


def _fit_messages_to_budget(
    *,
    system_prompt: str,
    history_messages: list[ChatMessage],
    current_turn_messages: list[ChatMessage],
    max_input_tokens: int,
) -> tuple[list[ChatMessage], int, int]:
    """Keep system_prompt + current turn + newest history within max_input_tokens."""
    system_tokens = 16 + _estimate_text_tokens(system_prompt)
    current_tokens = sum(_estimate_message_tokens(m) for m in current_turn_messages)
    remaining_for_history = max(0, max_input_tokens - system_tokens - current_tokens)

    kept_reversed: list[ChatMessage] = []
    used_history_tokens = 0
    for msg in reversed(history_messages):
        cost = _estimate_message_tokens(msg)
        if used_history_tokens + cost <= remaining_for_history:
            kept_reversed.append(msg)
            used_history_tokens += cost
        else:
            break

    kept_history = list(reversed(kept_reversed))
    dropped_count = len(history_messages) - len(kept_history)
    total_estimated = system_tokens + used_history_tokens + current_tokens
    return [*kept_history, *current_turn_messages], dropped_count, total_estimated


def _run_coro_sync(coro: Any) -> Any:
    """Run an async coroutine safely from a sync FastAPI thread or an existing event loop."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


class AgentOrchestrator(ChatTurnExecutor):
    """Coordinates LLM turns, safety extraction, bounded MCP tool execution, and state."""

    def __init__(
        self,
        *,
        llm_provider: LLMProvider,
        session_service: ConversationSessionService | None = None,
        catalog_service: CatalogService | None = None,
        cart_service: CartService | None = None,
        confirmation_service: OrderConfirmationService | None = None,
        order_service: OrderService | None = None,
        max_iterations: int = DEFAULT_MAX_ITERATIONS,
        max_tool_calls: int = DEFAULT_MAX_TOOL_CALLS,
        max_input_tokens: int = DEFAULT_MAX_INPUT_TOKENS,
        request_timeout_seconds: float = 30.0,
    ) -> None:
        self._llm = llm_provider
        self._session_service = session_service or ConversationSessionService()
        self._catalog_service = catalog_service or CatalogService()
        self._cart_service = cart_service or CartService()
        self._confirmation_service = confirmation_service or OrderConfirmationService()
        self._order_service = order_service or OrderService()
        self._max_iterations = max(1, max_iterations)
        self._max_tool_calls = max(1, max_tool_calls)
        self._max_input_tokens = max(256, int(max_input_tokens))
        self._timeout = max(0.5, request_timeout_seconds)

    def execute_turn(
        self,
        *,
        db: Session | None,
        auth_user: AuthenticatedUser,
        session: ConversationSessionOut,
        history: list[ConversationMessageOut],
        user_message: str,
        effective_restrictions: EffectiveRestrictions,
        default_city: str,
        on_event: Callable[[dict[str, Any]], None] | None = None,
        session_factory: Callable[[], Session] | None = None,
    ) -> ChatTurnResult:
        """Execute one bounded, guardrail-enforced conversational turn."""
        if db is None and session_factory is None:
            raise ValueError("Either db or session_factory must be provided")

        safety_extract = extract_restriction_updates_from_message(user_message)
        active_restrictions = effective_restrictions
        active_uncertain_reason = session.uncertain_allergen_reason

        if safety_extract.session_update is not None:
            try:
                if session_factory is not None:
                    with session_factory() as setup_db:
                        with setup_db.begin():
                            updated_session = self._session_service.tighten_session(
                                setup_db,
                                auth_user.user_id,
                                session.id,
                                safety_extract.session_update,
                            )
                            active_uncertain_reason = updated_session.uncertain_allergen_reason
                            active_restrictions = self._session_service._guardrail.resolve_effective_restrictions(
                                setup_db,
                                auth_user.user_id,
                                session_id=session.id,
                            )
                else:
                    assert db is not None
                    updated_session = self._session_service.tighten_session(
                        db,
                        auth_user.user_id,
                        session.id,
                        safety_extract.session_update,
                    )
                    active_uncertain_reason = updated_session.uncertain_allergen_reason
                    active_restrictions = self._session_service._guardrail.resolve_effective_restrictions(
                        db,
                        auth_user.user_id,
                        session_id=session.id,
                    )
            except DomainError as exc:
                return ChatTurnResult(
                    reply=f"Unable to apply dietary/allergen preference safely: {exc.message}",
                    tool_actions=[],
                    preview=None,
                    cart=None,
                )

        executor = ControlledMCPToolExecutor(
            db=db,  # type: ignore[arg-type]
            auth_user=auth_user,
            session_id=session.id,
            history=history,
            user_message=user_message,
            uncertain_allergen_reason=active_uncertain_reason,
            catalog_service=self._catalog_service,
            cart_service=self._cart_service,
            confirmation_service=self._confirmation_service,
            order_service=self._order_service,
        )

        system_prompt = build_system_prompt(active_restrictions, city=default_city)
        last_assistant = next(
            (msg for msg in reversed(history) if msg.role == "assistant"),
            None,
        )
        if last_assistant is not None:
            def _load_active_conf(read_db: Session) -> tuple[OrderConfirmation | None, int | None]:
                conf = read_db.scalar(
                    select(OrderConfirmation)
                    .where(
                        OrderConfirmation.user_id == auth_user.user_id,
                        OrderConfirmation.session_id == session.id,
                        OrderConfirmation.used_at.is_(None),
                        OrderConfirmation.expires_at > datetime.now(timezone.utc),
                    )
                    .order_by(OrderConfirmation.created_at.desc(), OrderConfirmation.id.desc())
                    .limit(1)
                )
                if conf is None:
                    return None, None
                c_ver = read_db.scalar(select(Cart.version).where(Cart.id == conf.cart_id))
                return conf, c_ver

            if session_factory is not None:
                with session_factory() as conf_db:
                    active_conf, cart_ver = _load_active_conf(conf_db)
            else:
                assert db is not None
                active_conf, cart_ver = _load_active_conf(db)

            if active_conf is not None:
                if (
                    cart_ver == active_conf.cart_version
                    and last_assistant.created_at + timedelta(seconds=5) >= active_conf.created_at
                    and assistant_presents_preview(
                        last_assistant.content,
                        total_paise=active_conf.total_paise,
                    )
                ):
                    system_prompt += (
                        "\nACTIVE UNUSED ORDER CONFIRMATION FROM PRIOR TURN "
                        "(when the customer confirms, call place_order directly with this "
                        "confirmation_token and a fresh idempotency_key; do NOT re-search or "
                        "re-add items to the cart):\n"
                        f"- confirmation_token: {active_conf.confirmation_token}\n"
                        f"- total_rupees: ₹{active_conf.total_paise / 100:,.2f}\n"
                        f"- requires_high_value_ack: {active_conf.requires_high_value_ack}\n"
                    )
        tools = get_mcp_tool_definitions()
        history_messages: list[ChatMessage] = [
            ChatMessage(role=msg.role, content=msg.content) for msg in history
        ]
        current_turn_messages: list[ChatMessage] = [
            ChatMessage(role="user", content=user_message)
        ]

        total_input_tokens = 0
        total_output_tokens = 0
        tool_call_count = 0
        seen_signatures: set[tuple[str, str]] = set()
        final_reply: str | None = None

        for _ in range(self._max_iterations):
            bounded_messages, dropped_count, est_tokens = _fit_messages_to_budget(
                system_prompt=system_prompt,
                history_messages=history_messages,
                current_turn_messages=current_turn_messages,
                max_input_tokens=self._max_input_tokens,
            )
            if dropped_count > 0:
                log_transport_event(
                    transport="orchestrator",
                    status="ok",
                    latency_ms=0.0,
                    extra={
                        "compacted_messages": dropped_count,
                        "estimated_input_tokens": est_tokens,
                        "max_input_tokens": self._max_input_tokens,
                    },
                )
            try:
                llm_response: LLMResponse = _run_coro_sync(
                    asyncio.wait_for(
                        self._llm.generate(bounded_messages, tools, system_prompt),
                        timeout=self._timeout,
                    )
                )
            except TimeoutError:
                had_write = any(
                    a.tool_name in {"add_to_cart", "place_order", "cancel_order"}
                    and a.status == "ok"
                    for a in executor.state.tool_actions
                )
                if had_write:
                    timeout_msg = (
                        "The AI assistant timed out after completing one or more actions. "
                        "Please review your cart and orders before retrying."
                    )
                    status_out = "partial"
                else:
                    timeout_msg = (
                        "The AI assistant timed out before finishing your request. Please retry safely."
                    )
                    status_out = "timed_out"
                if on_event is not None:
                    on_event(
                        {
                            "type": "error",
                            "code": "AI_TIMEOUT",
                            "detail": timeout_msg,
                            "turn_status": status_out,
                            "tool_actions": [
                                a.model_dump(mode="json") for a in executor.state.tool_actions
                            ],
                        }
                    )
                return ChatTurnResult(
                    reply=timeout_msg,
                    tool_actions=list(executor.state.tool_actions),
                    preview=executor.state.latest_preview,
                    cart=executor.state.latest_cart,
                    input_tokens=total_input_tokens,
                    output_tokens=total_output_tokens,
                    turn_status=status_out,
                )
            except Exception:
                had_write = any(
                    a.tool_name in {"add_to_cart", "place_order", "cancel_order"}
                    and a.status == "ok"
                    for a in executor.state.tool_actions
                )
                err_msg = (
                    "An error occurred after completing one or more actions. Please review your cart and orders before retrying."
                    if had_write
                    else "Unable to complete your request right now. No automatic duplicate orders were placed."
                )
                status_out = "partial" if had_write else "failed"
                if on_event is not None:
                    on_event(
                        {
                            "type": "error",
                            "code": "AI_ORCHESTRATION_ERROR",
                            "detail": err_msg,
                            "turn_status": status_out,
                            "tool_actions": [
                                a.model_dump(mode="json") for a in executor.state.tool_actions
                            ],
                        }
                    )
                return ChatTurnResult(
                    reply=err_msg,
                    tool_actions=list(executor.state.tool_actions),
                    preview=executor.state.latest_preview,
                    cart=executor.state.latest_cart,
                    input_tokens=total_input_tokens,
                    output_tokens=total_output_tokens,
                    turn_status=status_out,
                )

            total_input_tokens += llm_response.usage.input_tokens
            total_output_tokens += llm_response.usage.output_tokens

            if llm_response.finish_reason == "error":
                had_write = any(
                    a.tool_name in {"add_to_cart", "place_order", "cancel_order"}
                    and a.status == "ok"
                    for a in executor.state.tool_actions
                )
                status_out = "partial" if had_write else "failed"
                if had_write:
                    base_err = (llm_response.text or "").strip()
                    suffix = (
                        "Some actions completed before this error — please review your cart and orders."
                    )
                    provider_err = f"{base_err} {suffix}".strip() if base_err else suffix
                else:
                    provider_err = (
                        llm_response.text
                        or "The AI provider returned an error. Your cart and orders were left in a safe state."
                    )
                if on_event is not None:
                    on_event(
                        {
                            "type": "error",
                            "code": "AI_PROVIDER_ERROR",
                            "detail": provider_err,
                            "turn_status": status_out,
                            "tool_actions": [
                                a.model_dump(mode="json") for a in executor.state.tool_actions
                            ],
                        }
                    )
                return ChatTurnResult(
                    reply=provider_err,
                    tool_actions=list(executor.state.tool_actions),
                    preview=executor.state.latest_preview,
                    cart=executor.state.latest_cart,
                    input_tokens=total_input_tokens,
                    output_tokens=total_output_tokens,
                    turn_status=status_out,
                )

            if not llm_response.tool_calls:
                final_reply = (llm_response.text or "").strip()
                break

            current_turn_messages.append(
                ChatMessage(
                    role="assistant",
                    content=llm_response.text or "",
                    tool_calls=list(llm_response.tool_calls),
                )
            )

            loop_halted = False
            for proposal in llm_response.tool_calls:
                if tool_call_count >= self._max_tool_calls:
                    loop_halted = True
                    break

                args_sig = json.dumps(proposal.arguments, sort_keys=True, separators=(",", ":"))
                sig = (proposal.name, args_sig)
                if sig in seen_signatures:
                    loop_halted = True
                    break
                seen_signatures.add(sig)

                tool_call_count += 1
                if on_event is not None:
                    on_event(
                        {
                            "type": "tool_start",
                            "tool_name": proposal.name,
                            "call_id": proposal.id,
                        }
                    )
                if session_factory is not None:
                    with session_factory() as tool_db:
                        with tool_db.begin():
                            executor._db = tool_db
                            outcome = executor.execute_tool(proposal.name, proposal.arguments)
                            executor._db = None  # type: ignore[assignment]
                else:
                    outcome = executor.execute_tool(proposal.name, proposal.arguments)
                if on_event is not None and executor.state.tool_actions:
                    latest_act = executor.state.tool_actions[-1]
                    on_event(
                        {
                            "type": "tool_result",
                            "tool_name": latest_act.tool_name,
                            "status": latest_act.status,
                            "summary": latest_act.summary,
                        }
                    )
                current_turn_messages.append(
                    ChatMessage(
                        role="tool",
                        tool_call_id=proposal.id,
                        tool_name=proposal.name,
                        content=outcome.llm_content,
                    )
                )

            if loop_halted:
                final_reply = (
                    "Stopped automated tool execution after reaching safety/loop limits. "
                    "Please review the current state or clarify your next step."
                )
                break

        if not final_reply:
            if executor.state.latest_preview is not None:
                total_rupees = executor.state.latest_preview.get("total_paise", 0) / 100
                final_reply = (
                    f"Prepared your order preview (total ₹{total_rupees:,.2f}). "
                    "Please review the details and confirm when ready."
                )
            else:
                final_reply = (
                    "Completed your request within safety limits. Please let me know how you would like to proceed."
                )

        if on_event is not None and final_reply:
            chunk_size = 24
            for start_idx in range(0, len(final_reply), chunk_size):
                on_event({"type": "delta", "text": final_reply[start_idx : start_idx + chunk_size]})

        return ChatTurnResult(
            reply=final_reply,
            tool_actions=list(executor.state.tool_actions),
            preview=executor.state.latest_preview,
            cart=executor.state.latest_cart,
            input_tokens=total_input_tokens,
            output_tokens=total_output_tokens,
        )
