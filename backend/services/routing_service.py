"""OpenRouteService (HeiGIT) HGV truck routing service and GeoJSON normalization."""

from __future__ import annotations

import logging
import math
import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import TYPE_CHECKING, Any, Final, Literal

from django.conf import settings

from services.checkpoint_service import (
    DEFAULT_CHECKPOINT_INTERVAL_MILES,
    Checkpoint,
    CheckpointGenerationError,
    generate_route_checkpoints,
    validate_checkpoint_interval,
)

if TYPE_CHECKING:
    from services.route_analysis_service import (
        RecommendationStatus,
        RouteRecommendationOutput,
        RouteRiskSummaryOutput,
    )
    from services.weather_service import ForecastSlider, WeatherAttribution

from services.ors_client import (
    OrsAlternativeRouteLimitError,
    OrsBadResponseError,
    OrsClient,
    OrsNoRoutesError,
    OrsValidationError,
)
from services.route_geometry import (
    RouteGeometryError,
    compute_geometry_signature,
    haversine_distance_km,
    validate_coordinate,
    validate_geojson_linestring,
)

logger = logging.getLogger(__name__)

METERS_PER_MILE: Final[float] = 1609.344
TARGET_ROUTE_COUNT: Final[int] = 3
ORS_ALTERNATIVE_ROUTE_MAX_KM: Final[float] = 100.0
_COORDINATE_MATCH_EPSILON: Final[float] = 1e-6

RoutingPreference = Literal["fastest", "shortest", "recommended"]


@dataclass(frozen=True, slots=True)
class Waypoint:
    """Validated geographic coordinate with optional display label."""

    latitude: float
    longitude: float
    label: str | None = None


@dataclass(frozen=True, slots=True)
class RouteInstruction:
    """Normalized turn-by-turn navigation instruction from ORS segments."""

    instruction: str
    distance_meters: float
    duration_seconds: float
    name: str
    step_type: int | None
    way_points: list[int]


@dataclass(frozen=True, slots=True)
class RouteSegmentSummary:
    """Normalized ORS route segment metrics."""

    segment_index: int
    distance_meters: float
    distance_miles: float
    duration_seconds: float
    duration_minutes: float
    step_count: int


@dataclass(frozen=True, slots=True)
class NormalizedRoute:
    """Normalized internal truck route derived from an ORS GeoJSON feature."""

    route_id: str
    route_name: str
    routing_preference: RoutingPreference
    total_distance_meters: float
    total_distance_miles: float
    total_duration_seconds: float
    total_duration_minutes: float
    geometry: dict[str, Any]
    coordinates: list[list[float]]
    segments: list[RouteSegmentSummary]
    instructions: list[RouteInstruction]
    departure_time: str
    is_traffic_aware: bool
    checkpoints: list[Checkpoint] = field(default_factory=list)
    risk_summary: RouteRiskSummaryOutput | None = None
    recommendation_status: RecommendationStatus | None = None
    recommendation_rank: int | None = None


@dataclass(frozen=True, slots=True)
class RouteGenerationResult:
    """Top-level response containing distinct HGV routes and non-fatal warnings."""

    status: str
    route_count: int
    routes: list[NormalizedRoute]
    warnings: list[str]
    checkpoint_interval_miles: int = DEFAULT_CHECKPOINT_INTERVAL_MILES
    cargo_weight_lb: float | None = None
    recommendation: RouteRecommendationOutput | None = None
    forecast_slider: ForecastSlider | None = None
    weather_attribution: WeatherAttribution | None = None


def parse_rfc3339_departure_time(departure_time: datetime | str) -> str:
    """Validate an RFC3339 timestamp with explicit timezone offset."""
    if isinstance(departure_time, str):
        raw = departure_time.strip()
        if not raw:
            raise OrsValidationError("departure_time is required.")
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError as exc:
            raise OrsValidationError(
                "departure_time must be a valid RFC3339 timestamp with timezone (e.g. 2026-12-10T08:00:00-06:00)."
            ) from exc
    elif isinstance(departure_time, datetime):
        parsed = departure_time
    else:
        raise OrsValidationError("departure_time must be an ISO-8601/RFC3339 datetime.")

    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise OrsValidationError(
            "departure_time must include explicit timezone information (naive timestamps are not allowed)."
        )

    return parsed.isoformat()


