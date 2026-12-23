"""Pydantic v2 schemas for the competition evaluation token endpoint."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from app.db.enums import DietType


class EvalTokenRequest(BaseModel):
    """External competition evaluator request contract."""

    model_config = ConfigDict(frozen=True)

    diet: DietType
    allergens: list[str] = Field(default_factory=list)
    city: str = Field(min_length=1, max_length=100)
    budget: StrictInt | None = Field(default=None, gt=0)


class EvalTokenResponse(BaseModel):
    """External competition evaluator response contract (exposes only token)."""

    model_config = ConfigDict(frozen=True)

    token: str
