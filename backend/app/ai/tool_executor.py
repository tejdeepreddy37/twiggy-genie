"""Controlled execution layer over the exact eight /mcp tool contracts."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.provider import ToolDefinition
from app.ai.safety_policy import (
    assistant_presents_preview,
    assistant_prompts_cancel_order,
    has_high_value_prompt_in_history,
    is_cart_edit_intent,
    is_explicit_cancel_confirmation_turn,
    is_explicit_confirmation_turn,
    sanitize_catalog_result_for_llm,
)
from app.db.models import Cart, OrderConfirmation, UserProfile
from app.observability import log_transport_event
from app.schemas.auth import AuthenticatedUser
from app.schemas.chat import ChatToolActionOut, ConversationMessageOut
from app.services.cart_service import CartService
from app.services.catalog_service import CatalogService
from app.services.order_confirmation_service import OrderConfirmationService
from app.services.order_service import OrderService

_SESSION_PINNED_TOOLS = frozenset(
    {"search_restaurants", "get_menu", "add_to_cart", "preview_order"}
)
_WRITE_TOOLS = frozenset({"add_to_cart", "preview_order", "place_order", "cancel_order"})


def get_mcp_tool_definitions() -> list[ToolDefinition]:
    """Expose the exact 8 existing MCP tool contracts without duplicating or altering schemas."""
    from app.mcp.server import _TOOL_SPECS

    return [
        ToolDefinition(
            name=spec.name,
            description=spec.description,
            input_schema=spec.input_model.model_json_schema(),
        )
        for spec in _TOOL_SPECS.values()
    ]


@dataclass
class TurnExecutionState:
    """Mutable turn-level guard state preventing auto-place and blind duplicate writes."""

    preview_generated_this_turn: bool = False
    write_failed_or_uncertain: bool = False
    place_order_attempts: int = 0
    latest_preview: dict[str, Any] | None = None
    latest_cart: dict[str, Any] | None = None
    tool_actions: list[ChatToolActionOut] = field(default_factory=list)


@dataclass(frozen=True)
class ExecutedToolOutcome:
    """Validated tool result returned to the agent orchestrator."""

    is_error: bool
    payload: dict[str, Any]
    llm_content: str


class ControlledMCPToolExecutor:
    """Validates model tool calls, enforces server consent/safety gates, and dispatches via MCP."""

    def __init__(
        self,
        *,
        db: Session,
        auth_user: AuthenticatedUser,
        session_id: UUID,
        history: list[ConversationMessageOut],
        user_message: str,
        uncertain_allergen_reason: str | None = None,
        catalog_service: CatalogService | None = None,
        cart_service: CartService | None = None,
        confirmation_service: OrderConfirmationService | None = None,
        order_service: OrderService | None = None,
    ) -> None:
        self._db = db
        self._auth_user = auth_user
        self._session_id = session_id
        self._history = history
        self._user_message = user_message
        self._uncertain_allergen_reason = uncertain_allergen_reason
        self._catalog_service = catalog_service or CatalogService()
        self._cart_service = cart_service or CartService()
        self._confirmation_service = confirmation_service or OrderConfirmationService()
        self._order_service = order_service or OrderService()
        self.state = TurnExecutionState()

    def _error_outcome(self, tool_name: str, code: str, message: str) -> ExecutedToolOutcome:
        payload = {"error": {"code": code, "message": message}}
        self.state.tool_actions.append(
            ChatToolActionOut(tool_name=tool_name, status="error", summary=f"{code}: {message}"[:200])
        )
        return ExecutedToolOutcome(
            is_error=True,
            payload=payload,
            llm_content=json.dumps(payload, separators=(",", ":"), sort_keys=True),
        )

    def _last_user_message_before_current(self) -> str | None:
        for msg in reversed(self._history):
            if msg.role == "user":
                return msg.content
        return None

    def _last_assistant_message(self) -> ConversationMessageOut | None:
        for msg in reversed(self._history):
            if msg.role == "assistant":
                return msg
        return None

    def _prior_assistant_messages(self, *, since: object | None = None) -> list[str]:
        if since is None:
            return [msg.content for msg in self._history if msg.role == "assistant"]
        return [
            msg.content
            for msg in self._history
            if msg.role == "assistant" and msg.created_at >= since
        ]

    def _is_trusted_delivery_address(self, candidate_address: str) -> bool:
        """Accept preview delivery_address only if it comes from user's profile or user messages."""
        normalized = candidate_address.strip().lower()
        if not normalized:
            return True
        profile_addr = self._db.scalar(
            select(UserProfile.default_address).where(
                UserProfile.user_id == self._auth_user.user_id
            )
        )
        if profile_addr and normalized == profile_addr.strip().lower():
            return True
        user_texts = [self._user_message] + [
            msg.content for msg in self._history if msg.role == "user"
        ]
        return any(normalized in text.lower() for text in user_texts)

    def _check_place_order_consent_and_grant_high_value(
        self,
        confirmation_token: str,
    ) -> tuple[str, str] | None:
        """Enforce explicit user confirmation and distinct second acknowledgement above ₹2,000."""
        if self.state.place_order_attempts >= 1 or self.state.write_failed_or_uncertain:
            return (
                "UNCERTAIN_WRITE_OUTCOME",
                "Refusing duplicate or blind retry of place_order; check order status or preview again.",
            )
        if is_cart_edit_intent(self._user_message):
            return (
                "CART_EDIT_NO_AUTO_PLACE",
                "Customer is requesting a cart edit; update or inspect cart without placing an order.",
            )
        if self.state.preview_generated_this_turn:
            return (
                "CONFIRMATION_REQUIRED",
                "You must present the previewed cart and total rupee price and wait for explicit confirmation.",
            )
        last_assistant = self._last_assistant_message()
        if last_assistant is None:
            return (
                "CONFIRMATION_REQUIRED",
                "Cannot place an order before presenting a preview to the customer.",
            )
        if not is_explicit_confirmation_turn(self._user_message):
            return (
                "CONFIRMATION_REQUIRED",
                "Explicit customer confirmation in the current turn is required before place_order.",
            )

        conf = self._db.scalar(
            select(OrderConfirmation)
            .where(
                OrderConfirmation.confirmation_token == confirmation_token,
                OrderConfirmation.user_id == self._auth_user.user_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if conf is None or conf.used_at is not None:
            return None  # Let OrderService raise canonical invalid/used confirmation error

        if conf.session_id is not None and conf.session_id != self._session_id:
            return (
                "CONFIRMATION_SESSION_MISMATCH",
                "Confirmation token belongs to a different conversation session.",
            )

        latest_conf_id = self._db.scalar(
            select(OrderConfirmation.id)
            .where(
                OrderConfirmation.user_id == self._auth_user.user_id,
                OrderConfirmation.cart_id == conf.cart_id,
                OrderConfirmation.used_at.is_(None),
            )
            .order_by(OrderConfirmation.created_at.desc(), OrderConfirmation.id.desc())
            .limit(1)
        )
        if latest_conf_id is not None and latest_conf_id != conf.id:
            return (
                "CONFIRMATION_SUPERSEDED",
                "A newer order preview exists; please confirm the latest preview.",
            )

        cart_version = self._db.scalar(
            select(Cart.version)
            .where(Cart.id == conf.cart_id)
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
        if cart_version is None or cart_version != conf.cart_version:
            return (
                "CART_MODIFIED",
                "Cart was modified after the preview; please preview your order again.",
            )

        conf_created = conf.created_at
        last_asst_created = last_assistant.created_at
        if conf_created.tzinfo is not None and last_asst_created.tzinfo is None:
            last_asst_created = last_asst_created.replace(tzinfo=conf_created.tzinfo)
        elif conf_created.tzinfo is None and last_asst_created.tzinfo is not None:
            conf_created = conf_created.replace(tzinfo=last_asst_created.tzinfo)

        if last_asst_created + timedelta(seconds=5) < conf_created or not assistant_presents_preview(
            last_assistant.content,
            total_paise=conf.total_paise,
        ):
            return (
                "CONFIRMATION_REQUIRED",
                "The latest assistant response did not present this pending order preview; please preview again before confirming.",
            )

        if conf.requires_high_value_ack and conf.high_value_ack_granted_at is None:
            prompted = has_high_value_prompt_in_history(
                [last_assistant.content],
                total_paise=conf.total_paise,
            )
            if not prompted:
                rupees = f"₹{conf.total_paise / 100:,.2f}"
                return (
                    "HIGH_VALUE_SECOND_ACK_REQUIRED",
                    f"Order total is {rupees} (above ₹2,000). Display {rupees} and require a distinct second customer confirmation turn.",
                )
            # Only after verifying the latest assistant message warned about high value
            # with the exact rupee amount AND this is a separate explicit confirmation turn.
            self._confirmation_service.acknowledge_high_value(
                self._db,
                self._auth_user.user_id,
                confirmation_token,
            )
        return None

    def _check_cancel_order_consent(self, order_id: str) -> tuple[str, str] | None:
        """Require explicit user confirmation bound to the exact order_id before cancelling."""
        last_assistant = self._last_assistant_message()
        if (
            last_assistant is None
            or not assistant_prompts_cancel_order(last_assistant.content, order_id=order_id)
            or not is_explicit_cancel_confirmation_turn(self._user_message)
        ):
            return (
                "CANCEL_CONFIRMATION_REQUIRED",
                f"Ask the customer to explicitly confirm cancelling order {order_id} before calling cancel_order.",
            )
        return None

    def execute_tool(self, tool_name: str, raw_arguments: dict[str, Any]) -> ExecutedToolOutcome:
        """Validate arguments and dispatch through the shared MCP dispatcher inside a savepoint."""
        from app.mcp.server import _TOOL_SPECS, _dispatch_tool_call

        if tool_name not in _TOOL_SPECS:
            return self._error_outcome(tool_name, "UNKNOWN_TOOL", f"Unknown tool: {tool_name}")

        if not isinstance(raw_arguments, dict):
            return self._error_outcome(tool_name, "INVALID_ARGUMENTS", "Tool arguments must be an object")

        if "user_id" in raw_arguments:
            return self._error_outcome(
                tool_name,
                "SECURITY_VIOLATION",
                "Server derives user identity strictly from JWT; user_id argument is forbidden.",
            )

        sanitized_args = dict(raw_arguments)
        if tool_name in _SESSION_PINNED_TOOLS:
            sanitized_args["session_id"] = str(self._session_id)

        spec = _TOOL_SPECS[tool_name]
        try:
            parsed = spec.input_model.model_validate(sanitized_args)
        except ValidationError as exc:
            msg = exc.errors()[0]["msg"] if exc.errors() else "Validation error"
            return self._error_outcome(tool_name, "INVALID_ARGUMENTS", f"Invalid arguments: {msg}")

        if self._uncertain_allergen_reason and tool_name in {
            "add_to_cart",
            "preview_order",
            "place_order",
        }:
            return self._error_outcome(
                tool_name,
                "UNCERTAIN_ALLERGEN_STATE",
                self._uncertain_allergen_reason,
            )

        if tool_name == "preview_order":
            cand_addr = sanitized_args.get("delivery_address")
            if isinstance(cand_addr, str) and not self._is_trusted_delivery_address(cand_addr):
                return self._error_outcome(
                    tool_name,
                    "UNTRUSTED_ADDRESS_OVERRIDE",
                    "Refusing unverified delivery_address that was not supplied by the authenticated user.",
                )

        if tool_name == "cancel_order":
            blocked = self._check_cancel_order_consent(str(sanitized_args["order_id"]))
            if blocked is not None:
                return self._error_outcome(tool_name, blocked[0], blocked[1])

        if tool_name == "place_order":
            blocked = self._check_place_order_consent_and_grant_high_value(
                sanitized_args["confirmation_token"]
            )
            if blocked is not None:
                return self._error_outcome(tool_name, blocked[0], blocked[1])
            # Never trust model-supplied high_value_acknowledged; server checks/grants ack above
            sanitized_args["high_value_acknowledged"] = False
            self.state.place_order_attempts += 1

        del parsed  # Validated via spec.input_model above; _dispatch_tool_call re-validates too
        start = time.perf_counter()
        try:
            with self._db.begin_nested():
                tool_res = _dispatch_tool_call(
                    tool_name,
                    sanitized_args,
                    auth_user=self._auth_user,
                    db=self._db,
                    catalog_service=self._catalog_service,
                    cart_service=self._cart_service,
                    confirmation_service=self._confirmation_service,
                    order_service=self._order_service,
                )
                is_err = bool(tool_res.get("isError"))
                structured = tool_res.get("structuredContent")
                if not isinstance(structured, dict):
                    raise RuntimeError("Malformed MCP structuredContent")
                if is_err:
                    raise _ToolDomainRollback(structured)
        except _ToolDomainRollback as err_wrap:
            latency_ms = (time.perf_counter() - start) * 1000.0
            if tool_name in _WRITE_TOOLS:
                err_code = str(err_wrap.payload.get("error", {}).get("code", "TOOL_ERROR"))
                if err_code in {"DATABASE_TIMEOUT", "INTERNAL_ERROR"}:
                    self.state.write_failed_or_uncertain = True
            err_info = err_wrap.payload.get("error", {})
            err_code = str(err_info.get("code", "TOOL_ERROR"))
            err_msg = str(err_info.get("message", "Tool execution failed"))
            log_transport_event(
                transport="mcp_internal",
                tool_name=tool_name,
                status="error",
                latency_ms=latency_ms,
                error_code=err_code,
            )
            self.state.tool_actions.append(
                ChatToolActionOut(
                    tool_name=tool_name,
                    status="error",
                    summary=f"{err_code}: {err_msg}"[:200],
                )
            )
            return ExecutedToolOutcome(
                is_error=True,
                payload=err_wrap.payload,
                llm_content=json.dumps(err_wrap.payload, separators=(",", ":"), sort_keys=True),
            )
        except Exception:
            latency_ms = (time.perf_counter() - start) * 1000.0
            if tool_name in _WRITE_TOOLS:
                self.state.write_failed_or_uncertain = True
            log_transport_event(
                transport="mcp_internal",
                tool_name=tool_name,
                status="error",
                latency_ms=latency_ms,
                error_code="INTERNAL_ERROR",
            )
            return self._error_outcome(
                tool_name,
                "INTERNAL_ERROR",
                "Unexpected error during tool execution",
            )

        latency_ms = (time.perf_counter() - start) * 1000.0
        log_transport_event(
            transport="mcp_internal",
            tool_name=tool_name,
            status="ok",
            latency_ms=latency_ms,
        )

        if tool_name == "preview_order":
            self.state.preview_generated_this_turn = True
            self.state.latest_preview = structured
        elif tool_name in {"add_to_cart", "view_cart"}:
            self.state.latest_cart = structured

        summary = _summarize_tool_success(tool_name, structured)
        self.state.tool_actions.append(
            ChatToolActionOut(tool_name=tool_name, status="ok", summary=summary)
        )
        return ExecutedToolOutcome(
            is_error=False,
            payload=structured,
            llm_content=sanitize_catalog_result_for_llm(tool_name, structured),
        )


class _ToolDomainRollback(Exception):
    """Internal control-flow exception triggering savepoint rollback on tool isError."""

    def __init__(self, payload: dict[str, Any]) -> None:
        super().__init__("tool domain error")
        self.payload = payload


def _summarize_tool_success(tool_name: str, payload: dict[str, Any]) -> str:
    if tool_name == "search_restaurants":
        return f"Found {payload.get('total', 0)} restaurant(s)"
    if tool_name == "get_menu":
        return f"Loaded menu for {payload.get('restaurant', {}).get('name', 'restaurant')}"
    if tool_name in {"add_to_cart", "view_cart"}:
        return f"Cart total {payload.get('total_paise', 0)} paise (v{payload.get('version', 1)})"
    if tool_name == "preview_order":
        return f"Preview total {payload.get('total_paise', 0)} paise"
    if tool_name == "place_order":
        return f"Order {payload.get('id', '')} {payload.get('status', 'PLACED')}"
    if tool_name == "track_order":
        return f"Order {payload.get('id', '')} status {payload.get('status', '')}"
    if tool_name == "cancel_order":
        return f"Order {payload.get('id', '')} cancelled"
    return "ok"