def _validate_waypoints(origin: Waypoint, destination: Waypoint) -> tuple[Waypoint, Waypoint]:
    try:
        o_lat, o_lon = validate_coordinate(origin.latitude, origin.longitude)
        d_lat, d_lon = validate_coordinate(destination.latitude, destination.longitude)
    except RouteGeometryError as exc:
        raise OrsValidationError(str(exc)) from exc

    if (
        abs(o_lat - d_lat) < _COORDINATE_MATCH_EPSILON
        and abs(o_lon - d_lon) < _COORDINATE_MATCH_EPSILON
    ):
        raise OrsValidationError(
            "Origin and destination coordinates cannot be identical."
        )

    return (
        Waypoint(latitude=o_lat, longitude=o_lon, label=origin.label),
        Waypoint(latitude=d_lat, longitude=d_lon, label=destination.label),
    )


def _build_ors_directions_body(
    *,
    origin: Waypoint,
    destination: Waypoint,
    preference: RoutingPreference,
    include_alternatives: bool,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "coordinates": [
            [origin.longitude, origin.latitude],
            [destination.longitude, destination.latitude],
        ],
        "preference": preference,
        "instructions": True,
        "geometry": True,
        "options": {
            "vehicle_type": "hgv",
        },
    }
    if include_alternatives:
        body["alternative_routes"] = {
            "target_count": 2,
            "share_factor": 0.6,
            "weight_factor": 1.4,
        }
    return body


