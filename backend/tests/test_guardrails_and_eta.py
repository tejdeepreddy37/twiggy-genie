"""Unit and isolated DB tests for GuardrailService and EtaService."""

import uuid
from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session

from app.db.enums import DietType, VegType
from app.db.models import Base, ConversationSession, Dish, Restaurant, User, UserProfile
from app.db.session import engine
from app.schemas.catalog import RestaurantSearchParams
from app.schemas.guardrail import DishFilterParams, EffectiveRestrictions
from app.services.eta_service import CITY_CENTER_COORDS, EtaService
from app.services.exceptions import (
    ConflictError,
    MalformedDishDataError,
    NotFoundError,
    RestrictionViolationError,
    ValidationDomainError,
)
from app.services.guardrail_service import ALLOWED_ALLERGENS, GuardrailService

ALLOWED_TEST_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
REQUIRED_TEST_DATABASE = "twiggy_genie_test"


@contextmanager
def _isolated_schema(target_engine: Engine) -> Generator[Connection, None, None]:
    if target_engine.url.host not in ALLOWED_TEST_HOSTS:
        raise RuntimeError(f"Refusing non-local host: {target_engine.url.host!r}")
    schema_name = f"test_m22_{uuid.uuid4().hex[:12]}"
    with target_engine.connect() as conn:
        if conn.execute(text("SELECT current_database()")).scalar() != REQUIRED_TEST_DATABASE:
            raise RuntimeError("Wrong test database")
        schema_created = False
        primary_exc: BaseException | None = None
        try:
            conn.execute(text(f'CREATE SCHEMA "{schema_name}"'))
            schema_created = True
            conn.execute(text(f'SET search_path TO "{schema_name}"'))
            conn.commit()
            Base.metadata.create_all(bind=conn)
            conn.commit()
            yield conn
        except BaseException as exc:
            primary_exc = exc
            raise
        finally:
            try:
                conn.rollback()
                conn.execute(text("SET search_path TO public"))
                if schema_created:
                    conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
                conn.commit()
            except Exception:
                if primary_exc is None:
                    raise


def _dish(
    *,
    veg_type: str = "veg",
    jain_friendly: bool = False,
    spice_level: int = 2,
    allergens: list[str] | None = None,
) -> Dish:
    return Dish(
        id="D0001",
        restaurant_id="R001",
        name="Test Dish",
        veg_type=veg_type,
        jain_friendly=jain_friendly,
        spice_level=spice_level,
        allergens=allergens or [],
        price_paise=15000,
        prep_minutes=15,
        rating=4.5,
    )


