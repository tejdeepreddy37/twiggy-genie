"""Restaurant discovery and profile-safe menu retrieval service."""

from __future__ import annotations

import re
import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db.enums import VegType
from app.db.models import Dish, Restaurant, UserProfile
from app.schemas.catalog import (
    DishOut,
    MenuResponse,
    RestaurantListResponse,
    RestaurantSearchParams,
    RestaurantSummary,
)
from app.schemas.guardrail import DishFilterParams
from app.services.eta_service import EtaService
from app.services.exceptions import (
    MalformedDishDataError,
    NotFoundError,
    ValidationDomainError,
)
from app.services.guardrail_service import GuardrailService

_UNTRUSTED_TAG_RE = re.compile(
    r"</?\s*untrusted_restaurant_data\b[^>]*>",
    re.IGNORECASE,
)


class CatalogService:
    """Queries restaurants and menus while enforcing server-side guardrails."""

    def __init__(
        self,
        guardrail_service: GuardrailService | None = None,
        eta_service: EtaService | None = None,
    ) -> None:
        self._guardrails = guardrail_service or GuardrailService()
        self._eta = eta_service or EtaService()

    @staticmethod
    def frame_untrusted_description(description: str) -> str:
        """Sanitize delimiter variants and wrap untrusted description in explicit tags."""
        stripped = _UNTRUSTED_TAG_RE.sub("", description)
        sanitized = stripped.replace("<", "&lt;").replace(">", "&gt;")
        return f"<untrusted_restaurant_data>{sanitized}</untrusted_restaurant_data>"

    @staticmethod
    def _escape_like(value: str) -> str:
        """Escape LIKE/ILIKE wildcard characters (%, _, \\) for literal matching."""
        return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")

    def search_restaurants(
        self,
        db: Session,
        params: RestaurantSearchParams,
        *,
        user_id: uuid.UUID | None = None,
        session_id: uuid.UUID | None = None,
        dish_filters: DishFilterParams | None = None,
        allow_city_center_fallback: bool = False,
    ) -> RestaurantListResponse:
        """Search restaurants with optional best-case eligible-dish max_eta filtering.

        Best-case discovery semantics:
        - Unlike cart ETA (which uses max(prep_minutes) of selected cart dishes),
          restaurant discovery before dish selection computes ``min_eta_minutes``
          from the fastest dish *eligible* under the user's effective restrictions
          (and any tightening ``dish_filters``) plus ``travel_minutes`` (25 km/h, 5m floor).
        - Restaurants with zero eligible dishes never qualify for ``max_eta``.
        """
        stmt = select(Restaurant)

        if params.city:
            stmt = stmt.where(func.lower(Restaurant.city) == params.city.strip().lower())
        if params.cuisine:
            stmt = stmt.where(
                func.lower(Restaurant.cuisine) == params.cuisine.strip().lower()
            )
        if params.query is not None:
            query_text = params.query.strip()
            if query_text:
                pattern = f"%{self._escape_like(query_text)}%"
                stmt = stmt.where(
                    or_(
                        Restaurant.name.ilike(pattern, escape="\\"),
                        Restaurant.cuisine.ilike(pattern, escape="\\"),
                    )
                )
        if params.is_open is not None:
            stmt = stmt.where(Restaurant.is_open.is_(params.is_open))
        if params.price_band is not None:
            stmt = stmt.where(Restaurant.price_band == params.price_band)

        stmt = stmt.order_by(Restaurant.rating.desc(), Restaurant.id.asc())
        restaurants = list(db.scalars(stmt).all())

        delivery_coords = None
        if (
            params.max_eta is not None
            or params.delivery_lat is not None
            or params.delivery_lng is not None
        ):
            profile_lat: float | None = None
            profile_lng: float | None = None
            profile_city: str | None = None
            if user_id is not None:
                profile = db.scalar(
                    select(UserProfile).where(UserProfile.user_id == user_id)
                )
                if profile is not None:
                    profile_lat = profile.default_lat
                    profile_lng = profile.default_lng
                    profile_city = profile.default_city

            delivery_coords = self._eta.resolve_delivery_coordinates(
                lat=params.delivery_lat,
                lng=params.delivery_lng,
                profile_lat=profile_lat,
                profile_lng=profile_lng,
                city=profile_city,
                allow_city_center_fallback=allow_city_center_fallback,
            )

        min_prep_map: dict[str, int] = {}
        if delivery_coords is not None and restaurants:
            effective_filters = dish_filters or DishFilterParams()
            restrictions = None
            if effective_filters.apply_profile_filters:
                if user_id is None:
                    raise ValidationDomainError(
                        "Authenticated user_id is required when apply_profile_filters is enabled",
                        code="USER_ID_REQUIRED",
                    )
                restrictions = self._guardrails.resolve_effective_restrictions(
                    db, user_id, session_id=session_id
                )

            r_ids = [r.id for r in restaurants]
            candidate_dishes = list(
                db.scalars(select(Dish).where(Dish.restaurant_id.in_(r_ids))).all()
            )
            for dish in candidate_dishes:
                try:
                    eligible = (
                        self._guardrails.is_dish_allowed(dish, restrictions, effective_filters)
                        if restrictions is not None
                        else self._matches_request_only_filters(dish, effective_filters)
                    )
                except MalformedDishDataError:
                    continue
                if not eligible:
                    continue
                prev = min_prep_map.get(dish.restaurant_id)
                if prev is None or dish.prep_minutes < prev:
                    min_prep_map[dish.restaurant_id] = dish.prep_minutes

        summaries: list[RestaurantSummary] = []
        for restaurant in restaurants:
            travel_minutes: int | None = None
            min_eta_minutes: int | None = None
            if delivery_coords is not None:
                travel_minutes = self._eta.calculate_travel_minutes(
                    restaurant.lat,
                    restaurant.lng,
                    delivery_coords.lat,
                    delivery_coords.lng,
                )
                min_prep = min_prep_map.get(restaurant.id)
                if min_prep is not None:
                    min_eta_minutes = min_prep + travel_minutes
                    if params.max_eta is not None and min_eta_minutes > params.max_eta:
                        continue
                elif params.max_eta is not None:
                    continue

            summary = RestaurantSummary.model_validate(restaurant)
            summary.estimated_travel_minutes = travel_minutes
            summary.min_eta_minutes = min_eta_minutes
            summaries.append(summary)

        total = len(summaries)
        paged = summaries[params.offset : params.offset + params.limit]
        return RestaurantListResponse(items=paged, total=total)

    def get_menu(
        self,
        db: Session,
        restaurant_id: str,
        *,
        user_id: uuid.UUID | None = None,
        session_id: uuid.UUID | None = None,
        filters: DishFilterParams | None = None,
    ) -> MenuResponse:
        """Retrieve a restaurant and its menu, applying tightening-only profile/session filters."""
        restaurant = db.scalar(
            select(Restaurant).where(Restaurant.id == restaurant_id)
        )
        if restaurant is None:
            raise NotFoundError(
                f"Restaurant {restaurant_id!r} not found",
                code="RESTAURANT_NOT_FOUND",
            )

        dishes = list(
            db.scalars(
                select(Dish)
                .where(Dish.restaurant_id == restaurant_id)
                .order_by(Dish.id.asc())
            ).all()
        )

        effective_filters = filters or DishFilterParams()
        filtered: list[Dish] = []
        if effective_filters.apply_profile_filters:
            if user_id is None:
                raise ValidationDomainError(
                    "Authenticated user_id is required when apply_profile_filters is enabled",
                    code="USER_ID_REQUIRED",
                )
            restrictions = self._guardrails.resolve_effective_restrictions(
                db, user_id, session_id=session_id
            )
            for dish in dishes:
                try:
                    if self._guardrails.is_dish_allowed(dish, restrictions, effective_filters):
                        filtered.append(dish)
                except MalformedDishDataError:
                    continue
        else:
            for dish in dishes:
                try:
                    if self._matches_request_only_filters(dish, effective_filters):
                        filtered.append(dish)
                except MalformedDishDataError:
                    continue

        return MenuResponse(
            restaurant=RestaurantSummary.model_validate(restaurant),
            dishes=[DishOut.model_validate(d) for d in filtered],
        )

    def _matches_request_only_filters(
        self,
        dish: Dish,
        filters: DishFilterParams,
    ) -> bool:
        try:
            VegType(dish.veg_type)
        except ValueError as exc:
            raise MalformedDishDataError(
                f"Invalid dish veg_type value: {dish.veg_type!r}",
                code="INVALID_VEG_TYPE",
            ) from exc
        if not isinstance(dish.jain_friendly, bool):
            raise MalformedDishDataError(
                f"Invalid dish jain_friendly value: {dish.jain_friendly!r}",
                code="INVALID_JAIN_FLAG",
            )
        dish_allergens = set(self._guardrails.validate_dish_allergens(dish.allergens))
        if filters.exclude_allergens:
            excluded = self._guardrails.validate_allergens(filters.exclude_allergens)
            if not dish_allergens.isdisjoint(excluded):
                return False
        if filters.veg_type is not None and dish.veg_type != filters.veg_type.value:
            return False
        if filters.jain_friendly is True and (
            dish.veg_type != VegType.VEG.value or dish.jain_friendly is not True
        ):
            return False
        if filters.jain_friendly is False and dish.jain_friendly is True:
            return False
        if filters.max_spice is not None and dish.spice_level > filters.max_spice:
            return False
        return True
