"""Provider abstraction for live restaurant, menu, pricing, and availability integration.

Allows plugging in authorized restaurant POS, ONDC/Beckn, or licensed aggregator APIs
without scraping restricted endpoints or fabricating live availability/prices.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from sqlalchemy.orm import Session

from app.schemas.catalog import MenuResponse, RestaurantListResponse, RestaurantSearchParams
from app.schemas.guardrail import DishFilterParams
from app.services.catalog_service import CatalogService


@dataclass(frozen=True)
class ProviderMetadata:
    """Transparency metadata distinguishing live verified feeds from catalog data."""

    provider_id: str
    data_source: str  # "catalog" | "live_partner_api"
    is_live_verified: bool
    supports_real_time_stock: bool
    note: str


class RestaurantDataProvider(Protocol):
    """Contract implemented by both the local PostgreSQL catalog and future live partners."""

    @property
    def metadata(self) -> ProviderMetadata: ...

    def search_restaurants(
        self,
        db: Session,
        params: RestaurantSearchParams,
        *,
        user_id: UUID,
    ) -> RestaurantListResponse: ...

    def get_menu(
        self,
        db: Session,
        restaurant_id: str,
        *,
        user_id: UUID,
        filters: DishFilterParams,
    ) -> MenuResponse: ...


class LocalCatalogProvider:
    """Default provider backed by the verified PostgreSQL catalog dataset."""

    def __init__(self, catalog_service: CatalogService) -> None:
        self._catalog = catalog_service
        self._meta = ProviderMetadata(
            provider_id="postgres_catalog_v1",
            data_source="catalog",
            is_live_verified=False,
            supports_real_time_stock=False,
            note="Uses verified PostgreSQL development/seed catalog data; not a live third-party aggregator feed.",
        )

    @property
    def metadata(self) -> ProviderMetadata:
        return self._meta

    def search_restaurants(
        self,
        db: Session,
        params: RestaurantSearchParams,
        *,
        user_id: UUID,
    ) -> RestaurantListResponse:
        return self._catalog.search_restaurants(
            db,
            params,
            user_id=user_id,
            allow_city_center_fallback=False,
        )

    def get_menu(
        self,
        db: Session,
        restaurant_id: str,
        *,
        user_id: UUID,
        filters: DishFilterParams,
    ) -> MenuResponse:
        return self._catalog.get_menu(
            db,
            restaurant_id,
            user_id=user_id,
            filters=filters,
        )


def resolve_restaurant_provider(
    catalog_service: CatalogService,
    *,
    provider_name: str = "catalog",
) -> RestaurantDataProvider:
    """Factory for selecting an authorized restaurant data provider.

    External partner integrations (e.g., ONDC / authorized POS) must supply verified
    API credentials via environment variables and never scrape private endpoints.
    """
    _ = provider_name
    return LocalCatalogProvider(catalog_service)
