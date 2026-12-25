"""Transactional conversation persistence, sequencing, and chat foundation service."""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass, field
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol

from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from app.db.enums import DietType
from app.db.models import (
    ConversationMessage,
    ConversationSession,
    OrderConfirmation,
    User,
    UserProfile,
)
from app.schemas.auth import AuthenticatedUser
from app.schemas.chat import (
    ChatRequest,
    ChatResponse,
    ChatToolActionOut,
    ChatUsageOut,
    ConversationDetailResponse,
    ConversationListResponse,
    ConversationMessageOut,
    ConversationSummaryOut,
    CreateConversationRequest,
)
from app.schemas.session import ConversationSessionOut, SessionRestrictionUpdate
from app.services.exceptions import ConflictError, NotFoundError, ValidationDomainError
from app.services.guardrail_service import EffectiveRestrictions, GuardrailService
from app.services.session_service import ConversationSessionService, DEFAULT_SESSION_TTL

MAX_CONTEXT_HISTORY_MESSAGES = 40
DEFAULT_CONVERSATION_PAGE_LIMIT = 20
DEFAULT_MESSAGE_PAGE_LIMIT = 50
MAX_PAGE_LIMIT = 100


@dataclass(frozen=True)
class ChatTurnResult:
    """Result returned by the pluggable turn executor (M4.1 stub or M4.2+ orchestrator)."""

    reply: str
    tool_actions: list[ChatToolActionOut] = field(default_factory=list)
    preview: dict[str, Any] | None = None
    cart: dict[str, Any] | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    turn_status: str = "completed"


class ChatTurnExecutor(Protocol):
    """Contract connecting M4.1 persistence with M4.2+ agent orchestration."""

    def execute_turn(
        self,
        *,
        db: Session,
        auth_user: AuthenticatedUser,
        session: ConversationSessionOut,
        history: list[ConversationMessageOut],
        user_message: str,
        effective_restrictions: EffectiveRestrictions,
        default_city: str,
    ) -> ChatTurnResult:
        """Produce a single assistant turn without modifying persistence sequencing."""
        ...


