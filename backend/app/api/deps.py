"""Shared FastAPI dependencies for database transactions and JWT authentication."""

from __future__ import annotations

from collections.abc import Callable, Generator

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.db.models import User
from app.db.session import SessionLocal
from app.schemas.auth import AuthenticatedUser
from app.services.auth_service import AuthService
from app.services.cart_service import CartService
from app.services.catalog_service import CatalogService
from app.services.conversation_service import ConversationService
from app.services.exceptions import AuthenticationError
from app.services.order_confirmation_service import OrderConfirmationService
from app.services.order_service import OrderService
from app.services.session_service import ConversationSessionService

_bearer_scheme = HTTPBearer(auto_error=False)
_auth_service = AuthService()
_catalog_service = CatalogService()
_cart_service = CartService()
_order_confirmation_service = OrderConfirmationService()
_order_service = OrderService()
_session_service = ConversationSessionService()
_conversation_service: ConversationService | None = None
_USER_SCOPES: frozenset[str] = frozenset({"user"})
_CHAT_SCOPES: frozenset[str] = frozenset({"user", "eval"})


def get_auth_service() -> AuthService:
    """Return the shared AuthService instance."""
    return _auth_service


def get_catalog_service() -> CatalogService:
    """Return the shared CatalogService instance."""
    return _catalog_service


def get_cart_service() -> CartService:
    """Return the shared CartService instance."""
    return _cart_service


def get_order_confirmation_service() -> OrderConfirmationService:
    """Return the shared OrderConfirmationService instance."""
    return _order_confirmation_service


def get_order_service() -> OrderService:
    """Return the shared OrderService instance."""
    return _order_service


def get_conversation_session_service() -> ConversationSessionService:
    """Return the shared ConversationSessionService instance."""
    return _session_service


def get_conversation_service() -> ConversationService:
    """Return the shared ConversationService instance backed by the configured LLMProvider."""
    global _conversation_service
    settings = get_settings()
    if _conversation_service is None or settings.ai_provider != "mock":
        from app.ai.gemini import build_llm_provider
        from app.ai.orchestrator import AgentOrchestrator

        provider = build_llm_provider(settings)
        orchestrator = AgentOrchestrator(
            llm_provider=provider,
            session_service=_session_service,
            catalog_service=_catalog_service,
            cart_service=_cart_service,
            confirmation_service=_order_confirmation_service,
            order_service=_order_service,
            max_input_tokens=settings.ai_max_input_tokens,
            request_timeout_seconds=settings.ai_request_timeout_seconds,
        )
        svc = ConversationService(
            session_service=_session_service,
            default_executor=orchestrator,
        )
        if settings.ai_provider == "mock":
            _conversation_service = svc
        return svc
    return _conversation_service


def get_db_session_factory() -> Callable[[], Session]:
    """Return a factory creating a single-thread-owned SQLAlchemy Session."""
    return SessionLocal


def get_db_tx() -> Generator[Session, None, None]:
    """Yield a caller-owned SQLAlchemy Session with explicit commit/rollback safety."""
    db = SessionLocal()
    db.begin()
    try:
        yield db
        if db.in_transaction():
            db.commit()
    except BaseException:
        if db.in_transaction():
            db.rollback()
        raise
    finally:
        db.close()


def require_bearer_token(
    allowed_scopes: frozenset[str] = _USER_SCOPES,
) -> Callable[..., AuthenticatedUser]:
    """Build a FastAPI dependency that verifies JWT signature, expiry, and allowed scopes."""

    def _dependency(
        credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
        auth_service: AuthService = Depends(get_auth_service),
    ) -> AuthenticatedUser:
        if credentials is None or credentials.scheme.lower() != "bearer":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Missing bearer token",
                headers={"WWW-Authenticate": "Bearer"},
            )
        try:
            return auth_service.verify_access_token(
                credentials.credentials,
                allowed_scopes=allowed_scopes,
            )
        except AuthenticationError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=exc.message,
                headers={"WWW-Authenticate": "Bearer"},
            ) from exc

    return _dependency


verify_user_bearer_token = require_bearer_token(_USER_SCOPES)
verify_chat_bearer_token = require_bearer_token(_CHAT_SCOPES)
verify_mcp_bearer_token = require_bearer_token(frozenset({"user", "eval"}))


def get_chat_user(
    auth_user: AuthenticatedUser = Depends(verify_chat_bearer_token),
    db: Session = Depends(get_db_tx),
) -> AuthenticatedUser:
    """Return an existing user identity resolved strictly from a user or eval JWT."""
    exists = db.scalar(select(User.id).where(User.id == auth_user.user_id))
    if exists is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authenticated user does not exist",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return auth_user


def get_current_user(
    auth_user: AuthenticatedUser = Depends(verify_user_bearer_token),
    db: Session = Depends(get_db_tx),
) -> AuthenticatedUser:
    """Return an existing user identity resolved strictly from a verified scope='user' JWT."""
    exists = db.scalar(select(User.id).where(User.id == auth_user.user_id))
    if exists is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authenticated user does not exist",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return auth_user


def get_mcp_user(
    auth_user: AuthenticatedUser = Depends(verify_mcp_bearer_token),
    session_factory: Callable[[], Session] = Depends(get_db_session_factory),
) -> AuthenticatedUser:
    """Return an existing user identity from a verified scope='user' or scope='eval' JWT."""
    db = session_factory()
    try:
        db.begin()
        exists = db.scalar(select(User.id).where(User.id == auth_user.user_id))
        db.commit()
    except BaseException:
        if db.in_transaction():
            db.rollback()
        raise
    finally:
        db.close()
    if exists is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authenticated user does not exist",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return auth_user