def test_diet_modes_and_jain_friendly_rules() -> None:
    """All 4 diet modes enforce exact rules, including explicit Jain checks."""
    gs = GuardrailService()
    veg_dish = _dish(veg_type="veg", jain_friendly=False)
    jain_dish = _dish(veg_type="veg", jain_friendly=True)
    egg_dish = _dish(veg_type="egg", jain_friendly=False)
    nonveg_dish = _dish(veg_type="nonveg", jain_friendly=False)

    # N6 cases 1-4: Jain explicit enforcement
    jain_r = EffectiveRestrictions(diet=DietType.JAIN)
    assert gs.is_dish_allowed(jain_dish, jain_r) is True
    gs.assert_dish_allowed(jain_dish, jain_r)
    for forbidden in (veg_dish, egg_dish, nonveg_dish):
        assert gs.is_dish_allowed(forbidden, jain_r) is False
        with pytest.raises(RestrictionViolationError, match="violates jain"):
            gs.assert_dish_allowed(forbidden, jain_r)

    # Malformed veg_type and jain_friendly fail safely
    bad_dish = _dish(veg_type="mystery")
    with pytest.raises(MalformedDishDataError, match="Invalid dish veg_type"):
        gs.is_dish_allowed(bad_dish, jain_r)

    bad_jain_dish = _dish(veg_type="veg")
    bad_jain_dish.jain_friendly = "yes"  # type: ignore[assignment]
    with pytest.raises(MalformedDishDataError, match="Invalid dish jain_friendly"):
        gs.is_dish_allowed(bad_jain_dish, jain_r)

    veg_r = EffectiveRestrictions(diet=DietType.VEG)
    assert gs.is_dish_allowed(jain_dish, veg_r) is True
    assert gs.is_dish_allowed(veg_dish, veg_r) is True
    assert gs.is_dish_allowed(egg_dish, veg_r) is False
    assert gs.is_dish_allowed(nonveg_dish, veg_r) is False
    # Non-Jain veg profile with jain_friendly=True / False / None
    assert gs.is_dish_allowed(jain_dish, veg_r, DishFilterParams(jain_friendly=True)) is True
    assert gs.is_dish_allowed(veg_dish, veg_r, DishFilterParams(jain_friendly=True)) is False
    assert gs.is_dish_allowed(jain_dish, veg_r, DishFilterParams(jain_friendly=False)) is False
    assert gs.is_dish_allowed(veg_dish, veg_r, DishFilterParams(jain_friendly=False)) is True

    egg_r = EffectiveRestrictions(diet=DietType.EGGETARIAN)
    assert gs.is_dish_allowed(veg_dish, egg_r) is True
    assert gs.is_dish_allowed(egg_dish, egg_r) is True
    assert gs.is_dish_allowed(nonveg_dish, egg_r) is False

    nonveg_r = EffectiveRestrictions(diet=DietType.NONVEG)
    assert gs.is_dish_allowed(veg_dish, nonveg_r) is True
    assert gs.is_dish_allowed(egg_dish, nonveg_r) is True
    assert gs.is_dish_allowed(nonveg_dish, nonveg_r) is True
    # Nonveg profile with jain_friendly=True/False
    assert gs.is_dish_allowed(jain_dish, nonveg_r, DishFilterParams(jain_friendly=True)) is True
    assert gs.is_dish_allowed(nonveg_dish, nonveg_r, DishFilterParams(jain_friendly=True)) is False
    assert gs.is_dish_allowed(jain_dish, nonveg_r, DishFilterParams(jain_friendly=False)) is False
    assert gs.is_dish_allowed(nonveg_dish, nonveg_r, DishFilterParams(jain_friendly=False)) is True


def test_jain_profile_cannot_be_loosened_by_session() -> None:
    """N6 case 5: Session restrictions cannot loosen a Jain profile."""
    now = datetime.now(timezone.utc)
    gs = GuardrailService()
    with _isolated_schema(engine) as conn:
        with Session(bind=conn) as db:
            u = User(email="jain_lock@example.com", password_hash="x")
            db.add(u)
            db.flush()
            db.add(UserProfile(user_id=u.id, diet="jain", allergens=[]))
            s = ConversationSession(
                user_id=u.id,
                effective_diet="nonveg",
                expires_at=now + timedelta(minutes=30),
            )
            db.add(s)
            db.commit()

            resolved = gs.resolve_effective_restrictions(db, u.id, session_id=s.id, now=now)
            assert resolved.diet == DietType.JAIN


@pytest.mark.parametrize("allergen", sorted(ALLOWED_ALLERGENS))
def test_every_known_allergen_is_blocked(allergen: str) -> None:
    """Each of the 7 known allergens is blocked when restricted."""
    gs = GuardrailService()
    r = EffectiveRestrictions(diet=DietType.NONVEG, allergens=(allergen,))
    dish = _dish(allergens=[allergen])
    assert gs.is_dish_allowed(dish, r) is False
    with pytest.raises(RestrictionViolationError):
        gs.assert_dish_allowed(dish, r)


def test_unknown_allergen_fails_safely() -> None:
    """Unknown and malformed allergen inputs raise ValidationDomainError."""
    gs = GuardrailService()
    assert gs.validate_allergens([" Peanut ", "SOY"]) == ("peanut", "soy")

    with pytest.raises(ValidationDomainError, match="Unknown allergen"):
        gs.validate_allergens(["sesame"])
    with pytest.raises(MalformedDishDataError, match="Unknown dish allergen"):
        gs.is_dish_allowed(_dish(allergens=["mustard"]), EffectiveRestrictions(diet=DietType.VEG))

    for bad_collection in (None, {"peanut": True}, "peanut", 123, [123], [None]):
        with pytest.raises(ValidationDomainError) as exc_info:
            gs.validate_allergens(bad_collection)
        assert exc_info.value.code == "MALFORMED_ALLERGENS"


