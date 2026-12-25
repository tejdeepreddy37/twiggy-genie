"""Server-side conversation session lifecycle with tightening-only restriction updates."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.enums import DietType
from app.db.models import ConversationSession, User, UserProfile
from app.schemas.session import ConversationSessionOut, SessionRestrictionUpdate
from app.services.exceptions import ConflictError, NotFoundError
from app.services.guardrail_service import GuardrailService

DEFAULT_SESSION_TTL = timedelta(hours=2)


class ConversationSessionService:
    """Manages user-scoped conversation sessions and tightening-only restrictions."""

    def __init__(self, guardrail_service: GuardrailService | None = None) -> None:
        self._guardrail = guardrail_service or GuardrailService()

    @staticmethod
    def _normalize_utc(dt: datetime | None) -> datetime:
        current = dt or datetime.now(timezone.utc)
        if current.tzinfo is None:
            return current.replace(tzinfo=timezone.utc)
        return current

    @staticmethod
    def _to_out(row: ConversationSession) -> ConversationSessionOut:
        return ConversationSessionOut(
            id=row.id,
            user_id=row.user_id,
            effective_diet=DietType(row.effective_diet) if row.effective_diet else None,
            extra_allergens=list(row.extra_allergens),
            max_budget_paise=row.max_budget_paise,
            unresolved_allergens=list(row.unresolved_allergens),
            uncertain_allergen_reason=row.uncertain_allergen_reason,
            version=row.version,
            expires_at=row.expires_at,
            updated_at=row.updated_at,
        )

    def create_session(
        self,
        db: Session,
        user_id: uuid.UUID,
        *,
        initial_restrictions: SessionRestrictionUpdate | None = None,
        ttl: timedelta = DEFAULT_SESSION_TTL,
        now: datetime | None = None,
    ) -> ConversationSessionOut:
        """Create a new user-scoped conversation session."""
        current_time = self._normalize_utc(now)
        user = db.scalar(select(User).where(User.id == user_id))
        if user is None:
            raise NotFoundError("User not found", code="USER_NOT_FOUND")
        profile = db.scalar(select(UserProfile).where(UserProfile.user_id == user_id))
        if profile is None:
            raise NotFoundError("User profile not found", code="PROFILE_NOT_FOUND")

        init = initial_restrictions or SessionRestrictionUpdate()
        extra_allergens = list(self._guardrail.validate_allergens(init.extra_allergens))
        effective_diet = init.effective_diet.value if init.effective_diet is not None else None
        max_budget_paise = (
            self._guardrail.tighten_budget(None, init.max_budget_paise)
            if init.max_budget_paise is not None
            else None
        )

        row = ConversationSession(
            user_id=user_id,
            effective_diet=effective_diet,
            extra_allergens=extra_allergens,
            max_budget_paise=max_budget_paise,
            version=1,
            expires_at=current_time + ttl,
            updated_at=current_time,
        )
        db.add(row)
        db.flush()
        return self._to_out(row)

    def get_session(
        self,
        db: Session,
        user_id: uuid.UUID,
        session_id: uuid.UUID,
        *,
        now: datetime | None = None,
    ) -> ConversationSessionOut:
        """Fetch an active, user-owned conversation session."""
        current_time = self._normalize_utc(now)
        row = db.scalar(
            select(ConversationSession)
            .where(
                ConversationSession.id == session_id,
                ConversationSession.user_id == user_id,
            )
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
        if row is None:
            raise NotFoundError("Conversation session not found", code="SESSION_NOT_FOUND")
        if row.expires_at <= current_time:
            raise ConflictError("Conversation session has expired", code="SESSION_EXPIRED")
        return self._to_out(row)

    def tighten_session(
        self,
        db: Session,
        user_id: uuid.UUID,
        session_id: uuid.UUID,
        update: SessionRestrictionUpdate,
        *,
        now: datetime | None = None,
    ) -> ConversationSessionOut:
        """Tighten (never loosen) session restrictions and bump version on change."""
        current_time = self._normalize_utc(now)
        row = db.scalar(
            select(ConversationSession)
            .where(
                ConversationSession.id == session_id,
                ConversationSession.user_id == user_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if row is None:
            raise NotFoundError("Conversation session not found", code="SESSION_NOT_FOUND")
        if row.expires_at <= current_time:
            raise ConflictError("Conversation session has expired", code="SESSION_EXPIRED")

        changed = False

        if update.effective_diet is not None:
            if row.effective_diet is None:
                row.effective_diet = update.effective_diet.value
                changed = True
            else:
                tighter = self._guardrail.tighten_diet(
                    DietType(row.effective_diet), update.effective_diet
                )
                if tighter.value != row.effective_diet:
                    row.effective_diet = tighter.value
                    changed = True

        if update.extra_allergens:
            validated_new = self._guardrail.validate_allergens(update.extra_allergens)
            merged_allergens = sorted(set(row.extra_allergens) | set(validated_new))
            if merged_allergens != list(row.extra_allergens):
                row.extra_allergens = merged_allergens
                changed = True

        if update.max_budget_paise is not None:
            tighter_budget = self._guardrail.tighten_budget(
                row.max_budget_paise, update.max_budget_paise
            )
            if tighter_budget != row.max_budget_paise:
                row.max_budget_paise = tighter_budget
                changed = True

        if update.unresolved_allergens or update.clarified_allergens or update.clear_uncertain_allergen:
            current_unresolved = set(row.unresolved_allergens or [])
            if update.clear_uncertain_allergen:
                next_unresolved = set(update.unresolved_allergens)
            else:
                next_unresolved = (current_unresolved | set(update.unresolved_allergens)) - set(
                    update.clarified_allergens
                )
            sorted_unresolved = sorted(next_unresolved)
            if sorted_unresolved != list(row.unresolved_allergens or []):
                row.unresolved_allergens = sorted_unresolved
                changed = True

            if sorted_unresolved:
                next_reason = (
                    update.uncertain_allergen_reason
                    if update.uncertain_allergen_reason and len(sorted_unresolved) == 1
                    else (
                        "Unresolved allergen uncertainty for: "
                        f"{', '.join(sorted_unresolved)}. Please clarify these specific allergens safely."
                    )
                )
            else:
                next_reason = None

            if row.uncertain_allergen_reason != next_reason:
                row.uncertain_allergen_reason = next_reason
                changed = True
        elif update.uncertain_allergen_reason is not None:
            if row.uncertain_allergen_reason != update.uncertain_allergen_reason:
                row.uncertain_allergen_reason = update.uncertain_allergen_reason
                changed = True

        if changed:
            row.version += 1
            row.updated_at = current_time
            db.flush()

        return self._to_out(row)