class FoundationTurnExecutor:
    """Deterministic pre-orchestrator turn executor used for M4.1 foundations."""

    def execute_turn(
        self,
        *,
        db: Session,
        auth_user: AuthenticatedUser,
        session: ConversationSessionOut,
        history: list[ConversationMessageOut],
        user_message: str,
        effective_restrictions: EffectiveRestrictions,
        default_city: str,
    ) -> ChatTurnResult:
        """Return a safe bounded acknowledgement without calling Gemini or tools."""
        del db, auth_user, session, history
        budget_part = (
            f"₹{effective_restrictions.max_budget_paise / 100:.2f}"
            if effective_restrictions.max_budget_paise is not None
            else "no fixed cap"
        )
        reply = (
            f"Recorded message for {default_city} "
            f"({effective_restrictions.diet.value}, budget: {budget_part}): "
            f"{user_message[:120]}"
        )
        return ChatTurnResult(
            reply=reply,
            tool_actions=[],
            preview=None,
            cart=None,
            input_tokens=max(1, len(user_message) // 4),
            output_tokens=max(1, len(reply) // 4),
        )


def _restrictions_to_dict(
    effective: EffectiveRestrictions,
    *,
    city: str,
) -> dict[str, Any]:
    return {
        "diet": effective.diet.value,
        "allergens": list(effective.allergens),
        "city": city,
        "max_budget_paise": effective.max_budget_paise,
    }


def _session_row_to_out(row: ConversationSession) -> ConversationSessionOut:
    return ConversationSessionOut(
        id=row.id,
        user_id=row.user_id,
        effective_diet=DietType(row.effective_diet) if row.effective_diet else None,
        extra_allergens=list(row.extra_allergens),
        max_budget_paise=row.max_budget_paise,
        unresolved_allergens=list(row.unresolved_allergens or []),
        uncertain_allergen_reason=row.uncertain_allergen_reason,
        version=row.version,
        expires_at=row.expires_at,
        updated_at=row.updated_at,
    )


class ConversationService:
    """Server-owned conversation lifecycle, history persistence, and retry deduplication."""

    def __init__(
        self,
        *,
        session_service: ConversationSessionService | None = None,
        guardrail_service: GuardrailService | None = None,
        default_executor: ChatTurnExecutor | None = None,
    ) -> None:
        self._guardrail = guardrail_service or GuardrailService()
        self._session_service = session_service or ConversationSessionService(self._guardrail)
        self._default_executor = default_executor or FoundationTurnExecutor()

    @staticmethod
    def _normalize_utc(dt: datetime | None) -> datetime:
        current = dt or datetime.now(timezone.utc)
        if current.tzinfo is None:
            return current.replace(tzinfo=timezone.utc)
        return current

    @staticmethod
    def _hash_message(message: str) -> str:
        return hashlib.sha256(message.encode("utf-8")).hexdigest()

    def create_conversation(
        self,
        db: Session,
        user_id: uuid.UUID,
        payload: CreateConversationRequest | None = None,
        *,
        ttl: timedelta = DEFAULT_SESSION_TTL,
        now: datetime | None = None,
    ) -> ConversationSessionOut:
        """Create a new conversation session owned strictly by the authenticated user."""
        req = payload or CreateConversationRequest()
        init = SessionRestrictionUpdate(
            effective_diet=req.effective_diet,
            extra_allergens=list(req.extra_allergens),
            max_budget_paise=req.max_budget_paise,
        )
        return self._session_service.create_session(
            db,
            user_id,
            initial_restrictions=init,
            ttl=ttl,
            now=now,
        )

    def list_conversations(
        self,
        db: Session,
        user_id: uuid.UUID,
        *,
        limit: int = DEFAULT_CONVERSATION_PAGE_LIMIT,
        offset: int = 0,
        include_expired: bool = False,
        now: datetime | None = None,
    ) -> ConversationListResponse:
        """List conversation sessions belonging strictly to the authenticated user."""
        if limit < 1 or limit > MAX_PAGE_LIMIT or offset < 0:
            raise ValidationDomainError("Invalid pagination bounds", code="INVALID_PAGINATION")
        current_time = self._normalize_utc(now)

        filters = [ConversationSession.user_id == user_id]
        if not include_expired:
            filters.append(ConversationSession.expires_at > current_time)

        total = int(
            db.scalar(select(func.count(ConversationSession.id)).where(*filters)) or 0
        )
        rows = db.scalars(
            select(ConversationSession)
            .where(*filters)
            .order_by(ConversationSession.updated_at.desc(), ConversationSession.id.desc())
            .limit(limit)
            .offset(offset)
        ).all()

        items: list[ConversationSummaryOut] = []
        if rows:
            session_ids = [row.id for row in rows]
            counts = dict(
                db.execute(
                    select(
                        ConversationMessage.session_id,
                        func.count(ConversationMessage.id),
                    )
                    .where(
                        ConversationMessage.user_id == user_id,
                        ConversationMessage.session_id.in_(session_ids),
                    )
                    .group_by(ConversationMessage.session_id)
                ).all()
            )
            latest_messages = db.scalars(
                select(ConversationMessage)
                .where(
                    ConversationMessage.user_id == user_id,
                    ConversationMessage.session_id.in_(session_ids),
                )
                .order_by(
                    ConversationMessage.session_id,
                    ConversationMessage.sequence_no.desc(),
                )
            ).all()
            latest_by_session: dict[uuid.UUID, str] = {}
            for msg in latest_messages:
                if msg.session_id not in latest_by_session:
                    latest_by_session[msg.session_id] = msg.content[:120]

            for row in rows:
                items.append(
                    ConversationSummaryOut(
                        id=row.id,
                        version=row.version,
                        effective_diet=DietType(row.effective_diet) if row.effective_diet else None,
                        extra_allergens=list(row.extra_allergens),
                        max_budget_paise=row.max_budget_paise,
                        expires_at=row.expires_at,
                        updated_at=row.updated_at,
                        message_count=int(counts.get(row.id, 0)),
                        last_message_preview=latest_by_session.get(row.id),
                    )
                )

        return ConversationListResponse(
            items=items,
            total=total,
            limit=limit,
            offset=offset,
            has_more=(offset + len(items)) < total,
        )

    def get_conversation(
        self,
        db: Session,
        user_id: uuid.UUID,
        session_id: uuid.UUID,
        *,
        limit: int = DEFAULT_MESSAGE_PAGE_LIMIT,
        offset: int = 0,
        now: datetime | None = None,
    ) -> ConversationDetailResponse:
        """Fetch an owned session and paginated chronological messages."""
        if limit < 1 or limit > MAX_PAGE_LIMIT or offset < 0:
            raise ValidationDomainError("Invalid pagination bounds", code="INVALID_PAGINATION")
        current_time = self._normalize_utc(now)

        profile_row = db.scalar(
            select(UserProfile)
            .where(UserProfile.user_id == user_id)
            .with_for_update(read=True)
        )
        if profile_row is None:
            raise NotFoundError("User profile not found", code="PROFILE_NOT_FOUND")

        effective = self._guardrail.resolve_effective_restrictions(
            db,
            user_id,
            session_id=session_id,
            now=current_time,
        )
        session_row = db.scalar(
            select(ConversationSession).where(
                ConversationSession.id == session_id,
                ConversationSession.user_id == user_id,
            )
        )
        if session_row is None:
            raise NotFoundError("Conversation session not found", code="SESSION_NOT_FOUND")

        total_messages = int(
            db.scalar(
                select(func.count(ConversationMessage.id)).where(
                    ConversationMessage.session_id == session_id,
                    ConversationMessage.user_id == user_id,
                )
            )
            or 0
        )
        msg_rows = db.scalars(
            select(ConversationMessage)
            .where(
                ConversationMessage.session_id == session_id,
                ConversationMessage.user_id == user_id,
            )
            .order_by(ConversationMessage.sequence_no.asc())
            .limit(limit)
            .offset(offset)
        ).all()

        return ConversationDetailResponse(
            session=_session_row_to_out(session_row),
            effective_restrictions=_restrictions_to_dict(
                effective,
                city=profile_row.default_city,
            ),
            messages=[ConversationMessageOut.model_validate(row) for row in msg_rows],
            total_messages=total_messages,
            limit=limit,
            offset=offset,
            has_more=(offset + len(msg_rows)) < total_messages,
        )

    def load_bounded_history(
        self,
        db: Session,
        user_id: uuid.UUID,
        session_id: uuid.UUID,
        *,
        max_messages: int = MAX_CONTEXT_HISTORY_MESSAGES,
    ) -> list[ConversationMessageOut]:
        """Load at most the latest N messages in chronological order."""
        rows = db.scalars(
            select(ConversationMessage)
            .where(
                ConversationMessage.session_id == session_id,
                ConversationMessage.user_id == user_id,
            )
            .order_by(ConversationMessage.sequence_no.desc())
            .limit(max_messages)
        ).all()
        rows_asc = list(reversed(rows))
        return [ConversationMessageOut.model_validate(row) for row in rows_asc]

    def purge_expired_sessions(
        self,
        db: Session,
        *,
        now: datetime | None = None,
    ) -> int:
        """Delete expired sessions unreferenced by order_confirmations (messages cascade)."""
        current_time = self._normalize_utc(now)
        referenced_subq = select(OrderConfirmation.session_id).where(
            OrderConfirmation.session_id.is_not(None)
        )
        res = db.execute(
            delete(ConversationSession).where(
                ConversationSession.expires_at <= current_time,
                ConversationSession.id.not_in(referenced_subq),
            )
        )
        return int(res.rowcount or 0)

    def _sanitize_replay_payload(
        self,
        db: Session,
        *,
        auth_user: AuthenticatedUser,
        session_id: uuid.UUID,
        stored_payload: dict[str, Any],
        effective_restrictions: EffectiveRestrictions,
        city: str,
        current_time: datetime,
    ) -> ChatResponse:
        """Validate stored replay belongs to caller and scrub stale order previews."""
        parsed = ChatResponse.model_validate(stored_payload)
        if parsed.session_id != session_id:
            raise ConflictError("Stored replay does not match target session", code="REPLAY_MISMATCH")

        preview = parsed.preview
        if preview and isinstance(preview, dict):
            token = preview.get("confirmation_token")
            if not isinstance(token, str) or not token:
                preview = None
            else:
                conf = db.scalar(
                    select(OrderConfirmation).where(
                        OrderConfirmation.confirmation_token == token,
                        OrderConfirmation.user_id == auth_user.user_id,
                    )
                )
                if (
                    conf is None
                    or conf.used_at is not None
                    or conf.expires_at <= current_time
                ):
                    preview = None

        return parsed.model_copy(
            update={
                "preview": preview,
                "effective_restrictions": _restrictions_to_dict(
                    effective_restrictions,
                    city=city,
                ),
                "deduplicated": True,
            }
        )

    def _process_chat_turn_split_tx(
        self,
        *,
        session_factory: Callable[[], Session],
        auth_user: AuthenticatedUser,
        request: ChatRequest,
        turn_executor: ChatTurnExecutor | None = None,
        on_event: Callable[[dict[str, Any]], None] | None = None,
        now: datetime | None = None,
    ) -> ChatResponse:
        """H-4: 3-phase chat lifecycle (short read TX -> lock-free LLM -> short write TX)."""
        import inspect

        current_time = self._normalize_utc(now)
        message_hash = self._hash_message(request.message)

        # Phase 1: Short Read/Setup Transaction (releases all DB locks before LLM inference)
        with session_factory() as db1:
            with db1.begin():
                user_row = db1.scalar(
                    select(User).where(User.id == auth_user.user_id).with_for_update(read=True)
                )
                if user_row is None:
                    raise NotFoundError("Authenticated user not found", code="USER_NOT_FOUND")

                profile_row = db1.scalar(
                    select(UserProfile)
                    .where(UserProfile.user_id == auth_user.user_id)
                    .with_for_update(read=True)
                )
                if profile_row is None:
                    raise NotFoundError("User profile not found", code="PROFILE_NOT_FOUND")

                default_city = profile_row.default_city

                if request.session_id is None:
                    if request.client_message_id is not None:
                        if db1.bind is not None and db1.bind.dialect.name == "postgresql":
                            db1.execute(
                                text("SELECT pg_advisory_xact_lock(hashtext(:k))"),
                                {
                                    "k": f"chat_first_msg:{auth_user.user_id}:{request.client_message_id}"
                                },
                            )
                        existing_first = db1.scalar(
                            select(ConversationMessage)
                            .where(
                                ConversationMessage.user_id == auth_user.user_id,
                                ConversationMessage.client_message_id == request.client_message_id,
                            )
                            .order_by(
                                ConversationMessage.created_at.asc(),
                                ConversationMessage.id.asc(),
                            )
                            .limit(1)
                        )
                        if existing_first is not None:
                            if existing_first.request_content_hash != message_hash:
                                raise ConflictError(
                                    "client_message_id was already used with different message content",
                                    code="CLIENT_MESSAGE_ID_CONFLICT",
                                )
                            if existing_first.response_payload is None:
                                raise ConflictError(
                                    "Existing message turn is incomplete and cannot be replayed safely",
                                    code="INCOMPLETE_TURN_REPLAY",
                                )
                            eff = self._guardrail.resolve_effective_restrictions(
                                db1,
                                auth_user.user_id,
                                session_id=existing_first.session_id,
                                now=current_time,
                            )
                            return self._sanitize_replay_payload(
                                db1,
                                auth_user=auth_user,
                                session_id=existing_first.session_id,
                                stored_payload=existing_first.response_payload,
                                effective_restrictions=eff,
                                city=default_city,
                                current_time=current_time,
                            )
                    created = self._session_service.create_session(
                        db1,
                        auth_user.user_id,
                        now=current_time,
                    )
                    session_row = db1.scalar(
                        select(ConversationSession)
                        .where(
                            ConversationSession.id == created.id,
                            ConversationSession.user_id == auth_user.user_id,
                        )
                        .with_for_update()
                    )
                else:
                    session_row = db1.scalar(
                        select(ConversationSession)
                        .where(
                            ConversationSession.id == request.session_id,
                            ConversationSession.user_id == auth_user.user_id,
                        )
                        .with_for_update()
                        .execution_options(populate_existing=True)
                    )

                if session_row is None:
                    raise NotFoundError("Conversation session not found", code="SESSION_NOT_FOUND")
                if session_row.expires_at <= current_time:
                    raise ConflictError("Conversation session has expired", code="SESSION_EXPIRED")

                effective = self._guardrail.resolve_effective_restrictions(
                    db1,
                    auth_user.user_id,
                    session_id=session_row.id,
                    now=current_time,
                )

                if request.client_message_id is not None:
                    existing = db1.scalar(
                        select(ConversationMessage).where(
                            ConversationMessage.session_id == session_row.id,
                            ConversationMessage.user_id == auth_user.user_id,
                            ConversationMessage.client_message_id == request.client_message_id,
                        )
                    )
                    if existing is not None:
                        if existing.request_content_hash != message_hash:
                            raise ConflictError(
                                "client_message_id was already used with different message content",
                                code="CLIENT_MESSAGE_ID_CONFLICT",
                            )
                        if existing.response_payload is None:
                            raise ConflictError(
                                "Existing message turn is incomplete and cannot be replayed safely",
                                code="INCOMPLETE_TURN_REPLAY",
                            )
                        return self._sanitize_replay_payload(
                            db1,
                            auth_user=auth_user,
                            session_id=session_row.id,
                            stored_payload=existing.response_payload,
                            effective_restrictions=effective,
                            city=default_city,
                            current_time=current_time,
                        )

                target_session_id = session_row.id
                session_out = _session_row_to_out(session_row)
                history = self.load_bounded_history(
                    db1,
                    auth_user.user_id,
                    target_session_id,
                    max_messages=MAX_CONTEXT_HISTORY_MESSAGES,
                )

        # Phase 2: Slow LLM Inference (zero DB locks held; tool calls use short transactions)
        executor = turn_executor or self._default_executor
        exec_sig = inspect.signature(executor.execute_turn).parameters
        if "session_factory" in exec_sig:
            exec_kwargs: dict[str, Any] = {
                "db": None,
                "auth_user": auth_user,
                "session": session_out,
                "history": history,
                "user_message": request.message,
                "effective_restrictions": effective,
                "default_city": default_city,
                "session_factory": session_factory,
            }
            if on_event is not None and "on_event" in exec_sig:
                exec_kwargs["on_event"] = on_event
            turn_result = executor.execute_turn(**exec_kwargs)
        else:
            with session_factory() as db2:
                with db2.begin():
                    exec_kwargs2: dict[str, Any] = {
                        "db": db2,
                        "auth_user": auth_user,
                        "session": session_out,
                        "history": history,
                        "user_message": request.message,
                        "effective_restrictions": effective,
                        "default_city": default_city,
                    }
                    if on_event is not None and "on_event" in exec_sig:
                        exec_kwargs2["on_event"] = on_event
                    turn_result = executor.execute_turn(**exec_kwargs2)

        # Phase 3: Short Write/Persist Transaction
        with session_factory() as db3:
            with db3.begin():
                session_row = db3.scalar(
                    select(ConversationSession)
                    .where(
                        ConversationSession.id == target_session_id,
                        ConversationSession.user_id == auth_user.user_id,
                    )
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
                if session_row is None:
                    raise NotFoundError("Conversation session not found", code="SESSION_NOT_FOUND")

                effective_after = self._guardrail.resolve_effective_restrictions(
                    db3,
                    auth_user.user_id,
                    session_id=session_row.id,
                    now=current_time,
                )

                if request.client_message_id is not None:
                    raced = db3.scalar(
                        select(ConversationMessage).where(
                            ConversationMessage.session_id == session_row.id,
                            ConversationMessage.user_id == auth_user.user_id,
                            ConversationMessage.client_message_id == request.client_message_id,
                        )
                    )
                    if raced is not None and raced.response_payload is not None:
                        return self._sanitize_replay_payload(
                            db3,
                            auth_user=auth_user,
                            session_id=session_row.id,
                            stored_payload=raced.response_payload,
                            effective_restrictions=effective_after,
                            city=default_city,
                            current_time=current_time,
                        )

                current_max_seq = int(
                    db3.scalar(
                        select(func.coalesce(func.max(ConversationMessage.sequence_no), 0)).where(
                            ConversationMessage.session_id == session_row.id
                        )
                    )
                    or 0
                )

                user_msg = ConversationMessage(
                    session_id=session_row.id,
                    user_id=auth_user.user_id,
                    sequence_no=current_max_seq + 1,
                    role="user",
                    content=request.message,
                    client_message_id=request.client_message_id,
                    request_content_hash=message_hash,
                    created_at=current_time,
                )
                assistant_msg = ConversationMessage(
                    session_id=session_row.id,
                    user_id=auth_user.user_id,
                    sequence_no=current_max_seq + 2,
                    role="assistant",
                    content=turn_result.reply,
                    created_at=current_time,
                )
                db3.add_all([user_msg, assistant_msg])
                db3.flush()

                response = ChatResponse(
                    api_version="v1",
                    session_id=session_row.id,
                    session_version=session_row.version,
                    user_message_id=user_msg.id,
                    assistant_message_id=assistant_msg.id,
                    sequence_no=assistant_msg.sequence_no,
                    reply=turn_result.reply,
                    tool_actions=list(turn_result.tool_actions),
                    preview=turn_result.preview,
                    cart=turn_result.cart,
                    usage=ChatUsageOut(
                        input_tokens=turn_result.input_tokens,
                        output_tokens=turn_result.output_tokens,
                    ),
                    effective_restrictions=_restrictions_to_dict(
                        effective_after,
                        city=default_city,
                    ),
                    turn_status=turn_result.turn_status,
                    deduplicated=False,
                )
                user_msg.response_payload = response.model_dump(mode="json")
                session_row.updated_at = current_time
                db3.flush()
                return response

    def process_chat_turn(
        self,
        db: Session | None,
        auth_user: AuthenticatedUser,
        request: ChatRequest,
        *,
        turn_executor: ChatTurnExecutor | None = None,
        on_event: Callable[[dict[str, Any]], None] | None = None,
        now: datetime | None = None,
        session_factory: Callable[[], Session] | None = None,
    ) -> ChatResponse:
        """Execute and persist one conversation turn with strict ownership and deduplication.

        When ``session_factory`` is provided, Phase 1 (read/setup), Phase 2 (LLM inference),
        and Phase 3 (write/persist) run in separate short transactions so no DB row locks
        are held during slow LLM inference.
        """
        if session_factory is not None:
            return self._process_chat_turn_split_tx(
                session_factory=session_factory,
                auth_user=auth_user,
                request=request,
                turn_executor=turn_executor,
                on_event=on_event,
                now=now,
            )
        assert db is not None, "db is required when session_factory is not provided"
        current_time = self._normalize_utc(now)

        # Follow global lock order: User (SHARE) -> UserProfile (SHARE) -> ConversationSession (UPDATE)
        user_row = db.scalar(
            select(User).where(User.id == auth_user.user_id).with_for_update(read=True)
        )
        if user_row is None:
            raise NotFoundError("Authenticated user not found", code="USER_NOT_FOUND")

        profile_row = db.scalar(
            select(UserProfile)
            .where(UserProfile.user_id == auth_user.user_id)
            .with_for_update(read=True)
        )
        if profile_row is None:
            raise NotFoundError("User profile not found", code="PROFILE_NOT_FOUND")

        message_hash = self._hash_message(request.message)

        if request.session_id is None:
            if request.client_message_id is not None:
                # H-3: Serialize and deduplicate first-message retries without session_id
                if db.bind is not None and db.bind.dialect.name == "postgresql":
                    db.execute(
                        text("SELECT pg_advisory_xact_lock(hashtext(:k))"),
                        {"k": f"chat_first_msg:{auth_user.user_id}:{request.client_message_id}"},
                    )
                existing_first = db.scalar(
                    select(ConversationMessage)
                    .where(
                        ConversationMessage.user_id == auth_user.user_id,
                        ConversationMessage.client_message_id == request.client_message_id,
                    )
                    .order_by(ConversationMessage.created_at.asc(), ConversationMessage.id.asc())
                    .limit(1)
                )
                if existing_first is not None:
                    if existing_first.request_content_hash != message_hash:
                        raise ConflictError(
                            "client_message_id was already used with different message content",
                            code="CLIENT_MESSAGE_ID_CONFLICT",
                        )
                    if existing_first.response_payload is None:
                        raise ConflictError(
                            "Existing message turn is incomplete and cannot be replayed safely",
                            code="INCOMPLETE_TURN_REPLAY",
                        )
                    existing_session_eff = self._guardrail.resolve_effective_restrictions(
                        db,
                        auth_user.user_id,
                        session_id=existing_first.session_id,
                        now=current_time,
                    )
                    return self._sanitize_replay_payload(
                        db,
                        auth_user=auth_user,
                        session_id=existing_first.session_id,
                        stored_payload=existing_first.response_payload,
                        effective_restrictions=existing_session_eff,
                        city=profile_row.default_city,
                        current_time=current_time,
                    )
            created = self._session_service.create_session(
                db,
                auth_user.user_id,
                now=current_time,
            )
            session_row = db.scalar(
                select(ConversationSession)
                .where(
                    ConversationSession.id == created.id,
                    ConversationSession.user_id == auth_user.user_id,
                )
                .with_for_update()
            )
        else:
            session_row = db.scalar(
                select(ConversationSession)
                .where(
                    ConversationSession.id == request.session_id,
                    ConversationSession.user_id == auth_user.user_id,
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        if session_row is None:
            raise NotFoundError("Conversation session not found", code="SESSION_NOT_FOUND")
        if session_row.expires_at <= current_time:
            raise ConflictError("Conversation session has expired", code="SESSION_EXPIRED")

        effective = self._guardrail.resolve_effective_restrictions(
            db,
            auth_user.user_id,
            session_id=session_row.id,
            now=current_time,
        )

        if request.client_message_id is not None:
            existing = db.scalar(
                select(ConversationMessage).where(
                    ConversationMessage.session_id == session_row.id,
                    ConversationMessage.user_id == auth_user.user_id,
                    ConversationMessage.client_message_id == request.client_message_id,
                )
            )
            if existing is not None:
                if existing.request_content_hash != message_hash:
                    raise ConflictError(
                        "client_message_id was already used with different message content",
                        code="CLIENT_MESSAGE_ID_CONFLICT",
                    )
                if existing.response_payload is None:
                    raise ConflictError(
                        "Existing message turn is incomplete and cannot be replayed safely",
                        code="INCOMPLETE_TURN_REPLAY",
                    )
                return self._sanitize_replay_payload(
                    db,
                    auth_user=auth_user,
                    session_id=session_row.id,
                    stored_payload=existing.response_payload,
                    effective_restrictions=effective,
                    city=profile_row.default_city,
                    current_time=current_time,
                )

        history = self.load_bounded_history(
            db,
            auth_user.user_id,
            session_row.id,
            max_messages=MAX_CONTEXT_HISTORY_MESSAGES,
        )
        session_out = _session_row_to_out(session_row)
        executor = turn_executor or self._default_executor
        exec_kwargs: dict[str, Any] = {
            "db": db,
            "auth_user": auth_user,
            "session": session_out,
            "history": history,
            "user_message": request.message,
            "effective_restrictions": effective,
            "default_city": profile_row.default_city,
        }
        if on_event is not None and hasattr(executor, "execute_turn"):
            import inspect

            if "on_event" in inspect.signature(executor.execute_turn).parameters:
                exec_kwargs["on_event"] = on_event
        turn_result = executor.execute_turn(**exec_kwargs)

        # Re-read locked session version in case turn_executor tightened session restrictions
        db.refresh(session_row)
        effective_after = self._guardrail.resolve_effective_restrictions(
            db,
            auth_user.user_id,
            session_id=session_row.id,
            now=current_time,
        )

        current_max_seq = int(
            db.scalar(
                select(func.coalesce(func.max(ConversationMessage.sequence_no), 0)).where(
                    ConversationMessage.session_id == session_row.id
                )
            )
            or 0
        )

        user_msg = ConversationMessage(
            session_id=session_row.id,
            user_id=auth_user.user_id,
            sequence_no=current_max_seq + 1,
            role="user",
            content=request.message,
            client_message_id=request.client_message_id,
            request_content_hash=message_hash,
            created_at=current_time,
        )
        assistant_msg = ConversationMessage(
            session_id=session_row.id,
            user_id=auth_user.user_id,
            sequence_no=current_max_seq + 2,
            role="assistant",
            content=turn_result.reply,
            created_at=current_time,
        )
        db.add_all([user_msg, assistant_msg])
        db.flush()

        response = ChatResponse(
            api_version="v1",
            session_id=session_row.id,
            session_version=session_row.version,
            user_message_id=user_msg.id,
            assistant_message_id=assistant_msg.id,
            sequence_no=assistant_msg.sequence_no,
            reply=turn_result.reply,
            tool_actions=list(turn_result.tool_actions),
            preview=turn_result.preview,
            cart=turn_result.cart,
            usage=ChatUsageOut(
                input_tokens=turn_result.input_tokens,
                output_tokens=turn_result.output_tokens,
            ),
            effective_restrictions=_restrictions_to_dict(
                effective_after,
                city=profile_row.default_city,
            ),
            turn_status=turn_result.turn_status,
            deduplicated=False,
        )
        user_msg.response_payload = response.model_dump(mode="json")
        session_row.updated_at = current_time
        db.flush()
        return response