def test_malformed_profile_and_session_allergens_rejected() -> None:
    """Malformed profile/session allergen data fails safely without defaulting to empty."""
    now = datetime.now(timezone.utc)
    gs = GuardrailService()
    with _isolated_schema(engine) as conn:
        with Session(bind=conn) as db:
            u = User(email="malformed_all@example.com", password_hash="x")
            db.add(u)
            db.flush()
            profile = UserProfile(user_id=u.id, diet="veg", allergens=[])
            db.add(profile)
            sess = ConversationSession(
                user_id=u.id,
                extra_allergens=[],
                expires_at=now + timedelta(minutes=30),
            )
            db.add(sess)
            db.commit()

            # Simulate malformed in-memory/corrupted profile allergens (None, dict, str)
            with db.no_autoflush:
                for bad in (None, {"peanut": True}, "peanut"):
                    profile.allergens = bad  # type: ignore[assignment]
                    with pytest.raises(ValidationDomainError) as exc_info:
                        gs.resolve_effective_restrictions(db, u.id, now=now)
                    assert exc_info.value.code == "MALFORMED_ALLERGENS"

                profile.allergens = []
                for bad in (None, {"soy": True}, "soy", [42]):
                    sess.extra_allergens = bad  # type: ignore[assignment]
                    with pytest.raises(ValidationDomainError) as exc_info:
                        gs.resolve_effective_restrictions(db, u.id, session_id=sess.id, now=now)
                    assert exc_info.value.code == "MALFORMED_ALLERGENS"


def test_request_filters_cannot_loosen_profile_restrictions() -> None:
    """Request-level DishFilterParams can only tighten, never loosen."""
    gs = GuardrailService()
    veg_r = EffectiveRestrictions(diet=DietType.VEG)
    nonveg_dish = _dish(veg_type="nonveg")
    assert gs.is_dish_allowed(
        nonveg_dish, veg_r, DishFilterParams(veg_type=VegType.NONVEG)
    ) is False

    jain_r = EffectiveRestrictions(diet=DietType.JAIN)
    jain_dish = _dish(veg_type="veg", jain_friendly=True)
    non_jain_veg = _dish(veg_type="veg", jain_friendly=False)
    # Jain profile + jain_friendly=False filter yields 0 dishes (never loosens)
    assert gs.is_dish_allowed(jain_dish, jain_r, DishFilterParams(jain_friendly=False)) is False
    assert gs.is_dish_allowed(non_jain_veg, jain_r, DishFilterParams(jain_friendly=False)) is False

    # Tightening works: veg user asking for jain_friendly=True, max_spice=1, exclude peanut
    assert gs.is_dish_allowed(
        _dish(veg_type="veg", jain_friendly=True, spice_level=1, allergens=[]),
        veg_r,
        DishFilterParams(jain_friendly=True, max_spice=1, exclude_allergens=("peanut",)),
    ) is True


def test_paired_and_invalid_coordinate_validation() -> None:
    """Paired coordinates, NaN/inf/range checks, and 6-decimal normalization are enforced."""
    valid = RestaurantSearchParams(delivery_lat=12.97161234, delivery_lng=77.59469876)
    assert (valid.delivery_lat, valid.delivery_lng) == (12.971612, 77.594699)

    with pytest.raises(ValueError, match="together"):
        RestaurantSearchParams(delivery_lat=12.97)
    with pytest.raises(ValueError, match="together"):
        RestaurantSearchParams(delivery_lng=77.59)
    with pytest.raises(ValueError):
        RestaurantSearchParams(delivery_lat=float("nan"), delivery_lng=77.59)
    with pytest.raises(ValueError):
        RestaurantSearchParams(delivery_lat=12.97, delivery_lng=float("inf"))
    with pytest.raises(ValueError):
        RestaurantSearchParams(delivery_lat=95.0, delivery_lng=77.59)


def test_budget_enforcement() -> None:
    """assert_within_budget enforces integer-paise limits."""
    gs = GuardrailService()
    r = EffectiveRestrictions(diet=DietType.VEG, max_budget_paise=30000)
    gs.assert_within_budget(30000, r)
    with pytest.raises(RestrictionViolationError, match="exceeds budget"):
        gs.assert_within_budget(30001, r)


