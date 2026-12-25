"""Pydantic v2 schemas for server-side conversation sessions."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from app.db.enums import DietType


class SessionRestrictionUpdate(BaseModel):
    """Tightening-only dietary, allergen, and budget updates for a conversation session."""

    model_config = ConfigDict(frozen=True)

    effective_diet: DietType | None = None
    extra_allergens: list[str] = Field(default_factory=list)
    max_budget_paise: StrictInt | None = Field(default=None, gt=0)
    unresolved_allergens: list[str] = Field(default_factory=list)
    clarified_allergens: list[str] = Field(default_factory=list)
    uncertain_allergen_reason: str | None = None
    clear_uncertain_allergen: bool = False


class ConversationSessionOut(BaseModel):
    """Serialized server-side conversation session."""

    model_config = ConfigDict(frozen=True, from_attributes=True)

    id: UUID
    user_id: UUID
    effective_diet: DietType | None
    extra_allergens: list[str]
    max_budget_paise: StrictInt | None
    unresolved_allergens: list[str] = Field(default_factory=list)
    uncertain_allergen_reason: str | None = None
    version: StrictInt = Field(ge=1)
    expires_at: datetime
    updated_at: datetime
