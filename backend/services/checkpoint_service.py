"""Route checkpoint generation and ETA interpolation engine.

Generates evenly spaced geographical checkpoints along normalized GeoJSON
truck routes using Haversine distances, spherical linear interpolation (SLERP),
authoritative ORS distance reconciliation, and step-based or proportional ETA
calculation with timezone-aware UTC arithmetic.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Final, Literal

from services.route_geometry import RouteGeometryError, validate_coordinate

if TYPE_CHECKING:
    from services.route_analysis_service import CheckpointRiskAssessment
    from services.routing_service import NormalizedRoute, RouteInstruction
    from services.weather_service import WeatherObservation

ALLOWED_CHECKPOINT_INTERVALS: Final[tuple[int, ...]] = (10, 25, 50)
DEFAULT_CHECKPOINT_INTERVAL_MILES: Final[int] = 25
METERS_PER_MILE: Final[float] = 1609.344
_EARTH_RADIUS_METERS: Final[float] = 6_371_008.8
_INTERVAL_EPSILON_MILES: Final[float] = 1e-6
_STEP_CONSISTENCY_MIN_RATIO: Final[float] = 0.85
_STEP_CONSISTENCY_MAX_RATIO: Final[float] = 1.15

EtaMethod = Literal["step_interpolated", "proportional_distance_fallback"]


class CheckpointGenerationError(ValueError):
    """Raised when route geometry, intervals, or timing inputs are invalid."""


@dataclass(frozen=True, slots=True)
class Checkpoint:
    """Single geographical checkpoint along a truck route with segment and ETA data."""

    checkpoint_id: str
    sequence_number: int
    latitude: float
    longitude: float
    distance_from_origin_miles: float
    segment_distance_miles: float
    cumulative_duration_seconds: float
    estimated_arrival_time: str
    eta_method: EtaMethod
    weather_at_eta: WeatherObservation | None = None
    risk_assessment: CheckpointRiskAssessment | None = None


def validate_checkpoint_interval(interval_miles: int) -> int:
    """Validate that the requested checkpoint interval is one of 10, 25, or 50 miles."""
    if isinstance(interval_miles, bool) or not isinstance(interval_miles, int):
        raise CheckpointGenerationError(
            "checkpoint_interval_miles must be an integer (10, 25, or 50)."
        )
    if interval_miles not in ALLOWED_CHECKPOINT_INTERVALS:
        raise CheckpointGenerationError(
            f"checkpoint_interval_miles must be one of {ALLOWED_CHECKPOINT_INTERVALS}, got {interval_miles}."
        )
    return interval_miles


def parse_departure_utc(departure_time: datetime | str) -> datetime:
    """Parse a timezone-aware departure timestamp and convert it to UTC."""
    if isinstance(departure_time, str):
        raw = departure_time.strip()
        if not raw:
            raise CheckpointGenerationError("departure_time is required.")
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError as exc:
            raise CheckpointGenerationError(
                "departure_time must be a valid ISO-8601/RFC3339 timestamp with timezone."
            ) from exc
    elif isinstance(departure_time, datetime):
        parsed = departure_time
    else:
        raise CheckpointGenerationError(
            "departure_time must be a timezone-aware datetime or ISO-8601 string."
        )

    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise CheckpointGenerationError(
            "departure_time must include explicit timezone information (naive timestamps are rejected)."
        )

    return parsed.astimezone(timezone.utc)


def _haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Compute great-circle Haversine distance in meters between two WGS84 points."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)

    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return _EARTH_RADIUS_METERS * c


def _spherical_interpolate(
    lat1: float,
    lon1: float,
    lat2: float,
    lon2: float,
    fraction: float,
) -> tuple[float, float]:
    """Interpolate a point along the great-circle arc between two coordinates."""
    if fraction <= 0.0:
        return lat1, lon1
    if fraction >= 1.0:
        return lat2, lon2

    phi1 = math.radians(lat1)
    lam1 = math.radians(lon1)
    phi2 = math.radians(lat2)
    lam2 = math.radians(lon2)

    d_phi = phi2 - phi1
    d_lam = lam2 - lam1
    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lam / 2.0) ** 2
    )
    delta = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))

    if delta < 1e-12:
        return lat1, lon1

    sin_delta = math.sin(delta)
    weight_a = math.sin((1.0 - fraction) * delta) / sin_delta
    weight_b = math.sin(fraction * delta) / sin_delta

    x = weight_a * math.cos(phi1) * math.cos(lam1) + weight_b * math.cos(phi2) * math.cos(lam2)
    y = weight_a * math.cos(phi1) * math.sin(lam1) + weight_b * math.cos(phi2) * math.sin(lam2)
    z = weight_a * math.sin(phi1) + weight_b * math.sin(phi2)

    lat_rad = math.atan2(z, math.sqrt(x * x + y * y))
    lon_rad = math.atan2(y, x)
    return math.degrees(lat_rad), math.degrees(lon_rad)


def _extract_deduped_geometry_profile(
    coordinates: list[list[float]],
) -> tuple[list[tuple[float, float]], list[float]]:
    """Validate [lon, lat] coordinates, skip duplicate consecutive vertices, and build cumulative meters."""
    if not isinstance(coordinates, list) or len(coordinates) < 2:
        raise CheckpointGenerationError(
            "Route geometry must contain at least two [longitude, latitude] coordinates."
        )

    cleaned_points: list[tuple[float, float]] = []
    cumulative_meters: list[float] = []

    for idx, raw_coord in enumerate(coordinates):
        if not isinstance(raw_coord, (list, tuple)) or len(raw_coord) < 2:
            raise CheckpointGenerationError(
                f"Route coordinate at index {idx} must be [longitude, latitude]."
            )
        try:
            lat, lon = validate_coordinate(raw_coord[1], raw_coord[0])
        except RouteGeometryError as exc:
            raise CheckpointGenerationError(
                f"Invalid route coordinate at index {idx}: {exc}"
            ) from exc

        if not cleaned_points:
            cleaned_points.append((lat, lon))
            cumulative_meters.append(0.0)
            continue

        prev_lat, prev_lon = cleaned_points[-1]
        if lat == prev_lat and lon == prev_lon:
            continue

        step_m = _haversine_meters(prev_lat, prev_lon, lat, lon)
        if step_m == 0.0:
            continue

        cleaned_points.append((lat, lon))
        cumulative_meters.append(cumulative_meters[-1] + step_m)

    if len(cleaned_points) < 2 or cumulative_meters[-1] <= 0.0:
        raise CheckpointGenerationError(
            "Route geometry has zero length after removing duplicate coordinates."
        )

    return cleaned_points, cumulative_meters


def _locate_coordinate_at_fraction(
    points: list[tuple[float, float]],
    cumulative_meters: list[float],
    fraction: float,
) -> tuple[float, float]:
    """Find the spherically interpolated (lat, lon) at a normalized route fraction in [0, 1]."""
    if fraction <= 0.0:
        return points[0]
    if fraction >= 1.0:
        return points[-1]

    target_m = fraction * cumulative_meters[-1]

    for idx in range(len(cumulative_meters) - 1):
        start_m = cumulative_meters[idx]
        end_m = cumulative_meters[idx + 1]
        if start_m <= target_m <= end_m and end_m > start_m:
            local_t = (target_m - start_m) / (end_m - start_m)
            return _spherical_interpolate(
                points[idx][0],
                points[idx][1],
                points[idx + 1][0],
                points[idx + 1][1],
                local_t,
            )

    return points[-1]


def _build_step_profile(
    instructions: list[RouteInstruction],
    total_distance_meters: float,
    total_duration_seconds: float,
) -> tuple[list[float], list[float]] | None:
    """Validate and build cumulative step distance/duration profiles if consistent."""
    if not instructions:
        return None

    cum_dist_m: list[float] = [0.0]
    cum_dur_s: list[float] = [0.0]

    for step in instructions:
        dist = step.distance_meters
        dur = step.duration_seconds
        if (
            isinstance(dist, bool)
            or isinstance(dur, bool)
            or not isinstance(dist, (int, float))
            or not isinstance(dur, (int, float))
            or not math.isfinite(float(dist))
            or not math.isfinite(float(dur))
            or dist < 0.0
            or dur < 0.0
        ):
            return None
        cum_dist_m.append(cum_dist_m[-1] + float(dist))
        cum_dur_s.append(cum_dur_s[-1] + float(dur))

    step_total_dist = cum_dist_m[-1]
    step_total_dur = cum_dur_s[-1]

    if step_total_dist <= 0.0:
        return None

    dist_ratio = step_total_dist / total_distance_meters
    if dist_ratio < _STEP_CONSISTENCY_MIN_RATIO or dist_ratio > _STEP_CONSISTENCY_MAX_RATIO:
        return None

    if total_duration_seconds > 0.0:
        if step_total_dur <= 0.0:
            return None
        dur_ratio = step_total_dur / total_duration_seconds
        if dur_ratio < _STEP_CONSISTENCY_MIN_RATIO or dur_ratio > _STEP_CONSISTENCY_MAX_RATIO:
            return None
    elif step_total_dur > 0.0:
        return None

    return cum_dist_m, cum_dur_s


def _interpolate_step_duration(
    fraction: float,
    step_cum_dist_m: list[float],
    step_cum_dur_s: list[float],
    total_duration_seconds: float,
) -> float:
    """Interpolate elapsed seconds from cumulative step profiles and scale to summary duration."""
    if fraction <= 0.0 or total_duration_seconds == 0.0:
        return 0.0
    if fraction >= 1.0:
        return total_duration_seconds

    step_total_dist = step_cum_dist_m[-1]
    step_total_dur = step_cum_dur_s[-1]
    target_step_dist = fraction * step_total_dist

    raw_elapsed = step_total_dur
    for idx in range(len(step_cum_dist_m) - 1):
        d0 = step_cum_dist_m[idx]
        d1 = step_cum_dist_m[idx + 1]
        if d0 <= target_step_dist <= d1:
            if d1 > d0:
                local_t = (target_step_dist - d0) / (d1 - d0)
                raw_elapsed = step_cum_dur_s[idx] + local_t * (
                    step_cum_dur_s[idx + 1] - step_cum_dur_s[idx]
                )
            else:
                raw_elapsed = step_cum_dur_s[idx]
            break

    return raw_elapsed * (total_duration_seconds / step_total_dur)


def _format_utc_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def generate_route_checkpoints(
    route: NormalizedRoute,
    checkpoint_interval_miles: int = DEFAULT_CHECKPOINT_INTERVAL_MILES,
    departure_time: datetime | str | None = None,
) -> list[Checkpoint]:
    """Generate ordered route checkpoints and ETAs for a normalized truck route."""
    interval = validate_checkpoint_interval(checkpoint_interval_miles)

    if route is None or not hasattr(route, "coordinates"):
        raise CheckpointGenerationError("A valid NormalizedRoute instance is required.")

    raw_dist_m = getattr(route, "total_distance_meters", None)
    raw_dist_mi = getattr(route, "total_distance_miles", None)
    raw_dur_s = getattr(route, "total_duration_seconds", None)

    for field_name, val in (
        ("total_distance_meters", raw_dist_m),
        ("total_distance_miles", raw_dist_mi),
        ("total_duration_seconds", raw_dur_s),
    ):
        if (
            isinstance(val, bool)
            or not isinstance(val, (int, float))
            or not math.isfinite(float(val))
        ):
            raise CheckpointGenerationError(
                f"Route {field_name} is missing or non-finite."
            )

    total_distance_meters = float(raw_dist_m)
    total_distance_miles = float(raw_dist_mi)
    total_duration_seconds = float(raw_dur_s)

    if total_distance_meters <= 0.0 or total_distance_miles <= 0.0:
        raise CheckpointGenerationError(
            "Route total distance must be greater than zero."
        )
    if total_duration_seconds < 0.0:
        raise CheckpointGenerationError(
            "Route total duration cannot be negative."
        )

    effective_departure = (
        departure_time if departure_time is not None else getattr(route, "departure_time", "")
    )
    departure_utc = parse_departure_utc(effective_departure)

    points, cumulative_meters = _extract_deduped_geometry_profile(route.coordinates)

    # Generate target distances along authoritative route distance without duplicating destination
    target_distances_miles: list[float] = []
    step_miles = float(interval)
    next_mile = step_miles
    while next_mile < total_distance_miles - _INTERVAL_EPSILON_MILES:
        target_distances_miles.append(next_mile)
        next_mile += step_miles
    target_distances_miles.append(total_distance_miles)

    step_profile = _build_step_profile(
        getattr(route, "instructions", []),
        total_distance_meters=total_distance_meters,
        total_duration_seconds=total_duration_seconds,
    )
    eta_method: EtaMethod = (
        "step_interpolated"
        if step_profile is not None
        else "proportional_distance_fallback"
    )

    checkpoints: list[Checkpoint] = []
    prev_distance_miles = 0.0
    route_id = getattr(route, "route_id", "route")

    for seq_num, distance_miles in enumerate(target_distances_miles, start=1):
        is_final = seq_num == len(target_distances_miles)
        fraction = 1.0 if is_final else (distance_miles / total_distance_miles)

        lat, lon = _locate_coordinate_at_fraction(points, cumulative_meters, fraction)

        if step_profile is not None:
            elapsed_seconds = _interpolate_step_duration(
                fraction,
                step_profile[0],
                step_profile[1],
                total_duration_seconds,
            )
        else:
            elapsed_seconds = total_duration_seconds if is_final else (total_duration_seconds * fraction)

        arrival_utc = departure_utc + timedelta(seconds=elapsed_seconds)
        segment_distance_miles = distance_miles - prev_distance_miles
        prev_distance_miles = distance_miles

        checkpoints.append(
            Checkpoint(
                checkpoint_id=f"{route_id}_cp_{seq_num}",
                sequence_number=seq_num,
                latitude=lat,
                longitude=lon,
                distance_from_origin_miles=distance_miles,
                segment_distance_miles=segment_distance_miles,
                cumulative_duration_seconds=elapsed_seconds,
                estimated_arrival_time=_format_utc_iso(arrival_utc),
                eta_method=eta_method,
            )
        )

    return checkpoints
