"""Server-side diet, allergen, session, budget, and availability guardrails."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.enums import DietType, VegType
from app.db.models import ConversationSession, Dish, Restaurant, UserProfile
from app.schemas.guardrail import DishFilterParams, EffectiveRestrictions
from app.services.exceptions import (
    ConflictError,
    MalformedDishDataError,
    NotFoundError,
    RestrictionViolationError,
    ValidationDomainError,
)

ALLOWED_ALLERGENS: frozenset[str] = frozenset(
    {"dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"}
)

_DIET_STRICTNESS: dict[DietType, int] = {
    DietType.NONVEG: 0,
    DietType.EGGETARIAN: 1,
    DietType.VEG: 2,
    DietType.JAIN: 3,
}


class GuardrailService:
    """Enforces diet, allergen, session, budget, and open-restaurant rules."""

    @staticmethod
    def validate_allergens(allergens: object) -> tuple[str, ...]:
        """Validate and normalize allergen collections; malformed or unknown data fails safely."""
        if not isinstance(allergens, (list, tuple, set, frozenset)):
            raise ValidationDomainError(
                "Allergens must be a list, tuple, or set of strings",
                code="MALFORMED_ALLERGENS",
            )
        normalized: set[str] = set()
        unknown: set[str] = set()
        for raw in allergens:
            if not isinstance(raw, str):
                raise ValidationDomainError(
                    "Allergen entries must be strings",
                    code="MALFORMED_ALLERGENS",
                )
            name = raw.strip().lower()
            if name not in ALLOWED_ALLERGENS:
                unknown.add(raw)
            else:
                normalized.add(name)
        if unknown:
            raise ValidationDomainError(
                f"Unknown allergen(s): {', '.join(sorted(unknown))}",
                code="UNKNOWN_ALLERGEN",
            )
        return tuple(sorted(normalized))

    @staticmethod
    def tighten_diet(base_diet: DietType, candidate_diet: DietType | None) -> DietType:
        """Return the stricter of base_diet and candidate_diet; never loosen."""
        if candidate_diet is None:
            return base_diet
        if _DIET_STRICTNESS[candidate_diet] > _DIET_STRICTNESS[base_diet]:
            return candidate_diet
        return base_diet

    @staticmethod
    def tighten_budget(
        base_budget_paise: int | None,
        candidate_budget_paise: int | None,
    ) -> int | None:
        """Return the stricter (lower) positive integer-paise budget, if any."""
        budgets = [b for b in (base_budget_paise, candidate_budget_paise) if b is not None]
        if not budgets:
            return None
        for b in budgets:
            if b <= 0:
                raise ValidationDomainError(
                    "Budget must be a positive integer in paise",
                    code="INVALID_BUDGET",
                )
        return min(budgets)

    def resolve_effective_restrictions(
        self,
        db: Session,
        user_id: uuid.UUID,
        *,
        session_id: uuid.UUID | None = None,
        now: datetime | None = None,
    ) -> EffectiveRestrictions:
        """Merge UserProfile and optional owned ConversationSession (tightening-only)."""
        profile = db.scalar(
            select(UserProfile).where(UserProfile.user_id == user_id)
        )
        if profile is None:
            raise NotFoundError("User profile not found", code="PROFILE_NOT_FOUND")

        try:
            base_diet = DietType(profile.diet)
        except ValueError as exc:
            raise ValidationDomainError(
                f"Invalid profile diet value: {profile.diet!r}",
                code="INVALID_DIET",
            ) from exc
        base_allergens = self.validate_allergens(profile.allergens)
        base_budget = profile.default_budget_paise

        if session_id is None:
            return EffectiveRestrictions(
                diet=base_diet,
                allergens=base_allergens,
                max_budget_paise=base_budget,
            )

        session = db.scalar(
            select(ConversationSession).where(
                ConversationSession.id == session_id,
                ConversationSession.user_id == user_id,
            )
        )
        if session is None:
            raise NotFoundError(
                "Conversation session not found",
                code="SESSION_NOT_FOUND",
            )

        current_time = now or datetime.now(timezone.utc)
        if session.expires_at <= current_time:
            raise ConflictError(
                "Conversation session has expired",
                code="SESSION_EXPIRED",
            )

        try:
            session_diet = (
                DietType(session.effective_diet)
                if session.effective_diet is not None
                else None
            )
        except ValueError as exc:
            raise ValidationDomainError(
                f"Invalid session diet value: {session.effective_diet!r}",
                code="INVALID_DIET",
            ) from exc
        session_allergens = self.validate_allergens(session.extra_allergens)

        return EffectiveRestrictions(
            diet=self.tighten_diet(base_diet, session_diet),
            allergens=tuple(sorted(set(base_allergens) | set(session_allergens))),
            max_budget_paise=self.tighten_budget(base_budget, session.max_budget_paise),
        )

    @staticmethod
    def validate_dish_allergens(allergens: object) -> tuple[str, ...]:
        """Validate persisted dish allergens strictly; raise MalformedDishDataError on bad data."""
        if not isinstance(allergens, list):
            raise MalformedDishDataError(
                "Dish allergens must be a JSON array",
                code="MALFORMED_DISH_ALLERGENS",
            )
        normalized: set[str] = set()
        for item in allergens:
            if not isinstance(item, str):
                raise MalformedDishDataError(
                    "Dish allergen entries must be strings",
                    code="MALFORMED_DISH_ALLERGENS",
                )
            name = item.strip().lower()
            if name not in ALLOWED_ALLERGENS:
                raise MalformedDishDataError(
                    f"Unknown dish allergen: {item!r}",
                    code="UNKNOWN_DISH_ALLERGEN",
                )
            normalized.add(name)
        return tuple(sorted(normalized))

    @staticmethod
    def _matches_diet(dish: Dish, diet: DietType) -> bool:
        try:
            veg_type = VegType(dish.veg_type)
        except ValueError as exc:
            raise MalformedDishDataError(
                f"Invalid dish veg_type value: {dish.veg_type!r}",
                code="INVALID_VEG_TYPE",
            ) from exc
        if not isinstance(dish.jain_friendly, bool):
            raise MalformedDishDataError(
                f"Invalid dish jain_friendly value: {dish.jain_friendly!r}",
                code="INVALID_JAIN_FLAG",
            )
        if diet == DietType.VEG:
            return veg_type == VegType.VEG
        if diet == DietType.JAIN:
            return veg_type == VegType.VEG and dish.jain_friendly is True
        if diet == DietType.EGGETARIAN:
            return veg_type in (VegType.VEG, VegType.EGG)
        return True

    def is_dish_allowed(
        self,
        dish: Dish,
        restrictions: EffectiveRestrictions,
        filters: DishFilterParams | None = None,
    ) -> bool:
        """Check whether a dish satisfies effective restrictions and tightening filters."""
        if not self._matches_diet(dish, restrictions.diet):
            return False

        dish_allergens = set(self.validate_dish_allergens(dish.allergens))
        if not dish_allergens.isdisjoint(restrictions.allergens):
            return False

        if filters is not None:
            if filters.exclude_allergens:
                extra = self.validate_allergens(filters.exclude_allergens)
                if not dish_allergens.isdisjoint(extra):
                    return False
            if filters.veg_type is not None and dish.veg_type != filters.veg_type.value:
                return False
            if filters.jain_friendly is True and (
                dish.veg_type != VegType.VEG.value or dish.jain_friendly is not True
            ):
                return False
            if filters.jain_friendly is False and dish.jain_friendly is True:
                return False
            if filters.max_spice is not None and dish.spice_level > filters.max_spice:
                return False

        return True

    def assert_dish_allowed(
        self,
        dish: Dish,
        restrictions: EffectiveRestrictions,
    ) -> None:
        """Raise RestrictionViolationError if dish violates diet or allergens."""
        if not self._matches_diet(dish, restrictions.diet):
            raise RestrictionViolationError(
                f"Dish {dish.id} ({dish.veg_type}, jain_friendly={dish.jain_friendly}) "
                f"violates {restrictions.diet.value} diet restriction",
                code="DIET_VIOLATION",
            )
        dish_allergens = set(self.validate_dish_allergens(dish.allergens))
        overlap = sorted(dish_allergens & set(restrictions.allergens))
        if overlap:
            raise RestrictionViolationError(
                f"Dish {dish.id} contains restricted allergen(s): {', '.join(overlap)}",
                code="ALLERGEN_VIOLATION",
            )

    @staticmethod
    def assert_restaurant_open(restaurant: Restaurant) -> None:
        """Raise RestrictionViolationError if restaurant is closed."""
        if not restaurant.is_open:
            raise RestrictionViolationError(
                f"Restaurant {restaurant.id} is currently closed",
                code="RESTAURANT_CLOSED",
            )

    @staticmethod
    def assert_within_budget(
        total_paise: int,
        restrictions: EffectiveRestrictions,
    ) -> None:
        """Raise RestrictionViolationError if integer-paise total exceeds budget."""
        if (
            restrictions.max_budget_paise is not None
            and total_paise > restrictions.max_budget_paise
        ):
            raise RestrictionViolationError(
                f"Total {total_paise} paise exceeds budget {restrictions.max_budget_paise} paise",
                code="BUDGET_EXCEEDED",
            )
