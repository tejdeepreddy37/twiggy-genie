"""Pydantic v2 schemas for authentication, stateless JWT claims, and user profiles."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator

from app.db.enums import DietType


def _normalize_email(value: str) -> str:
    cleaned = value.strip().lower()
    if "@" not in cleaned or cleaned.startswith("@") or cleaned.endswith("@"):
        raise ValueError("Invalid email address")
    local, _, domain = cleaned.partition("@")
    if not local or "." not in domain or domain.startswith(".") or domain.endswith("."):
        raise ValueError("Invalid email address")
    return cleaned


class ProfileCreate(BaseModel):
    """Initial dietary, allergen, budget, and delivery profile on signup."""

    model_config = ConfigDict(frozen=True)

    diet: DietType = DietType.VEG
    allergens: list[str] = Field(default_factory=list)
    default_budget_paise: StrictInt | None = Field(default=None, gt=0)
    default_city: str | None = Field(default=None, max_length=100)
    default_lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    default_lng: float | None = Field(default=None, ge=-180.0, le=180.0)
    default_address: str | None = Field(default=None, max_length=500)


class ProfileUpdate(BaseModel):
    """Partial update payload for the authenticated user's profile."""

    model_config = ConfigDict(frozen=True)

    diet: DietType | None = None
    allergens: list[str] | None = None
    default_budget_paise: StrictInt | None = Field(default=None, gt=0)
    default_city: str | None = Field(default=None, max_length=100)
    default_lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    default_lng: float | None = Field(default=None, ge=-180.0, le=180.0)
    default_address: str | None = Field(default=None, max_length=500)


class SignupRequest(BaseModel):
    """User registration request with atomic profile creation."""

    model_config = ConfigDict(frozen=True)

    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=8, max_length=128)
    profile: ProfileCreate = Field(default_factory=ProfileCreate)

    @field_validator("email")
    @classmethod
    def _validate_email(cls, value: str) -> str:
        return _normalize_email(value)


class LoginRequest(BaseModel):
    """Email/password authentication request."""

    model_config = ConfigDict(frozen=True)

    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def _validate_email(cls, value: str) -> str:
        return _normalize_email(value)


class ProfileOut(BaseModel):
    """Serialized user profile (never includes internal/other users' data)."""

    model_config = ConfigDict(frozen=True, from_attributes=True)

    diet: DietType
    allergens: list[str]
    default_budget_paise: StrictInt | None
    default_city: str | None
    default_lat: float | None
    default_lng: float | None
    default_address: str | None
    version: StrictInt = Field(ge=1)


class UserOut(BaseModel):
    """Public user representation (never includes password_hash)."""

    model_config = ConfigDict(frozen=True, from_attributes=True)

    id: UUID
    email: str
    created_at: datetime
    profile: ProfileOut


class AuthTokenResponse(BaseModel):
    """Issued stateless JWT bearer token and authenticated user summary."""

    model_config = ConfigDict(frozen=True)

    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_at: datetime
    user: UserOut


class AuthenticatedUser(BaseModel):
    """Verified identity extracted strictly from a signed JWT."""

    model_config = ConfigDict(frozen=True)

    user_id: UUID
    scope: Literal["user", "eval"]
    expires_at: datetime


class LogoutResponse(BaseModel):
    """Stateless logout acknowledgement (client must discard the bearer token)."""

    model_config = ConfigDict(frozen=True)

    logged_out: bool = True
    detail: str
