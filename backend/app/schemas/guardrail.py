"""Pydantic v2 schemas for diet, allergen, session, and budget guardrails."""

from pydantic import BaseModel, ConfigDict, Field

from app.db.enums import DietType, VegType


class EffectiveRestrictions(BaseModel):
    """Immutable merged restrictions resolved from profile and active session."""

    model_config = ConfigDict(frozen=True)

    diet: DietType
    allergens: tuple[str, ...] = ()
    max_budget_paise: int | None = Field(default=None, gt=0)


class DishFilterParams(BaseModel):
    """Optional request-level menu filters (can only tighten effective restrictions)."""

    model_config = ConfigDict(frozen=True)

    apply_profile_filters: bool = True
    veg_type: VegType | None = None
    jain_friendly: bool | None = None
    max_spice: int | None = Field(default=None, ge=0, le=5)
    exclude_allergens: tuple[str, ...] = ()
