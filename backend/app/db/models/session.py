"""ConversationSession ORM model for server-side session restrictions."""

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, String, func, text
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
