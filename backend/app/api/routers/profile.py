"""Authenticated user profile REST endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.deps import get_auth_service, get_current_user, get_db_tx
from app.schemas.auth import AuthenticatedUser, ProfileOut, ProfileUpdate
from app.services.auth_service import AuthService

router = APIRouter(prefix="/profile", tags=["profile"])


@router.get(
    "",
    response_model=ProfileOut,
    status_code=status.HTTP_200_OK,
)
def read_profile(
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db_tx),
    auth_service: AuthService = Depends(get_auth_service),
) -> ProfileOut:
    """Return the authenticated user's own profile."""
    return auth_service.get_profile(db, current_user.user_id)


@router.patch(
    "",
    response_model=ProfileOut,
    status_code=status.HTTP_200_OK,
)
def patch_profile(
    payload: ProfileUpdate,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db_tx),
    auth_service: AuthService = Depends(get_auth_service),
) -> ProfileOut:
    """Update the authenticated user's own profile and increment its version."""
    result = auth_service.update_profile(db, current_user.user_id, payload)
    db.commit()
    return result
