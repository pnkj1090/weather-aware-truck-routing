"""HeiGIT Pelias geocoding & autocomplete service."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from django.conf import settings

from services.ors_client import (
    OrsBadResponseError,
    OrsClient,
    OrsValidationError,
)
from services.route_geometry import (
    RouteGeometryError,
    validate_geojson_point_coordinates,
)

MIN_AUTOCOMPLETE_QUERY_LENGTH = 2
MAX_AUTOCOMPLETE_QUERY_LENGTH = 200
MAX_AUTOCOMPLETE_LIMIT = 5

_PELIAS_ADDRESS_KEYS = (
    "name",
    "country",
    "country_a",
    "region",
    "region_a",
    "county",
    "locality",
    "borough",
    "neighbourhood",
    "street",
    "housenumber",
    "postalcode",
)


@dataclass(frozen=True, slots=True)
class LocationSuggestion:
    """Normalized Pelias location suggestion with ready-to-route coordinates."""

    location_id: str
    label: str
    latitude: float
    longitude: float
    layer: str
    address: dict[str, str]


def _extract_pelias_address(properties: dict[str, Any]) -> dict[str, str]:
    details: dict[str, str] = {}
    for key in _PELIAS_ADDRESS_KEYS:
        value = properties.get(key)
        if isinstance(value, str) and value.strip():
            details[key] = value.strip()
    return details


def autocomplete_locations(
    query: str,
    limit: int = MAX_AUTOCOMPLETE_LIMIT,
    *,
    client: OrsClient | None = None,
    request_id: str | None = None,
) -> list[LocationSuggestion]:
    """Query HeiGIT Pelias autocomplete and return normalized coordinates and labels."""
    req_id = request_id or uuid.uuid4().hex[:12]

    if not isinstance(query, str):
        raise OrsValidationError("Query parameter 'q' must be a string.", request_id=req_id)

    cleaned_query = query.strip()
    if len(cleaned_query) < MIN_AUTOCOMPLETE_QUERY_LENGTH:
        raise OrsValidationError(
            f"Query parameter 'q' must be at least {MIN_AUTOCOMPLETE_QUERY_LENGTH} characters long.",
            request_id=req_id,
        )
    if len(cleaned_query) > MAX_AUTOCOMPLETE_QUERY_LENGTH:
        raise OrsValidationError(
            f"Query parameter 'q' cannot exceed {MAX_AUTOCOMPLETE_QUERY_LENGTH} characters.",
            request_id=req_id,
        )

    if (
        isinstance(limit, bool)
        or not isinstance(limit, int)
        or limit < 1
        or limit > MAX_AUTOCOMPLETE_LIMIT
    ):
        raise OrsValidationError(
            f"Parameter 'limit' must be an integer between 1 and {MAX_AUTOCOMPLETE_LIMIT}.",
            request_id=req_id,
        )

    ors_client = client or OrsClient()
    base_url = getattr(settings, "ORS_BASE_URL", "https://api.heigit.org").rstrip("/")

    payload = ors_client.get_json(
        f"{base_url}/pelias/v1/autocomplete",
        params={
            "text": cleaned_query,
            "size": limit,
        },
        request_id=req_id,
    )

    features = payload.get("features")
    if features is None:
        return []
    if not isinstance(features, list):
        raise OrsBadResponseError(
            "Pelias autocomplete response returned invalid 'features' structure.",
            request_id=req_id,
        )

    suggestions: list[LocationSuggestion] = []
    for feature in features[:limit]:
        if not isinstance(feature, dict):
            raise OrsBadResponseError(
                "Pelias autocomplete feature entry has invalid structure.",
                request_id=req_id,
            )

        geometry = feature.get("geometry")
        if not isinstance(geometry, dict) or geometry.get("type") != "Point":
            raise OrsBadResponseError(
                "Pelias autocomplete feature is missing valid GeoJSON Point geometry.",
                request_id=req_id,
            )

        try:
            latitude, longitude = validate_geojson_point_coordinates(
                geometry.get("coordinates")
            )
        except RouteGeometryError as exc:
            raise OrsBadResponseError(
                f"Pelias autocomplete feature has invalid or missing coordinates: {exc}",
                request_id=req_id,
            ) from exc

        properties = feature.get("properties")
        if not isinstance(properties, dict):
            raise OrsBadResponseError(
                "Pelias autocomplete feature is missing properties metadata.",
                request_id=req_id,
            )

        raw_id = properties.get("gid") or properties.get("id")
        raw_label = properties.get("label") or properties.get("name")
        if not isinstance(raw_id, str) or not raw_id.strip():
            raise OrsBadResponseError(
                "Pelias autocomplete feature is missing a location identifier.",
                request_id=req_id,
            )
        if not isinstance(raw_label, str) or not raw_label.strip():
            raise OrsBadResponseError(
                "Pelias autocomplete feature is missing a display label.",
                request_id=req_id,
            )

        layer = str(properties.get("layer") or "unknown").strip()
        address = _extract_pelias_address(properties)

        suggestions.append(
            LocationSuggestion(
                location_id=raw_id.strip(),
                label=raw_label.strip(),
                latitude=latitude,
                longitude=longitude,
                layer=layer,
                address=address,
            )
        )

    return suggestions
