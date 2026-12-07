"""GeoJSON coordinate validation, geometry verification, and distance utilities."""

from __future__ import annotations

import hashlib
import math
from collections.abc import Sequence
from typing import Any

_EARTH_RADIUS_KM = 6371.0088


class RouteGeometryError(ValueError):
    """Raised when GeoJSON geometries or coordinates are invalid."""


def validate_coordinate(latitude: float, longitude: float) -> tuple[float, float]:
    """Validate latitude [-90, 90] and longitude [-180, 180] as finite numbers."""
    if (
        isinstance(latitude, bool)
        or isinstance(longitude, bool)
        or not isinstance(latitude, (int, float))
        or not isinstance(longitude, (int, float))
    ):
        raise RouteGeometryError("Latitude and longitude must be numeric values.")

    lat = float(latitude)
    lon = float(longitude)

    if not math.isfinite(lat) or not math.isfinite(lon):
        raise RouteGeometryError("Latitude and longitude must be finite numbers.")
    if lat < -90.0 or lat > 90.0:
        raise RouteGeometryError(
            f"Latitude must be between -90 and 90 degrees, got {lat}."
        )
    if lon < -180.0 or lon > 180.0:
        raise RouteGeometryError(
            f"Longitude must be between -180 and 180 degrees, got {lon}."
        )
    return lat, lon


def validate_geojson_point_coordinates(raw_coords: Any) -> tuple[float, float]:
    """Validate a GeoJSON [longitude, latitude] pair and return (latitude, longitude)."""
    if not isinstance(raw_coords, (list, tuple)) or len(raw_coords) < 2:
        raise RouteGeometryError(
            "GeoJSON Point coordinates must contain [longitude, latitude]."
        )
    lon_raw, lat_raw = raw_coords[0], raw_coords[1]
    return validate_coordinate(lat_raw, lon_raw)


def validate_geojson_linestring(
    raw_geometry: Any,
) -> tuple[dict[str, Any], list[list[float]]]:
    """Validate a GeoJSON LineString while preserving [longitude, latitude] ordering."""
    if not isinstance(raw_geometry, dict):
        raise RouteGeometryError("Route geometry must be a GeoJSON object.")

    geom_type = raw_geometry.get("type")
    if geom_type != "LineString":
        raise RouteGeometryError(
            f"Expected GeoJSON LineString geometry, got {geom_type!r}."
        )

    raw_coords = raw_geometry.get("coordinates")
    if not isinstance(raw_coords, list) or len(raw_coords) < 2:
        raise RouteGeometryError(
            "GeoJSON LineString must contain at least two [longitude, latitude] coordinates."
        )

    validated_coords: list[list[float]] = []
    for point in raw_coords:
        if not isinstance(point, (list, tuple)) or len(point) < 2:
            raise RouteGeometryError(
                "Each GeoJSON LineString coordinate must be [longitude, latitude]."
            )
        lat, lon = validate_coordinate(point[1], point[0])
        if len(point) >= 3 and isinstance(point[2], (int, float)) and not isinstance(point[2], bool) and math.isfinite(float(point[2])):
            validated_coords.append([lon, lat, float(point[2])])
        else:
            validated_coords.append([lon, lat])

    normalized_geometry: dict[str, Any] = {
        "type": "LineString",
        "coordinates": validated_coords,
    }
    return normalized_geometry, validated_coords


def compute_geometry_signature(coordinates: Sequence[Sequence[float]]) -> str:
    """Compute a deterministic fingerprint over [longitude, latitude] coordinates."""
    if not coordinates:
        raise RouteGeometryError("Cannot compute signature for empty coordinates.")

    normalized = ";".join(
        f"{round(float(coord[0]), 5):.5f},{round(float(coord[1]), 5):.5f}"
        for coord in coordinates
    )
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def haversine_distance_km(
    lat1: float,
    lon1: float,
    lat2: float,
    lon2: float,
) -> float:
    """Calculate great-circle distance in kilometers between two coordinates."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)

    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return _EARTH_RADIUS_KM * c
