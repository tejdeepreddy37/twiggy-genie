"""Authentication REST endpoints: signup, login, and stateless logout."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.api.deps import get_auth_service, get_current_user, get_db_tx
from app.config import get_settings
from app.rate_limit import PerProcessSlidingWindowLimiter
from app.schemas.auth import (
    AuthenticatedUser,
    AuthTokenResponse,
    LoginRequest,
    LogoutResponse,
    SignupRequest,
)
from app.services.auth_service import AuthService

router = APIRouter(prefix="/auth", tags=["auth"])
_login_rate_limiter = PerProcessSlidingWindowLimiter(window_seconds=60.0)


def _require_login_rate_limit(request: Request) -> None:
    settings = get_settings()
    client_ip = request.client.host if request.client is not None else "unknown"
    if not _login_rate_limiter.allow(
        client_ip,
        limit=settings.login_rate_limit_per_minute,
    ):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts. Please wait a minute and try again.",
        )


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
    dependencies=[Depends(_require_login_rate_limit)],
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
