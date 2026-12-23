"""Stateless JWT authentication, Argon2id password hashing, and user profile service."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Literal

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from jwt import InvalidTokenError
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db.enums import DietType
from app.db.models import User, UserProfile
from app.schemas.auth import (
    AuthenticatedUser,
    AuthTokenResponse,
    LoginRequest,
    ProfileOut,
    ProfileUpdate,
    SignupRequest,
    UserOut,
)
from app.schemas.eval import EvalTokenRequest, EvalTokenResponse
from app.services.eta_service import CITY_CENTER_COORDS, EtaService
from app.services.exceptions import (
    AuthenticationError,
    ConflictError,
    NotFoundError,
    ValidationDomainError,
)
from app.services.guardrail_service import GuardrailService

_PLACEHOLDER_SECRET = "replace_with_random_32_byte_hex_secret"
_MIN_SECRET_LENGTH = 32
_ALLOWED_JWT_ALGORITHMS: frozenset[str] = frozenset({"HS256"})
_ALLOWED_SCOPES: frozenset[str] = frozenset({"user", "eval"})
_USER_ONLY_SCOPES: frozenset[str] = frozenset({"user"})


class AuthService:
    """Manages Argon2id passwords, stateless JWTs, atomic signup, and user profiles."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        guardrail_service: GuardrailService | None = None,
        eta_service: EtaService | None = None,
    ) -> None:
        self._settings = settings
        self._guardrail = guardrail_service or GuardrailService()
        self._eta = eta_service or EtaService()
        self._hasher = PasswordHasher()
        self._dummy_hash = self._hasher.hash("dummy-timing-guard-password")

    def _get_settings(self) -> Settings:
        return self._settings or get_settings()

    @staticmethod
    def _normalize_utc(dt: datetime | None) -> datetime:
        current = dt or datetime.now(timezone.utc)
        if current.tzinfo is None:
            return current.replace(tzinfo=timezone.utc)
        return current

    def _require_jwt_secret(self) -> tuple[str, str, int]:
        settings = self._get_settings()
        algorithm = settings.jwt_algorithm
        if algorithm not in _ALLOWED_JWT_ALGORITHMS:
            raise RuntimeError(
                f"Unsupported JWT_ALGORITHM configuration: {algorithm!r}; only HS256 is supported"
            )
        secret = settings.jwt_secret_key
        if (
            not secret
            or len(secret) < _MIN_SECRET_LENGTH
            or secret == _PLACEHOLDER_SECRET
        ):
            raise RuntimeError(
                "JWT_SECRET_KEY must be configured with at least 32 characters"
            )
        return secret, algorithm, settings.access_token_expire_minutes

    def hash_password(self, password: str) -> str:
        """Validate password input and return an Argon2id hash."""
        if not isinstance(password, str) or "\x00" in password or not password.strip():
            raise ValidationDomainError(
                "Invalid password format",
                code="INVALID_PASSWORD",
            )
        if len(password) < 8 or len(password) > 128:
            raise ValidationDomainError(
                "Password must be between 8 and 128 characters",
                code="INVALID_PASSWORD",
            )
        return self._hasher.hash(password)

    def verify_password(self, password: str, password_hash: str) -> bool:
        """Verify a plaintext password against an Argon2id hash."""
        if not isinstance(password, str) or not password or "\x00" in password:
            return False
        try:
            return bool(self._hasher.verify(password_hash, password))
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False

    def issue_access_token(
        self,
        user_id: uuid.UUID,
        *,
        scope: Literal["user", "eval"] = "user",
        ttl_minutes: int | None = None,
        now: datetime | None = None,
    ) -> tuple[str, datetime]:
        """Issue a signed stateless JWT containing sub, scope, and exp."""
        if scope not in _ALLOWED_SCOPES:
            raise ValidationDomainError(
                f"Unsupported token scope: {scope!r}",
                code="INVALID_SCOPE",
            )
        secret, algorithm, default_ttl = self._require_jwt_secret()
        current_time = self._normalize_utc(now)
        effective_ttl = ttl_minutes if ttl_minutes is not None else default_ttl
        expires_at = current_time + timedelta(minutes=effective_ttl)

        payload = {
            "sub": str(user_id),
            "scope": scope,
            "iat": int(current_time.timestamp()),
            "exp": int(expires_at.timestamp()),
        }
        token = jwt.encode(payload, secret, algorithm=algorithm)
        return token, expires_at

    def verify_access_token(
        self,
        token: str,
        *,
        allowed_scopes: frozenset[str] = _USER_ONLY_SCOPES,
        now: datetime | None = None,
    ) -> AuthenticatedUser:
        """Verify a signed JWT and resolve user identity strictly from sub."""
        if not isinstance(token, str) or not token.strip():
            raise AuthenticationError("Missing bearer token", code="INVALID_TOKEN")
        secret, algorithm, _ = self._require_jwt_secret()
        current_time = self._normalize_utc(now)

        try:
            payload = jwt.decode(
                token.strip(),
                secret,
                algorithms=[algorithm],
                options={
                    "require": ["sub", "scope", "exp"],
                    "verify_exp": now is None,
                },
            )
        except InvalidTokenError as exc:
            raise AuthenticationError(
                "Invalid or expired bearer token",
                code="INVALID_TOKEN",
            ) from exc

        raw_sub = payload.get("sub")
        raw_scope = payload.get("scope")
        raw_exp = payload.get("exp")

        if not isinstance(raw_sub, str):
            raise AuthenticationError("Invalid token subject", code="INVALID_TOKEN")
        try:
            user_id = uuid.UUID(raw_sub)
        except ValueError as exc:
            raise AuthenticationError("Invalid token subject", code="INVALID_TOKEN") from exc

        if not isinstance(raw_scope, str) or raw_scope not in allowed_scopes:
            raise AuthenticationError("Unsupported token scope", code="UNSUPPORTED_SCOPE")

        if not isinstance(raw_exp, (int, float)):
            raise AuthenticationError("Invalid token expiry", code="INVALID_TOKEN")
        expires_at = datetime.fromtimestamp(raw_exp, tz=timezone.utc)
        if expires_at <= current_time:
            raise AuthenticationError("Bearer token has expired", code="TOKEN_EXPIRED")

        return AuthenticatedUser(
            user_id=user_id,
            scope=raw_scope,  # type: ignore[arg-type]
            expires_at=expires_at,
        )

    @staticmethod
    def _email_lock_key(email: str) -> int:
        digest = hashlib.sha256(f"signup:{email}".encode("utf-8")).digest()
        return int.from_bytes(digest[:8], byteorder="big", signed=True)

    @staticmethod
    def _profile_to_out(profile: UserProfile) -> ProfileOut:
        return ProfileOut(
            diet=DietType(profile.diet),
            allergens=list(profile.allergens),
            default_budget_paise=profile.default_budget_paise,
            default_city=profile.default_city,
            default_lat=profile.default_lat,
            default_lng=profile.default_lng,
            default_address=profile.default_address,
            version=profile.version,
        )

    def _validate_profile_coords(
        self,
        lat: float | None,
        lng: float | None,
    ) -> tuple[float | None, float | None]:
        if (lat is None) != (lng is None):
            raise ValidationDomainError(
                "Both default_lat and default_lng must be provided together",
                code="INCOMPLETE_COORDINATES",
            )
        if lat is not None and lng is not None:
            coords = self._eta.normalize_coordinates(lat, lng)
            return coords.lat, coords.lng
        return None, None

    def signup(
        self,
        db: Session,
        request: SignupRequest,
        *,
        now: datetime | None = None,
    ) -> AuthTokenResponse:
        """Create a User and UserProfile atomically and issue a stateless JWT."""
        password_hash = self.hash_password(request.password)
        allergens = list(self._guardrail.validate_allergens(request.profile.allergens))
        norm_lat, norm_lng = self._validate_profile_coords(
            request.profile.default_lat,
            request.profile.default_lng,
        )
        clean_city = (
            request.profile.default_city.strip()
            if request.profile.default_city and request.profile.default_city.strip()
            else None
        )
        clean_addr = (
            request.profile.default_address.strip()
            if request.profile.default_address and request.profile.default_address.strip()
            else None
        )

        # Serialize concurrent signups for the same email without IntegrityError aborts
        db.execute(
            text("SELECT pg_advisory_xact_lock(:key)"),
            {"key": self._email_lock_key(request.email)},
        )
        existing = db.scalar(select(User.id).where(User.email == request.email))
        if existing is not None:
            raise ConflictError(
                "An account with this email already exists",
                code="EMAIL_ALREADY_EXISTS",
            )

        user = User(
            email=request.email,
            password_hash=password_hash,
        )
        db.add(user)
        db.flush()

        profile = UserProfile(
            user_id=user.id,
            diet=request.profile.diet.value,
            allergens=allergens,
            default_budget_paise=request.profile.default_budget_paise,
            default_city=clean_city,
            default_lat=norm_lat,
            default_lng=norm_lng,
            default_address=clean_addr,
            version=1,
        )
        db.add(profile)
        db.flush()

        token, expires_at = self.issue_access_token(user.id, scope="user", now=now)
        user_out = UserOut(
            id=user.id,
            email=user.email,
            created_at=user.created_at,
            profile=self._profile_to_out(profile),
        )
        return AuthTokenResponse(
            access_token=token,
            expires_at=expires_at,
            user=user_out,
        )

    def login(
        self,
        db: Session,
        request: LoginRequest,
        *,
        now: datetime | None = None,
    ) -> AuthTokenResponse:
        """Verify Argon2id credentials and issue a stateless JWT."""
        user = db.scalar(
            select(User)
            .where(User.email == request.email)
            .execution_options(populate_existing=True)
        )
        if user is None:
            # Constant-time mitigation: run Argon2 verification against dummy hash
            self.verify_password(request.password, self._dummy_hash)
            raise AuthenticationError(
                "Invalid email or password",
                code="INVALID_CREDENTIALS",
            )

        if not self.verify_password(request.password, user.password_hash):
            raise AuthenticationError(
                "Invalid email or password",
                code="INVALID_CREDENTIALS",
            )

        profile = db.scalar(
            select(UserProfile)
            .where(UserProfile.user_id == user.id)
            .execution_options(populate_existing=True)
        )
        if profile is None:
            raise NotFoundError("User profile not found", code="PROFILE_NOT_FOUND")

        token, expires_at = self.issue_access_token(user.id, scope="user", now=now)
        user_out = UserOut(
            id=user.id,
            email=user.email,
            created_at=user.created_at,
            profile=self._profile_to_out(profile),
        )
        return AuthTokenResponse(
            access_token=token,
            expires_at=expires_at,
            user=user_out,
        )

    def get_profile(self, db: Session, user_id: uuid.UUID) -> ProfileOut:
        """Return the authenticated user's own profile."""
        profile = db.scalar(
            select(UserProfile)
            .where(UserProfile.user_id == user_id)
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
        if profile is None:
            raise NotFoundError("User profile not found", code="PROFILE_NOT_FOUND")
        return self._profile_to_out(profile)

    def update_profile(
        self,
        db: Session,
        user_id: uuid.UUID,
        request: ProfileUpdate,
    ) -> ProfileOut:
        """Update the authenticated user's profile with FOR UPDATE lock and version bump."""
        profile = db.scalar(
            select(UserProfile)
            .where(UserProfile.user_id == user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if profile is None:
            raise NotFoundError("User profile not found", code="PROFILE_NOT_FOUND")

        fields = request.model_fields_set
        changed = False

        if "diet" in fields:
            if request.diet is None:
                raise ValidationDomainError("diet cannot be null", code="INVALID_DIET")
            if profile.diet != request.diet.value:
                profile.diet = request.diet.value
                changed = True

        if "allergens" in fields:
            if request.allergens is None:
                raise ValidationDomainError(
                    "allergens cannot be null",
                    code="MALFORMED_ALLERGENS",
                )
            validated = list(self._guardrail.validate_allergens(request.allergens))
            if list(profile.allergens) != validated:
                profile.allergens = validated
                changed = True

        if "default_budget_paise" in fields:
            if profile.default_budget_paise != request.default_budget_paise:
                profile.default_budget_paise = request.default_budget_paise
                changed = True

        if "default_city" in fields:
            clean_city = (
                request.default_city.strip()
                if request.default_city and request.default_city.strip()
                else None
            )
            if profile.default_city != clean_city:
                profile.default_city = clean_city
                changed = True

        if "default_address" in fields:
            clean_addr = (
                request.default_address.strip()
                if request.default_address and request.default_address.strip()
                else None
            )
            if profile.default_address != clean_addr:
                profile.default_address = clean_addr
                changed = True

        if "default_lat" in fields or "default_lng" in fields:
            new_lat = request.default_lat if "default_lat" in fields else profile.default_lat
            new_lng = request.default_lng if "default_lng" in fields else profile.default_lng
            norm_lat, norm_lng = self._validate_profile_coords(new_lat, new_lng)
            if profile.default_lat != norm_lat or profile.default_lng != norm_lng:
                profile.default_lat = norm_lat
                profile.default_lng = norm_lng
                changed = True

        if changed:
            profile.version += 1
            db.flush()

        return self._profile_to_out(profile)

    def issue_eval_token(
        self,
        db: Session,
        request: EvalTokenRequest,
        *,
        now: datetime | None = None,
    ) -> EvalTokenResponse:
        """Create a fresh isolated evaluator user/profile and issue a scope='eval' JWT."""
        clean_city = request.city.strip()
        if not clean_city or clean_city.lower() not in CITY_CENTER_COORDS:
            raise ValidationDomainError(
                f"Unsupported evaluation city: {request.city!r}",
                code="INVALID_CITY",
            )
        canonical_city = clean_city.title()
        allergens = list(self._guardrail.validate_allergens(request.allergens))
        budget_paise = request.budget * 100 if request.budget is not None else None

        eval_email = f"eval-{uuid.uuid4().hex}@eval.twiggy-genie.local"
        password_hash = self.hash_password(secrets.token_urlsafe(32))

        user = User(
            email=eval_email,
            password_hash=password_hash,
        )
        db.add(user)
        db.flush()

        profile = UserProfile(
            user_id=user.id,
            diet=request.diet.value,
            allergens=allergens,
            default_budget_paise=budget_paise,
            default_city=canonical_city,
            version=1,
        )
        db.add(profile)
        db.flush()

        settings = self._get_settings()
        token, _ = self.issue_access_token(
            user.id,
            scope="eval",
            ttl_minutes=settings.eval_token_expire_minutes,
            now=now,
        )
        return EvalTokenResponse(token=token)
