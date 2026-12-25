"""Remote Streamable HTTP MCP server exposed at /mcp."""

from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.api.deps import (
    get_cart_service,
    get_catalog_service,
    get_db_session_factory,
    get_mcp_user,
    get_order_confirmation_service,
    get_order_service,
)
from app.db.models import OrderConfirmation
from app.observability import log_transport_event
from app.mcp.schemas import (
    AddToCartInput,
    CancelOrderInput,
    GetMenuInput,
    PlaceOrderInput,
    PreviewOrderInput,
    SearchRestaurantsInput,
    TrackOrderInput,
    ViewCartInput,
)
from app.schemas.auth import AuthenticatedUser
from app.schemas.catalog import RestaurantSearchParams
from app.schemas.guardrail import DishFilterParams
from app.schemas.order import PlaceOrderRequest
from app.schemas.order_confirmation import OrderPreviewRequest
from app.services.cart_service import CartService
from app.services.catalog_service import CatalogService
from app.services.exceptions import DomainError
from app.services.order_confirmation_service import OrderConfirmationService
from app.services.order_service import OrderService

logger = logging.getLogger(__name__)

MCP_PROTOCOL_VERSION = "2025-03-26"
_MCP_SESSION_TTL_SECONDS = 3600.0
_MCP_SESSION_MAX_ENTRIES = 4096

router = APIRouter(tags=["mcp"])


class _McpSessionStore:
    """Bounded, thread-safe in-memory store for Streamable HTTP Mcp-Session-Id lifecycle."""

    def __init__(
        self,
        *,
        ttl_seconds: float = _MCP_SESSION_TTL_SECONDS,
        max_entries: int = _MCP_SESSION_MAX_ENTRIES,
    ) -> None:
        self._ttl_seconds = ttl_seconds
        self._max_entries = max_entries
        self._lock = threading.Lock()
        self._sessions: dict[str, tuple[uuid.UUID, float]] = {}

    def _prune_locked(self, now: float) -> None:
        expired = [sid for sid, (_, exp) in self._sessions.items() if exp <= now]
        for sid in expired:
            del self._sessions[sid]
        while len(self._sessions) >= self._max_entries:
            oldest_sid = next(iter(self._sessions))
            del self._sessions[oldest_sid]

    def create(self, user_id: uuid.UUID) -> str:
        now = time.monotonic()
        with self._lock:
            self._prune_locked(now)
            session_id = uuid.uuid4().hex
            self._sessions[session_id] = (user_id, now + self._ttl_seconds)
            return session_id

    def validate(self, session_id: str, user_id: uuid.UUID) -> bool:
        now = time.monotonic()
        with self._lock:
            entry = self._sessions.get(session_id)
            if entry is None:
                return False
            owner_id, expires_at = entry
            if expires_at <= now:
                del self._sessions[session_id]
                return False
            if owner_id != user_id:
                return False
            self._sessions[session_id] = (owner_id, now + self._ttl_seconds)
            return True

    def terminate(self, session_id: str, user_id: uuid.UUID) -> bool:
        now = time.monotonic()
        with self._lock:
            entry = self._sessions.get(session_id)
            if entry is None:
                return False
            owner_id, expires_at = entry
            if expires_at <= now:
                del self._sessions[session_id]
                return False
            if owner_id != user_id:
                return False
            del self._sessions[session_id]
            return True


_mcp_sessions = _McpSessionStore()


class _ToolSpec:
    def __init__(
        self,
        name: str,
        description: str,
        input_model: type[BaseModel],
    ) -> None:
        self.name = name
        self.description = description
        self.input_model = input_model

    def to_mcp_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": self.input_model.model_json_schema(),
        }


_TOOL_SPECS: dict[str, _ToolSpec] = {
    spec.name: spec
    for spec in (
        _ToolSpec(
            "search_restaurants",
            "Search restaurants with server-side diet, allergen, and ETA guardrails.",
            SearchRestaurantsInput,
        ),
        _ToolSpec(
            "get_menu",
            "Retrieve a restaurant menu filtered by authenticated user restrictions.",
            GetMenuInput,
        ),
        _ToolSpec(
            "add_to_cart",
            "Add a dish to the authenticated user's single-restaurant cart.",
            AddToCartInput,
        ),
        _ToolSpec(
            "view_cart",
            "View the authenticated user's current cart and integer-paise totals.",
            ViewCartInput,
        ),
        _ToolSpec(
            "preview_order",
            "Validate cart and guardrails and generate a time-limited confirmation token.",
            PreviewOrderInput,
        ),
        _ToolSpec(
            "place_order",
            "Place an order from a valid, explicitly confirmed confirmation token.",
            PlaceOrderInput,
        ),
        _ToolSpec(
            "track_order",
            "Track an owned order and return its deterministic simulated status.",
            TrackOrderInput,
        ),
        _ToolSpec(
            "cancel_order",
            "Cancel an owned order in PLACED, ACCEPTED, or PREPARING state.",
            CancelOrderInput,
        ),
    )
}