def _parse_numeric_metric(value: Any, field_name: str, request_id: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        raise OrsBadResponseError(
            f"OpenRouteService route feature has invalid {field_name}.",
            request_id=request_id,
        )
    return float(value)


def _extract_segments_and_instructions(
    raw_segments: Any,
    request_id: str,
) -> tuple[list[RouteSegmentSummary], list[RouteInstruction], float, float]:
    if raw_segments is None:
        return [], [], 0.0, 0.0
    if not isinstance(raw_segments, list):
        raise OrsBadResponseError(
            "OpenRouteService route 'segments' must be a list.",
            request_id=request_id,
        )

    segments: list[RouteSegmentSummary] = []
    instructions: list[RouteInstruction] = []
    summed_distance = 0.0
    summed_duration = 0.0

    for idx, raw_seg in enumerate(raw_segments, start=1):
        if not isinstance(raw_seg, dict):
            raise OrsBadResponseError(
                "OpenRouteService segment entry has invalid structure.",
                request_id=request_id,
            )
        seg_dist = _parse_numeric_metric(raw_seg.get("distance"), "segment distance", request_id)
        seg_dur = _parse_numeric_metric(raw_seg.get("duration"), "segment duration", request_id)
        summed_distance += seg_dist
        summed_duration += seg_dur

        raw_steps = raw_seg.get("steps")
        step_count = 0
        if isinstance(raw_steps, list):
            step_count = len(raw_steps)
            for raw_step in raw_steps:
                if not isinstance(raw_step, dict):
                    continue
                step_dist = raw_step.get("distance", 0.0)
                step_dur = raw_step.get("duration", 0.0)
                if isinstance(step_dist, bool) or not isinstance(step_dist, (int, float)):
                    step_dist = 0.0
                if isinstance(step_dur, bool) or not isinstance(step_dur, (int, float)):
                    step_dur = 0.0

                raw_wp = raw_step.get("way_points")
                way_points = (
                    [int(pt) for pt in raw_wp if isinstance(pt, int) and not isinstance(pt, bool)]
                    if isinstance(raw_wp, list)
                    else []
                )
                raw_type = raw_step.get("type")
                step_type = (
                    int(raw_type)
                    if isinstance(raw_type, int) and not isinstance(raw_type, bool)
                    else None
                )
                instructions.append(
                    RouteInstruction(
                        instruction=str(raw_step.get("instruction") or "").strip(),
                        distance_meters=float(step_dist),
                        duration_seconds=float(step_dur),
                        name=str(raw_step.get("name") or "").strip(),
                        step_type=step_type,
                        way_points=way_points,
                    )
                )

        segments.append(
            RouteSegmentSummary(
                segment_index=idx,
                distance_meters=seg_dist,
                distance_miles=seg_dist / METERS_PER_MILE,
                duration_seconds=seg_dur,
                duration_minutes=seg_dur / 60.0,
                step_count=step_count,
            )
        )

    return segments, instructions, summed_distance, summed_duration


def _normalize_ors_feature(
    feature: Any,
    *,
    preference: RoutingPreference,
    index: int,
    departure_time: str,
    request_id: str,
) -> NormalizedRoute:
    if not isinstance(feature, dict) or feature.get("type") != "Feature":
        raise OrsBadResponseError(
            "OpenRouteService response contains an invalid GeoJSON Feature.",
            request_id=request_id,
        )

    try:
        geometry, coordinates = validate_geojson_linestring(feature.get("geometry"))
    except RouteGeometryError as exc:
        raise OrsBadResponseError(
            f"OpenRouteService route feature has invalid or missing geometry: {exc}",
            request_id=request_id,
        ) from exc

    properties = feature.get("properties")
    if not isinstance(properties, dict):
        raise OrsBadResponseError(
            "OpenRouteService route feature is missing 'properties'.",
            request_id=request_id,
        )

    segments, instructions, seg_dist_sum, seg_dur_sum = _extract_segments_and_instructions(
        properties.get("segments"),
        request_id=request_id,
    )

    summary = properties.get("summary")
    if isinstance(summary, dict):
        total_distance_meters = _parse_numeric_metric(
            summary.get("distance"), "summary distance", request_id
        )
        total_duration_seconds = _parse_numeric_metric(
            summary.get("duration"), "summary duration", request_id
        )
    elif segments:
        total_distance_meters = seg_dist_sum
        total_duration_seconds = seg_dur_sum
    else:
        raise OrsBadResponseError(
            "OpenRouteService route feature is missing 'summary' metrics.",
            request_id=request_id,
        )

    raw_id = feature.get("id") or properties.get("id")
    route_id = (
        str(raw_id).strip()
        if isinstance(raw_id, (str, int)) and str(raw_id).strip()
        else f"hgv-{preference}-{index}"
    )

    route_name = (
        f"{preference.capitalize()} HGV Route"
        if index == 1
        else f"{preference.capitalize()} HGV Route (Alternative {index - 1})"
    )

    return NormalizedRoute(
        route_id=route_id,
        route_name=route_name,
        routing_preference=preference,
        total_distance_meters=total_distance_meters,
        total_distance_miles=total_distance_meters / METERS_PER_MILE,
        total_duration_seconds=total_duration_seconds,
        total_duration_minutes=total_duration_seconds / 60.0,
        geometry=geometry,
        coordinates=coordinates,
        segments=segments,
        instructions=instructions,
        departure_time=departure_time,
        is_traffic_aware=False,
    )


def _parse_geojson_routes(
    payload: dict[str, Any],
    *,
    preference: RoutingPreference,
    departure_time: str,
    request_id: str,
) -> list[NormalizedRoute]:
    if payload.get("type") != "FeatureCollection":
        raise OrsBadResponseError(
            "OpenRouteService directions response must be a GeoJSON FeatureCollection.",
            request_id=request_id,
        )

    features = payload.get("features")
    if not isinstance(features, list):
        raise OrsBadResponseError(
            "OpenRouteService directions response is missing 'features' list.",
            request_id=request_id,
        )

    return [
        _normalize_ors_feature(
            feature,
            preference=preference,
            index=idx,
            departure_time=departure_time,
            request_id=request_id,
        )
        for idx, feature in enumerate(features, start=1)
    ]


def _add_distinct_routes(
    candidates: list[NormalizedRoute],
    distinct_routes: list[NormalizedRoute],
    seen_signatures: set[str],
) -> None:
    for route in candidates:
        signature = compute_geometry_signature(route.coordinates)
        if signature not in seen_signatures:
            seen_signatures.add(signature)
            distinct_routes.append(route)
            if len(distinct_routes) == TARGET_ROUTE_COUNT:
                break


def _validate_optional_cargo_weight(cargo_weight_lb: float | None) -> float | None:
    if cargo_weight_lb is None:
        return None
    if isinstance(cargo_weight_lb, bool) or not isinstance(cargo_weight_lb, (int, float)):
        raise OrsValidationError("cargo_weight_lb must be a finite non-negative number.")
    weight = float(cargo_weight_lb)
    if not math.isfinite(weight) or weight < 0.0:
        raise OrsValidationError("cargo_weight_lb must be a finite non-negative number.")
    return weight


def generate_truck_routes(
    origin: Waypoint,
    destination: Waypoint,
    departure_time: datetime | str,
    *,
    checkpoint_interval_miles: int = DEFAULT_CHECKPOINT_INTERVAL_MILES,
    cargo_weight_lb: float | None = None,
    client: OrsClient | None = None,
    request_id: str | None = None,
) -> RouteGenerationResult:
    """Generate up to three distinct HGV routes with checkpoints from OpenRouteService."""
    req_id = request_id or uuid.uuid4().hex[:12]
    validated_origin, validated_destination = _validate_waypoints(origin, destination)
    departure_rfc3339 = parse_rfc3339_departure_time(departure_time)

    try:
        validated_interval = validate_checkpoint_interval(checkpoint_interval_miles)
    except CheckpointGenerationError as exc:
        raise OrsValidationError(str(exc), request_id=req_id) from exc

    validated_cargo_weight = _validate_optional_cargo_weight(cargo_weight_lb)

    ors_client = client or OrsClient()
    base_url = getattr(settings, "ORS_BASE_URL", "https://api.heigit.org").rstrip("/")
    directions_url = f"{base_url}/openrouteservice/v2/directions/driving-hgv/geojson"

    straight_line_km = haversine_distance_km(
        validated_origin.latitude,
        validated_origin.longitude,
        validated_destination.latitude,
        validated_destination.longitude,
    )

    distinct_routes: list[NormalizedRoute] = []
    seen_signatures: set[str] = set()
    warnings: list[str] = []
    attempted_preferences: set[RoutingPreference] = set()

    if straight_line_km <= ORS_ALTERNATIVE_ROUTE_MAX_KM:
        try:
            alt_payload = ors_client.post_json(
                directions_url,
                json_body=_build_ors_directions_body(
                    origin=validated_origin,
                    destination=validated_destination,
                    preference="fastest",
                    include_alternatives=True,
                ),
                request_id=req_id,
            )
            attempted_preferences.add("fastest")
            alt_routes = _parse_geojson_routes(
                alt_payload,
                preference="fastest",
                departure_time=departure_rfc3339,
                request_id=req_id,
            )
            _add_distinct_routes(alt_routes, distinct_routes, seen_signatures)
        except OrsAlternativeRouteLimitError:
            logger.info(
                "[request_id=%s] Road route exceeded 100 km ORS alternative-route restriction; falling back to fastest/shortest/recommended.",
                req_id,
            )
            warnings.append(
                "Route exceeded OpenRouteService's 100 km alternative-route restriction; queried fastest, shortest, and recommended HGV preferences instead."
            )
    else:
        logger.info(
            "[request_id=%s] Straight-line distance %.1f km > 100 km; querying fastest, shortest, and recommended HGV preferences.",
            req_id,
            straight_line_km,
        )

    fallback_preferences: tuple[RoutingPreference, ...] = (
        "fastest",
        "shortest",
        "recommended",
    )
    for pref in fallback_preferences:
        if len(distinct_routes) >= TARGET_ROUTE_COUNT:
            break
        if pref in attempted_preferences:
            continue

        try:
            payload = ors_client.post_json(
                directions_url,
                json_body=_build_ors_directions_body(
                    origin=validated_origin,
                    destination=validated_destination,
                    preference=pref,
                    include_alternatives=False,
                ),
                request_id=req_id,
            )
            attempted_preferences.add(pref)
            parsed_routes = _parse_geojson_routes(
                payload,
                preference=pref,
                departure_time=departure_rfc3339,
                request_id=req_id,
            )
            _add_distinct_routes(parsed_routes, distinct_routes, seen_signatures)
        except OrsNoRoutesError:
            attempted_preferences.add(pref)
            logger.info(
                "[request_id=%s] ORS returned no routes for preference=%s.",
                req_id,
                pref,
            )

    if not distinct_routes:
        raise OrsNoRoutesError(
            "OpenRouteService could not find any drivable HGV truck routes between the specified origin and destination.",
            request_id=req_id,
        )

    if len(distinct_routes) < TARGET_ROUTE_COUNT:
        warnings.append(
            f"OpenRouteService returned {len(distinct_routes)} distinct HGV truck route(s) "
            f"instead of {TARGET_ROUTE_COUNT}; no synthetic or duplicate routes were fabricated."
        )

    routes_with_checkpoints: list[NormalizedRoute] = []
    for route in distinct_routes:
        try:
            checkpoints = generate_route_checkpoints(
                route,
                checkpoint_interval_miles=validated_interval,
                departure_time=departure_rfc3339,
            )
        except CheckpointGenerationError as exc:
            raise OrsBadResponseError(
                f"Unable to generate checkpoints for route '{route.route_id}': {exc}",
                request_id=req_id,
            ) from exc
        routes_with_checkpoints.append(replace(route, checkpoints=checkpoints))

    return RouteGenerationResult(
        status="success",
        route_count=len(routes_with_checkpoints),
        routes=routes_with_checkpoints,
        warnings=warnings,
        checkpoint_interval_miles=validated_interval,
        cargo_weight_lb=validated_cargo_weight,
    )
