"""Shared FastAPI dependencies for database transactions and JWT authentication."""

from __future__ import annotations

from collections.abc import Callable, Generator

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import User
from app.db.session import SessionLocal
from app.schemas.auth import AuthenticatedUser
from app.services.auth_service import AuthService
from app.services.exceptions import AuthenticationError

_bearer_scheme = HTTPBearer(auto_error=False)
_auth_service = AuthService()
_USER_SCOPES: frozenset[str] = frozenset({"user"})


def get_auth_service() -> AuthService:
    """Return the shared AuthService instance."""
    return _auth_service


def get_db_tx() -> Generator[Session, None, None]:
    """Yield a caller-owned SQLAlchemy Session wrapped in a single transaction."""
    db = SessionLocal()
    try:
        with db.begin():
            yield db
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
