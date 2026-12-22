"""Delivery ETA calculation and coordinate normalization service."""

from __future__ import annotations

import math
from collections.abc import Sequence

from app.schemas.eta import Coordinates, EtaBreakdown
from app.services.exceptions import ValidationDomainError

COURIER_SPEED_KMH = 25.0
MIN_TRAVEL_MINUTES = 5
_EARTH_RADIUS_KM = 6371.0

# Canonical city-centre coordinates used ONLY when allow_city_center_fallback=True (eval users).
CITY_CENTER_COORDS: dict[str, tuple[float, float]] = {
    "bengaluru": (12.9716, 77.5946),
    "mumbai": (19.0760, 72.8777),
    "delhi": (28.6139, 77.2090),
    "hyderabad": (17.3850, 78.4867),
    "chennai": (13.0827, 80.2707),
    "pune": (18.5204, 73.8567),
}


class EtaService:
    """Implements the frozen ARCHITECTURE.md ETA and coordinate rules."""

    @staticmethod
    def normalize_coordinates(lat: float, lng: float) -> Coordinates:
        """Validate bounds and normalize coordinates to 6 decimal places."""
        if math.isnan(lat) or math.isnan(lng) or math.isinf(lat) or math.isinf(lng):
            raise ValidationDomainError(
                "Coordinates must be finite numbers",
                code="INVALID_COORDINATES",
            )
        if not (-90.0 <= lat <= 90.0) or not (-180.0 <= lng <= 180.0):
            raise ValidationDomainError(
                "Coordinates out of valid geographic range",
                code="INVALID_COORDINATES",
            )
        return Coordinates(lat=round(float(lat), 6), lng=round(float(lng), 6))

    def resolve_delivery_coordinates(
        self,
        *,
        lat: float | None = None,
        lng: float | None = None,
        profile_lat: float | None = None,
        profile_lng: float | None = None,
        city: str | None = None,
        allow_city_center_fallback: bool = False,
    ) -> Coordinates:
        """Resolve delivery coordinates; city-centre fallback requires explicit authorization."""
        if (lat is None) != (lng is None):
            raise ValidationDomainError(
                "Both delivery_lat and delivery_lng must be provided together",
                code="INCOMPLETE_COORDINATES",
            )
        if lat is not None and lng is not None:
            return self.normalize_coordinates(lat, lng)

        if profile_lat is not None and profile_lng is not None:
            return self.normalize_coordinates(profile_lat, profile_lng)

        if allow_city_center_fallback and city:
            key = city.strip().lower()
            if key in CITY_CENTER_COORDS:
                c_lat, c_lng = CITY_CENTER_COORDS[key]
                return self.normalize_coordinates(c_lat, c_lng)
            raise ValidationDomainError(
                f"No city-centre fallback coordinates for city {city!r}",
                code="UNKNOWN_CITY_FALLBACK",
            )

        raise ValidationDomainError(
            "Delivery coordinates are required",
            code="COORDINATES_REQUIRED",
        )

    @staticmethod
    def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
        """Compute great-circle distance in kilometers."""
        phi1 = math.radians(lat1)
        phi2 = math.radians(lat2)
        d_phi = math.radians(lat2 - lat1)
        d_lambda = math.radians(lng2 - lng1)

        a = (
            math.sin(d_phi / 2.0) ** 2
            + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
        )
        c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
        return _EARTH_RADIUS_KM * c

    def calculate_travel_minutes(
        self,
        rest_lat: float,
        rest_lng: float,
        del_lat: float,
        del_lng: float,
    ) -> int:
        """Compute travel minutes at 25 km/h with a 5-minute minimum floor."""
        distance_km = self.haversine_km(rest_lat, rest_lng, del_lat, del_lng)
        raw_minutes = math.ceil((distance_km / COURIER_SPEED_KMH) * 60.0)
        return max(MIN_TRAVEL_MINUTES, int(raw_minutes))

    def calculate_eta(
        self,
        *,
        rest_lat: float,
        rest_lng: float,
        del_lat: float,
        del_lng: float,
        prep_minutes_list: Sequence[int],
    ) -> EtaBreakdown:
        """Compute integer-minute ETA = max(prep_minutes) + travel_minutes."""
        if not prep_minutes_list:
            raise ValidationDomainError(
                "At least one dish prep_minutes value is required",
                code="EMPTY_PREP_MINUTES",
            )
        for prep in prep_minutes_list:
            if prep <= 0:
                raise ValidationDomainError(
                    "Dish prep_minutes must be positive",
                    code="INVALID_PREP_MINUTES",
                )
        prep_minutes = int(max(prep_minutes_list))
        travel_minutes = self.calculate_travel_minutes(
            rest_lat, rest_lng, del_lat, del_lng
        )
        return EtaBreakdown(
            prep_minutes=prep_minutes,
            travel_minutes=travel_minutes,
            eta_minutes=prep_minutes + travel_minutes,
        )