def _jsonrpc_result(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _jsonrpc_error(req_id: Any, code: int, message: str) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": code, "message": message},
    }


def _tool_success(payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": json.dumps(payload)}],
        "structuredContent": payload,
        "isError": False,
    }


def _tool_error(code: str, message: str) -> dict[str, Any]:
    payload = {"error": {"code": code, "message": message}}
    return {
        "content": [{"type": "text", "text": json.dumps(payload)}],
        "structuredContent": payload,
        "isError": True,
    }


def _dispatch_tool_call(
    tool_name: str,
    raw_args: dict[str, Any],
    *,
    auth_user: AuthenticatedUser,
    db: Session,
    catalog_service: CatalogService,
    cart_service: CartService,
    confirmation_service: OrderConfirmationService,
    order_service: OrderService,
) -> dict[str, Any]:
    spec = _TOOL_SPECS.get(tool_name)
    if spec is None:
        return _tool_error("UNKNOWN_TOOL", f"Unknown tool: {tool_name}")

    try:
        parsed = spec.input_model.model_validate(raw_args)
    except ValidationError as exc:
        return _tool_error("INVALID_ARGUMENTS", f"Invalid tool arguments: {exc.errors()[0]['msg']}")

    allow_fallback = auth_user.scope == "eval"

    try:
        if isinstance(parsed, SearchRestaurantsInput):
            search_params = RestaurantSearchParams(
                city=parsed.city,
                cuisine=parsed.cuisine,
                query=parsed.query,
                is_open=parsed.open_only,
                price_band=parsed.price_band,
                max_eta=parsed.max_eta,
                delivery_lat=parsed.delivery_lat,
                delivery_lng=parsed.delivery_lng,
                limit=parsed.limit,
            )
            res = catalog_service.search_restaurants(
                db,
                search_params,
                user_id=auth_user.user_id,
                session_id=parsed.session_id,
                allow_city_center_fallback=allow_fallback,
            )
            return _tool_success({"restaurants": res.model_dump(mode="json")["items"], "total": res.total})

        if isinstance(parsed, GetMenuInput):
            # M4 safety: agent-facing get_menu always enforces authenticated profile filters
            filters = DishFilterParams(
                apply_profile_filters=True,
                veg_type=parsed.veg_type,
                jain_friendly=parsed.jain_friendly,
                max_spice=parsed.max_spice,
                exclude_allergens=tuple(parsed.exclude_allergens),
            )
            menu = catalog_service.get_menu(
                db,
                parsed.restaurant_id,
                user_id=auth_user.user_id,
                session_id=parsed.session_id,
                filters=filters,
            )
            return _tool_success(menu.model_dump(mode="json"))

        if isinstance(parsed, AddToCartInput):
            if parsed.session_id is not None:
                from app.db.models import ConversationSession

                uncertain = db.scalar(
                    select(ConversationSession.uncertain_allergen_reason).where(
                        ConversationSession.id == parsed.session_id,
                        ConversationSession.user_id == auth_user.user_id,
                    )
                )
                if uncertain:
                    return _tool_error("UNCERTAIN_ALLERGEN_STATE", uncertain)
            cart = cart_service.add_to_cart(
                db,
                auth_user.user_id,
                parsed.dish_id,
                parsed.quantity,
                session_id=parsed.session_id,
            )
            return _tool_success(cart.model_dump(mode="json"))

        if isinstance(parsed, ViewCartInput):
            cart = cart_service.view_cart(db, auth_user.user_id)
            return _tool_success(cart.model_dump(mode="json"))

        if isinstance(parsed, PreviewOrderInput):
            if parsed.session_id is not None:
                from app.db.models import ConversationSession

                uncertain = db.scalar(
                    select(ConversationSession.uncertain_allergen_reason).where(
                        ConversationSession.id == parsed.session_id,
                        ConversationSession.user_id == auth_user.user_id,
                    )
                )
                if uncertain:
                    return _tool_error("UNCERTAIN_ALLERGEN_STATE", uncertain)
            preview = confirmation_service.preview_order(
                db,
                auth_user.user_id,
                OrderPreviewRequest(
                    delivery_address=parsed.delivery_address,
                    delivery_lat=parsed.delivery_lat,
                    delivery_lng=parsed.delivery_lng,
                ),
                session_id=parsed.session_id,
                allow_city_center_fallback=allow_fallback,
            )
            return _tool_success(preview.model_dump(mode="json"))

        if isinstance(parsed, PlaceOrderInput):
            from app.db.models import ConversationSession

            conf_session_id = db.scalar(
                select(OrderConfirmation.session_id).where(
                    OrderConfirmation.confirmation_token == parsed.confirmation_token,
                    OrderConfirmation.user_id == auth_user.user_id,
                )
            )
            if conf_session_id is not None:
                uncertain = db.scalar(
                    select(ConversationSession.uncertain_allergen_reason).where(
                        ConversationSession.id == conf_session_id,
                        ConversationSession.user_id == auth_user.user_id,
                    )
                )
                if uncertain:
                    return _tool_error("UNCERTAIN_ALLERGEN_STATE", uncertain)
            # M-4 parity: never trust client/LLM-supplied high_value_acknowledged boolean.
            # High-value orders (> ₹2,000) require persisted server-side high_value_ack_granted_at.
            order = order_service.place_order(
                db,
                auth_user.user_id,
                PlaceOrderRequest(
                    confirmation_token=parsed.confirmation_token,
                    idempotency_key=parsed.idempotency_key,
                ),
            )
            return _tool_success(order.model_dump(mode="json"))

        if isinstance(parsed, TrackOrderInput):
            tracked = order_service.track_order(db, auth_user.user_id, parsed.order_id)
            return _tool_success(tracked.model_dump(mode="json"))

        if isinstance(parsed, CancelOrderInput):
            cancelled = order_service.cancel_order(db, auth_user.user_id, parsed.order_id)
            return _tool_success(cancelled.model_dump(mode="json"))
    except ValidationError as exc:
        return _tool_error("INVALID_ARGUMENTS", f"Invalid tool arguments: {exc.errors()[0]['msg']}")
    except ValueError as exc:
        return _tool_error("INVALID_ARGUMENTS", str(exc))
    except DomainError as exc:
        return _tool_error(exc.code, exc.message)
    except OperationalError:
        logger.warning("Database operational error/timeout in MCP tool %s", tool_name)
        return _tool_error("DATABASE_TIMEOUT", "Database operation failed or timed out")
    except Exception:
        logger.exception("Unexpected error in MCP tool %s", tool_name)
        return _tool_error("INTERNAL_ERROR", "An internal error occurred while executing the tool")

    return _tool_error("INTERNAL_ERROR", "Unhandled tool dispatch")


