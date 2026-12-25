"""ConversationSession and ConversationMessage ORM models."""

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.db.models.user import User


class ConversationSession(Base):
    """Authenticated server-side session tracking tightening-only restrictions."""

    __tablename__ = "conversation_sessions"
    __table_args__ = (
        CheckConstraint(
            "effective_diet IS NULL OR effective_diet IN ('veg', 'jain', 'eggetarian', 'nonveg')",
            name="ck_conversation_sessions_effective_diet",
        ),
        CheckConstraint(
            "max_budget_paise IS NULL OR max_budget_paise > 0",
            name="ck_conversation_sessions_max_budget_paise",
        ),
        CheckConstraint(
            "jsonb_typeof(extra_allergens) = 'array'",
            name="ck_conversation_sessions_extra_allergens_array",
        ),
        CheckConstraint(
            "jsonb_typeof(unresolved_allergens) = 'array'",
            name="ck_conversation_sessions_unresolved_allergens_array",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    effective_diet: Mapped[str | None] = mapped_column(String(20), nullable=True)
    extra_allergens: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    max_budget_paise: Mapped[int | None] = mapped_column(Integer, nullable=True)
    unresolved_allergens: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    uncertain_allergen_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
        server_default="1",
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    user: Mapped["User"] = relationship(back_populates="conversation_sessions")
    messages: Mapped[list["ConversationMessage"]] = relationship(
        back_populates="session",
        cascade="all, delete-orphan",
        order_by="ConversationMessage.sequence_no",
    )


class ConversationMessage(Base):
    """Persisted turn message belonging strictly to one owned conversation session."""

    __tablename__ = "conversation_messages"
    __table_args__ = (
        CheckConstraint(
            "sequence_no >= 1",
            name="ck_conversation_messages_sequence_no",
        ),
        CheckConstraint(
            "role IN ('user', 'assistant')",
            name="ck_conversation_messages_role",
        ),
        UniqueConstraint(
            "session_id",
            "sequence_no",
            name="uq_conversation_messages_session_sequence",
        ),
        UniqueConstraint(
            "session_id",
            "client_message_id",
            name="uq_conversation_messages_session_client_message_id",
        ),
        Index("ix_conversation_messages_session_seq", "session_id", "sequence_no"),
        Index("ix_conversation_messages_user_session", "user_id", "session_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("conversation_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    sequence_no: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    client_message_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    request_content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    response_payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    session: Mapped["ConversationSession"] = relationship(back_populates="messages")
