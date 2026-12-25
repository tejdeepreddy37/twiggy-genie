"""Versioned conversation management and Genie chat REST endpoints."""

from __future__ import annotations

import asyncio
import json
import queue
import threading
from collections.abc import AsyncGenerator, Callable
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.deps import (
    get_chat_user,
    get_conversation_service,
    get_db_session_factory,
    get_db_tx,
)
from app.config import get_settings
from app.rate_limit import PerProcessSlidingWindowLimiter
from app.services.exceptions import DomainError
from app.schemas.auth import AuthenticatedUser
from app.schemas.chat import (
    ChatRequest,
    ChatResponse,
    ConversationDetailResponse,
    ConversationListResponse,
    CreateConversationRequest,
)
from app.schemas.session import ConversationSessionOut
from app.services.conversation_service import (
    ConversationService,
    DEFAULT_CONVERSATION_PAGE_LIMIT,
    DEFAULT_MESSAGE_PAGE_LIMIT,
    MAX_PAGE_LIMIT,
)

router = APIRouter(tags=["chat"])
_chat_rate_limiter = PerProcessSlidingWindowLimiter(window_seconds=60.0)


def _require_chat_rate_limit(
    chat_user: AuthenticatedUser = Depends(get_chat_user),
) -> AuthenticatedUser:
    settings = get_settings()
    if not _chat_rate_limiter.allow(
        str(chat_user.user_id),
        limit=settings.chat_rate_limit_per_minute,
    ):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Chat rate limit exceeded. Please wait a moment before sending another message.",
        )
    return chat_user


@router.post(
    "/conversations",
    response_model=ConversationSessionOut,
    status_code=status.HTTP_201_CREATED,
)
def create_conversation(
    payload: CreateConversationRequest | None = Body(default=None),
    chat_user: AuthenticatedUser = Depends(get_chat_user),
    db: Session = Depends(get_db_tx),
    conversation_service: ConversationService = Depends(get_conversation_service),
) -> ConversationSessionOut:
    """Create a new server-managed conversation session for the authenticated caller."""
    result = conversation_service.create_conversation(db, chat_user.user_id, payload)
    db.commit()
    return result


@router.get(
    "/conversations",
    response_model=ConversationListResponse,
    status_code=status.HTTP_200_OK,
)
def list_conversations(
    limit: int = Query(default=DEFAULT_CONVERSATION_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(default=0, ge=0),
    include_expired: bool = Query(default=False),
    chat_user: AuthenticatedUser = Depends(get_chat_user),
    db: Session = Depends(get_db_tx),
    conversation_service: ConversationService = Depends(get_conversation_service),
) -> ConversationListResponse:
    """List owned conversation sessions with pagination."""
    return conversation_service.list_conversations(
        db,
        chat_user.user_id,
        limit=limit,
        offset=offset,
        include_expired=include_expired,
    )


@router.get(
    "/conversations/{session_id}",
    response_model=ConversationDetailResponse,
    status_code=status.HTTP_200_OK,
)
def get_conversation(
    session_id: UUID,
    limit: int = Query(default=DEFAULT_MESSAGE_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(default=0, ge=0),
    chat_user: AuthenticatedUser = Depends(get_chat_user),
    db: Session = Depends(get_db_tx),
    conversation_service: ConversationService = Depends(get_conversation_service),
) -> ConversationDetailResponse:
    """Return an owned conversation session and paginated chronological history."""
    return conversation_service.get_conversation(
        db,
        chat_user.user_id,
        session_id,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/chat",
    response_model=ChatResponse,
    status_code=status.HTTP_200_OK,
)
def post_chat_turn(
    payload: ChatRequest,
    chat_user: AuthenticatedUser = Depends(_require_chat_rate_limit),
    session_factory: Callable[[], Session] = Depends(get_db_session_factory),
    conversation_service: ConversationService = Depends(get_conversation_service),
) -> ChatResponse:
    """Persist and process a single chat turn with lock-free LLM inference and deduplication."""
    return conversation_service.process_chat_turn(
        None,
        chat_user,
        payload,
        session_factory=session_factory,
    )


def _format_sse(event_type: str, data: dict[str, Any]) -> str:
    return f"event: {event_type}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"


@router.post(
    "/chat/stream",
    status_code=status.HTTP_200_OK,
)
async def stream_chat_turn(
    request: Request,
    payload: ChatRequest,
    chat_user: AuthenticatedUser = Depends(_require_chat_rate_limit),
    session_factory: Callable[[], Session] = Depends(get_db_session_factory),
    conversation_service: ConversationService = Depends(get_conversation_service),
) -> StreamingResponse:
    """Stream tool events, progressive text deltas, and final ChatResponse via SSE."""
    event_queue: queue.Queue[tuple[str, dict[str, Any]] | None] = queue.Queue()
    cancelled = threading.Event()
    emitted_error = threading.Event()

    def _on_event(evt: dict[str, Any]) -> None:
        if cancelled.is_set():
            return
        evt_type = str(evt.get("type", "message"))
        if evt_type == "error":
            emitted_error.set()
        data = {k: v for k, v in evt.items() if k != "type"}
        event_queue.put((evt_type, data))

    def _worker() -> None:
        try:
            res = conversation_service.process_chat_turn(
                None,
                chat_user,
                payload,
                on_event=_on_event,
                session_factory=session_factory,
            )
            if cancelled.is_set():
                return
            if emitted_error.is_set():
                return
            if res.deduplicated and res.reply:
                for idx in range(0, len(res.reply), 24):
                    event_queue.put(("delta", {"text": res.reply[idx : idx + 24]}))
            event_queue.put(("done", res.model_dump(mode="json")))
        except DomainError as exc:
            event_queue.put(("error", {"code": exc.code, "detail": exc.message}))
        except Exception:
            event_queue.put(
                ("error", {"code": "INTERNAL_ERROR", "detail": "Chat stream failed safely."})
            )
        finally:
            event_queue.put(None)

    worker_task = asyncio.create_task(asyncio.to_thread(_worker))

    async def _event_stream() -> AsyncGenerator[str, None]:
        try:
            while True:
                if await request.is_disconnected():
                    cancelled.set()
                    break
                try:
                    item = event_queue.get_nowait()
                except queue.Empty:
                    await asyncio.sleep(0.01)
                    continue
                if item is None:
                    break
                evt_type, data = item
                yield _format_sse(evt_type, data)
        finally:
            cancelled.set()
            try:
                await worker_task
            except Exception:
                pass

    return StreamingResponse(
        _event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
