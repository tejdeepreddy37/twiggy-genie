"""Catalog REST endpoints for restaurant discovery and profile-safe menu retrieval."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_catalog_service, get_current_user, get_db_tx
from app.db.enums import VegType
from app.schemas.auth import AuthenticatedUser
from app.schemas.catalog import MenuResponse, RestaurantListResponse, RestaurantSearchParams
from app.schemas.guardrail import DishFilterParams
from app.services.catalog_service import CatalogService

router = APIRouter(prefix="/restaurants", tags=["catalog"])


@router.get(
    "",
    response_model=RestaurantListResponse,
    status_code=status.HTTP_200_OK,
)
def search_restaurants(
    params: Annotated[RestaurantSearchParams, Query()],
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db_tx),
    catalog_service: CatalogService = Depends(get_catalog_service),
) -> RestaurantListResponse:
    """Search restaurants with profile-safe filtering and optional max_eta."""
    return catalog_service.search_restaurants(
        db,
        params,
        user_id=current_user.user_id,
        allow_city_center_fallback=False,
    )


@router.get(
    "/{restaurant_id}/menu",
    response_model=MenuResponse,
    status_code=status.HTTP_200_OK,
)
def get_restaurant_menu(
    restaurant_id: str,
    veg_type: VegType | None = None,
    jain_friendly: bool | None = None,
    max_spice: int | None = Query(default=None, ge=0, le=5),
    exclude_allergens: list[str] = Query(default_factory=list),
    apply_profile_filters: bool = True,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db_tx),
    catalog_service: CatalogService = Depends(get_catalog_service),
) -> MenuResponse:
    """Return a restaurant and its filtered menu dishes."""
    filters = DishFilterParams(
        apply_profile_filters=apply_profile_filters,
        veg_type=veg_type,
        jain_friendly=jain_friendly,
        max_spice=max_spice,
        exclude_allergens=tuple(exclude_allergens),
    )
    return catalog_service.get_menu(
        db,
        restaurant_id,
        user_id=current_user.user_id,
        filters=filters,
    )
