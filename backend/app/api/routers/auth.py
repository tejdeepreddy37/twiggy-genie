"""Authentication REST endpoints: signup, login, and stateless logout."""

from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.deps import get_auth_service, get_current_user, get_db_tx
from app.schemas.auth import (
    AuthenticatedUser,
    AuthTokenResponse,
    LoginRequest,
    LogoutResponse,
    SignupRequest,
)
from app.services.auth_service import AuthService

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/register",
    response_model=AuthTokenResponse,
    status_code=status.HTTP_201_CREATED,
)
def register(
    payload: SignupRequest,
    db: Session = Depends(get_db_tx),
    auth_service: AuthService = Depends(get_auth_service),
) -> AuthTokenResponse:
    """Register a new user and profile atomically and issue a stateless JWT."""
    result = auth_service.signup(db, payload)
    db.commit()
    return result


@router.post(
    "/login",
    response_model=AuthTokenResponse,
    status_code=status.HTTP_200_OK,
)
def login(
    payload: LoginRequest,
    db: Session = Depends(get_db_tx),
    auth_service: AuthService = Depends(get_auth_service),
) -> AuthTokenResponse:
    """Verify Argon2id credentials and issue a stateless JWT."""
    return auth_service.login(db, payload)


@router.post(
    "/logout",
    response_model=LogoutResponse,
    status_code=status.HTTP_200_OK,
)
def logout(
    _current_user: AuthenticatedUser = Depends(get_current_user),
) -> LogoutResponse:
    """Stateless JWT logout: client must discard its stored access token.

    JWTs are stateless and are not server-side revoked by this endpoint.
    """
    return LogoutResponse(
        logged_out=True,
        detail="Stateless JWT logout: discard the access token on the client.",
    )