def _dispatch_tool_call_with_tx(
    tool_name: str,
    raw_args: dict[str, Any],
    *,
    auth_user: AuthenticatedUser,
    session_factory: Callable[[], Session],
    catalog_service: CatalogService,
    cart_service: CartService,
    confirmation_service: OrderConfirmationService,
    order_service: OrderService,
) -> dict[str, Any]:
    """Own the complete Session lifecycle (create, begin, dispatch, commit/rollback, close) in the worker thread."""
    db = session_factory()
    start = time.perf_counter()
    try:
        db.begin()
        tool_res = _dispatch_tool_call(
            tool_name,
            raw_args,
            auth_user=auth_user,
            db=db,
            catalog_service=catalog_service,
            cart_service=cart_service,
            confirmation_service=confirmation_service,
            order_service=order_service,
        )
        if tool_res.get("isError"):
            if db.in_transaction():
                db.rollback()
            log_transport_event(
                transport="mcp",
                tool_name=tool_name,
                status="error",
                latency_ms=(time.perf_counter() - start) * 1000.0,
            )
            return tool_res
        if db.in_transaction():
            db.commit()
        log_transport_event(
            transport="mcp",
            tool_name=tool_name,
            status="ok",
            latency_ms=(time.perf_counter() - start) * 1000.0,
        )
        return tool_res
    except OperationalError:
        if db.in_transaction():
            db.rollback()
        logger.warning("Database commit timeout/error in MCP tool %s", tool_name)
        log_transport_event(
            transport="mcp",
            tool_name=tool_name,
            status="error",
            latency_ms=(time.perf_counter() - start) * 1000.0,
            error_code="DATABASE_TIMEOUT",
        )
        return _tool_error("DATABASE_TIMEOUT", "Database commit failed or timed out")
    except Exception:
        if db.in_transaction():
            db.rollback()
        logger.exception("Database transaction failed in MCP tool %s", tool_name)
        log_transport_event(
            transport="mcp",
            tool_name=tool_name,
            status="error",
            latency_ms=(time.perf_counter() - start) * 1000.0,
            error_code="INTERNAL_ERROR",
        )
        return _tool_error("INTERNAL_ERROR", "Failed to complete transaction")
    finally:
        db.close()


