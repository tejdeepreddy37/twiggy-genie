"""User and UserProfile ORM models."""

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import CheckConstraint, DateTime, Float, ForeignKey, Integer, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.enums import DietType

if TYPE_CHECKING:
    from app.db.models.cart import Cart
    from app.db.models.order import Order, OrderConfirmation
    from app.db.models.session import ConversationSession


class User(Base):
    """Authenticated user account."""

    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    email: Mapped[str] = mapped_column(
        String(320),
        unique=True,
        nullable=False,
        index=True,
    )
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    profile: Mapped["UserProfile | None"] = relationship(
        back_populates="user",
        uselist=False,
        cascade="all, delete-orphan",
    )
    cart: Mapped["Cart | None"] = relationship(
        back_populates="user",
        uselist=False,
        cascade="all, delete-orphan",
    )
    conversation_sessions: Mapped[list["ConversationSession"]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
    )
    order_confirmations: Mapped[list["OrderConfirmation"]] = relationship(
        back_populates="user",
        passive_deletes=True,
    )
    orders: Mapped[list["Order"]] = relationship(
        back_populates="user",
        passive_deletes=True,
    )


class UserProfile(Base):
    """User dietary, allergen, budget, and default delivery profile."""

    __tablename__ = "user_profiles"
    __table_args__ = (
        CheckConstraint(
            "diet IN ('veg', 'jain', 'eggetarian', 'nonveg')",
            name="ck_user_profiles_diet",
        ),
        CheckConstraint(
            "default_budget_paise IS NULL OR default_budget_paise > 0",
            name="ck_user_profiles_default_budget_paise",
        ),
        CheckConstraint(
            "jsonb_typeof(allergens) = 'array'",
            name="ck_user_profiles_allergens_array",
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    diet: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=DietType.VEG.value,
        server_default=DietType.VEG.value,
    )
    allergens: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    default_budget_paise: Mapped[int | None] = mapped_column(Integer, nullable=True)
    default_city: Mapped[str | None] = mapped_column(String(100), nullable=True)
    default_lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    default_lng: Mapped[float | None] = mapped_column(Float, nullable=True)
    default_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
        server_default="1",
    )

    user: Mapped["User"] = relationship(back_populates="profile")