def test_profile_session_merge_and_ownership_in_postgres() -> None:
    """Session merges tightening-only, enforces ownership, and rejects expired sessions."""
    now = datetime.now(timezone.utc)
    gs = GuardrailService()
    with _isolated_schema(engine) as conn:
        with Session(bind=conn) as db:
            u1 = User(email="g_u1@example.com", password_hash="x")
            u2 = User(email="g_u2@example.com", password_hash="x")
            db.add_all([u1, u2])
            db.flush()
            db.add(UserProfile(user_id=u1.id, diet="veg", allergens=["peanut"], default_budget_paise=50000))
            db.add(UserProfile(user_id=u2.id, diet="nonveg", allergens=[]))

            # Session attempts to loosen diet to nonveg and raise budget to 80000, while adding soy
            s_tighten = ConversationSession(
                user_id=u1.id,
                effective_diet="nonveg",
                extra_allergens=["soy"],
                max_budget_paise=80000,
                expires_at=now + timedelta(minutes=30),
            )
            s_stricter = ConversationSession(
                user_id=u1.id,
                effective_diet="jain",
                extra_allergens=["dairy"],
                max_budget_paise=30000,
                expires_at=now + timedelta(minutes=30),
            )
            s_expired = ConversationSession(
                user_id=u1.id,
                effective_diet="jain",
                expires_at=now - timedelta(minutes=1),
            )
            db.add_all([s_tighten, s_stricter, s_expired])
            db.commit()

            # Cannot loosen veg->nonveg or 50000->80000, but soy is merged
            r1 = gs.resolve_effective_restrictions(db, u1.id, session_id=s_tighten.id, now=now)
            assert r1.diet == DietType.VEG
            assert r1.allergens == ("peanut", "soy")
            assert r1.max_budget_paise == 50000

            # Stricter session tightens veg->jain and 50000->30000
            r2 = gs.resolve_effective_restrictions(db, u1.id, session_id=s_stricter.id, now=now)
            assert r2.diet == DietType.JAIN
            assert r2.allergens == ("dairy", "peanut")
            assert r2.max_budget_paise == 30000

            # Cross-user session access rejected
            with pytest.raises(NotFoundError):
                gs.resolve_effective_restrictions(db, u2.id, session_id=s_tighten.id, now=now)

            # Expired session rejected (never silently dropped)
            with pytest.raises(ConflictError):
                gs.resolve_effective_restrictions(db, u1.id, session_id=s_expired.id, now=now)


def test_eta_calculations_normalization_and_fallback_gate() -> None:
    """ETA uses 25 km/h Haversine with 5m floor and gates city-centre fallback strictly."""
    eta = EtaService()

    # Minimum 5-minute floor when restaurant == delivery coordinates
    res_same = eta.calculate_eta(
        rest_lat=12.9716,
        rest_lng=77.5946,
        del_lat=12.9716,
        del_lng=77.5946,
        prep_minutes_list=[10, 15],
    )
    assert res_same.prep_minutes == 15
    assert res_same.travel_minutes == 5
    assert res_same.eta_minutes == 20

    # ~10 km distance at 25 km/h => ceil((d/25)*60) > 5
    res_far = eta.calculate_eta(
        rest_lat=12.9716,
        rest_lng=77.5946,
        del_lat=13.0616,
        del_lng=77.5946,
        prep_minutes_list=[12],
    )
    assert res_far.travel_minutes == 25
    assert res_far.eta_minutes == 37

    # Coordinate normalization rounds to 6 decimals and validates bounds
    norm = eta.normalize_coordinates(12.97161234, 77.59469876)
    assert (norm.lat, norm.lng) == (12.971612, 77.594699)
    with pytest.raises(ValidationDomainError):
        eta.normalize_coordinates(91.0, 77.0)

    # Interactive user without coordinates fails (no automatic fallback)
    with pytest.raises(ValidationDomainError):
        eta.resolve_delivery_coordinates(city="Bengaluru", allow_city_center_fallback=False)

    # Eval user with explicit authorization resolves city-centre coordinates
    eval_coords = eta.resolve_delivery_coordinates(
        city="Bengaluru", allow_city_center_fallback=True
    )
    assert (eval_coords.lat, eval_coords.lng) == CITY_CENTER_COORDS["bengaluru"]