@router.post("/mcp")
async def mcp_streamable_http_post(
    request: Request,
    auth_user: AuthenticatedUser = Depends(get_mcp_user),
    session_factory: Callable[[], Session] = Depends(get_db_session_factory),
    catalog_service: CatalogService = Depends(get_catalog_service),
    cart_service: CartService = Depends(get_cart_service),
    confirmation_service: OrderConfirmationService = Depends(get_order_confirmation_service),
    order_service: OrderService = Depends(get_order_service),
) -> Response:
    """Handle Streamable HTTP MCP JSON-RPC 2.0 requests (authenticated via Bearer JWT)."""
    try:
        body = await request.json()
    except Exception:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=_jsonrpc_error(None, -32700, "Parse error"),
        )

    if not isinstance(body, dict) or body.get("jsonrpc") != "2.0" or "method" not in body:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=_jsonrpc_error(
                body.get("id") if isinstance(body, dict) else None,
                -32600,
                "Invalid Request",
            ),
        )

    req_id = body.get("id")
    method = body.get("method")
    params = body.get("params") or {}
    if not isinstance(params, dict):
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=_jsonrpc_error(req_id, -32602, "Invalid params"),
        )

    client_session_id = request.headers.get("Mcp-Session-Id")
    response_headers: dict[str, str] = {}

    if method == "initialize":
        new_session_id = _mcp_sessions.create(auth_user.user_id)
        response_headers["Mcp-Session-Id"] = new_session_id
    elif client_session_id is not None:
        if not _mcp_sessions.validate(client_session_id, auth_user.user_id):
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=_jsonrpc_error(req_id, -32001, "Unknown or terminated MCP session"),
            )
        response_headers["Mcp-Session-Id"] = client_session_id

    # JSON-RPC notifications have no "id"
    if req_id is None and method == "notifications/initialized":
        return Response(status_code=status.HTTP_202_ACCEPTED, headers=response_headers)

    if method == "initialize":
        rpc_resp = _jsonrpc_result(
            req_id,
            {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "twiggy-genie-mcp", "version": "0.1.0"},
            },
        )
    elif method == "ping":
        rpc_resp = _jsonrpc_result(req_id, {})
    elif method == "tools/list":
        rpc_resp = _jsonrpc_result(
            req_id,
            {"tools": [spec.to_mcp_dict() for spec in _TOOL_SPECS.values()]},
        )
    elif method == "tools/call":
        tool_name = params.get("name")
        raw_args = params.get("arguments") or {}
        if not isinstance(tool_name, str) or not isinstance(raw_args, dict):
            rpc_resp = _jsonrpc_error(req_id, -32602, "Invalid tools/call params")
        else:
            tool_res = await run_in_threadpool(
                _dispatch_tool_call_with_tx,
                tool_name,
                raw_args,
                auth_user=auth_user,
                session_factory=session_factory,
                catalog_service=catalog_service,
                cart_service=cart_service,
                confirmation_service=confirmation_service,
                order_service=order_service,
            )
            rpc_resp = _jsonrpc_result(req_id, tool_res)
    else:
        rpc_resp = _jsonrpc_error(req_id, -32601, f"Method not found: {method}")

    accept = request.headers.get("accept", "")
    if "text/event-stream" in accept and "application/json" not in accept:
        sse_data = f"event: message\ndata: {json.dumps(rpc_resp)}\n\n"
        return StreamingResponse(
            iter([sse_data]),
            media_type="text/event-stream",
            headers=response_headers,
        )

    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content=rpc_resp,
        headers=response_headers,
    )


@router.delete("/mcp")
def mcp_streamable_http_delete(
    request: Request,
    auth_user: AuthenticatedUser = Depends(get_mcp_user),
) -> Response:
    """Terminate an active MCP Streamable HTTP session (or acknowledge stateless DELETE)."""
    client_session_id = request.headers.get("Mcp-Session-Id")
    if client_session_id is not None:
        if not _mcp_sessions.terminate(client_session_id, auth_user.user_id):
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=_jsonrpc_error(None, -32001, "Unknown or terminated MCP session"),
            )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
