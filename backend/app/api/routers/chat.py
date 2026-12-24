"""Versioned conversation management and Genie chat REST endpoints."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Body, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_chat_user, get_conversation_service, get_db_tx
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
    chat_user: AuthenticatedUser = Depends(get_chat_user),
    db: Session = Depends(get_db_tx),
    conversation_service: ConversationService = Depends(get_conversation_service),
) -> ChatResponse:
    """Persist and process a single chat turn with optional retry deduplication."""
    result = conversation_service.process_chat_turn(db, chat_user, payload)
    db.commit()
    return result
