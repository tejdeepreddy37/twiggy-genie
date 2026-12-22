"""Pydantic v2 schemas for delivery coordinates and ETA calculation."""

from pydantic import BaseModel, ConfigDict, Field


class Coordinates(BaseModel):
    """Normalized geographic coordinates."""

    model_config = ConfigDict(frozen=True)

    lat: float = Field(ge=-90.0, le=90.0)
    lng: float = Field(ge=-180.0, le=180.0)


class EtaBreakdown(BaseModel):
    """Integer-minute ETA breakdown matching ARCHITECTURE.md."""

    model_config = ConfigDict(frozen=True)

    prep_minutes: int = Field(ge=1)
    travel_minutes: int = Field(ge=5)
    eta_minutes: int = Field(ge=6)
