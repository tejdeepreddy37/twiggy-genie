"""Pydantic v2 schemas for persistent conversations and the versioned chat API."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, field_validator

from app.db.enums import DietType
from app.schemas.session import ConversationSessionOut


def _validate_non_empty_text(value: str, *, field_name: str) -> str:
    if "\x00" in value:
        raise ValueError(f"{field_name} must not contain null bytes")
    stripped = value.strip()
    if not stripped:
        raise ValueError(f"{field_name} must not be empty or whitespace")
    return stripped


class CreateConversationRequest(BaseModel):
    """Optional restriction initializers when creating a server-managed session."""

    model_config = ConfigDict(extra="forbid")

    effective_diet: DietType | None = None
    extra_allergens: list[StrictStr] = Field(default_factory=list, max_length=20)
    max_budget_paise: StrictInt | None = Field(default=None, gt=0)


class ConversationMessageOut(BaseModel):
    """Serialized conversation turn persisted in PostgreSQL."""

    model_config = ConfigDict(frozen=True, from_attributes=True)

    id: UUID
    session_id: UUID
    sequence_no: StrictInt = Field(ge=1)
    role: Literal["user", "assistant"]
    content: str
    client_message_id: str | None = None
    created_at: datetime


class ConversationSummaryOut(BaseModel):
    """Owned conversation session summary for list endpoints."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    version: StrictInt = Field(ge=1)
    effective_diet: DietType | None
    extra_allergens: list[str]
    max_budget_paise: StrictInt | None
    expires_at: datetime
    updated_at: datetime
    message_count: StrictInt = Field(ge=0)
    last_message_preview: str | None = None


class ConversationListResponse(BaseModel):
    """Paginated list of authenticated user's conversation sessions."""

    model_config = ConfigDict(frozen=True)

    items: list[ConversationSummaryOut]
    total: StrictInt = Field(ge=0)
    limit: StrictInt = Field(ge=1)
    offset: StrictInt = Field(ge=0)
    has_more: bool


class ConversationDetailResponse(BaseModel):
    """Detailed owned conversation session with paginated ordered history."""

    model_config = ConfigDict(frozen=True)

    session: ConversationSessionOut
    effective_restrictions: dict[str, Any]
    messages: list[ConversationMessageOut]
    total_messages: StrictInt = Field(ge=0)
    limit: StrictInt = Field(ge=1)
    offset: StrictInt = Field(ge=0)
    has_more: bool


class ChatRequest(BaseModel):
    """Versioned chat turn input compatible with {'message': '...'} evaluation format."""

    model_config = ConfigDict(extra="forbid")

    session_id: UUID | None = None
    message: StrictStr = Field(..., min_length=1, max_length=4000)
    client_message_id: StrictStr | None = Field(default=None, min_length=1, max_length=64)

    @field_validator("message")
    @classmethod
    def _validate_message(cls, value: str) -> str:
        return _validate_non_empty_text(value, field_name="message")

    @field_validator("client_message_id")
    @classmethod
    def _validate_client_message_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = _validate_non_empty_text(value, field_name="client_message_id")
        if any(ch.isspace() for ch in stripped):
            raise ValueError("client_message_id must not contain whitespace")
        return stripped


class ChatToolActionOut(BaseModel):
    """Safe, non-secret summary of an executed MCP tool action in a chat turn."""

    model_config = ConfigDict(frozen=True)

    tool_name: str = Field(..., min_length=1, max_length=64)
    status: Literal["ok", "error"]
    summary: str | None = Field(default=None, max_length=500)


class ChatUsageOut(BaseModel):
    """Aggregated token/latency accounting for a chat turn."""

    model_config = ConfigDict(frozen=True)

    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)


class ChatResponse(BaseModel):
    """Stable versioned chat response for the frontend and evaluation harness."""

    model_config = ConfigDict(frozen=True)

    api_version: Literal["v1"] = "v1"
    session_id: UUID
    session_version: StrictInt = Field(ge=1)
    user_message_id: UUID
    assistant_message_id: UUID
    sequence_no: StrictInt = Field(ge=2)
    reply: str
    tool_actions: list[ChatToolActionOut] = Field(default_factory=list)
    preview: dict[str, Any] | None = None
    cart: dict[str, Any] | None = None
    usage: ChatUsageOut = Field(default_factory=ChatUsageOut)
    effective_restrictions: dict[str, Any]
    turn_status: Literal["completed", "partial", "timed_out", "failed"] = "completed"
    deduplicated: bool = False
