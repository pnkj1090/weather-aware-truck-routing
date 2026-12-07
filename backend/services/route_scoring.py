"""Route-level risk aggregation and lexicographical route recommendation engine.

This module is pure Python business logic with zero dependencies on Django
views, database models, or external APIs.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from services.risk_engine import CheckpointRiskResult, RiskLevel


class InvalidRouteDataError(ValueError):
    """Raised when route segments, distances, or durations are invalid."""


@dataclass(frozen=True, slots=True)
class RouteSegment:
    """Single evaluated route segment with its physical distance and checkpoint risk."""

    distance_miles: float
    checkpoint_risk: CheckpointRiskResult
    duration_minutes: float = 0.0

    def __post_init__(self) -> None:
        _validate_non_negative_number(self.distance_miles, "distance_miles")
        _validate_non_negative_number(self.duration_minutes, "duration_minutes")
        if not isinstance(self.checkpoint_risk, CheckpointRiskResult):
            raise InvalidRouteDataError(
                "checkpoint_risk must be a CheckpointRiskResult instance."
            )


@dataclass(frozen=True, slots=True)
class RouteRiskSummary:
    """Aggregated route-level risk statistics and recommendation eligibility."""

    route_id: str
    route_name: str
    total_distance_miles: float
    low_risk_miles: float
    moderate_risk_miles: float
    high_risk_miles: float
    severe_risk_miles: float
    no_travel_miles: float
    data_unavailable_miles: float
    incomplete_weather_miles: float
    average_risk_score: float | None
    total_duration_minutes: float
    has_incomplete_weather: bool
    is_eligible: bool
    ineligibility_reasons: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RouteRecommendationResult:
    """Final route recommendation output with ordered alternatives and exclusions."""

    recommended_route: RouteRiskSummary | None
    ordered_alternatives: tuple[RouteRiskSummary, ...]
    ineligible_routes: tuple[RouteRiskSummary, ...]
    exclusion_reasons: dict[str, tuple[str, ...]]
    recommendation_explanation: str


def _validate_non_negative_number(value: float, field_name: str) -> float:
    """Validate that a numeric route metric is finite, non-boolean, and >= 0."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise InvalidRouteDataError(
            f"{field_name} must be a real number, got {type(value).__name__}."
        )
    numeric = float(value)
    if not math.isfinite(numeric):
        raise InvalidRouteDataError(f"{field_name} must be finite, got {value!r}.")
    if numeric < 0.0:
        raise InvalidRouteDataError(
            f"{field_name} cannot be negative, got {numeric}."
        )
    return numeric


def summarize_route_risk(
    route_id: str,
    segments: Sequence[RouteSegment],
    total_duration_minutes: float | None = None,
    route_name: str | None = None,
) -> RouteRiskSummary:
    """Aggregate segment-level checkpoint risks into route-level mileage and score stats."""
    if not isinstance(route_id, str) or not route_id.strip():
        raise InvalidRouteDataError("route_id must be a non-empty string.")
    if not segments:
        raise InvalidRouteDataError("Route must contain at least one segment.")

    resolved_name = (
        route_name.strip()
        if isinstance(route_name, str) and route_name.strip()
        else route_id.strip()
    )

    total_distance = 0.0
    low_miles = 0.0
    moderate_miles = 0.0
    high_miles = 0.0
    severe_miles = 0.0
    no_travel_miles = 0.0
    data_unavailable_miles = 0.0
    incomplete_weather_miles = 0.0
    weighted_score_sum = 0.0
    segment_duration_sum = 0.0
    has_unavailable_score = False
    has_incomplete_weather = False

    for segment in segments:
        if not isinstance(segment, RouteSegment):
            raise InvalidRouteDataError(
                "All items in segments must be RouteSegment instances."
            )
        distance = float(segment.distance_miles)
        risk = segment.checkpoint_risk

        total_distance += distance
        segment_duration_sum += float(segment.duration_minutes)

        if not risk.is_weather_complete:
            has_incomplete_weather = True
            incomplete_weather_miles += distance

        if risk.risk_level == RiskLevel.LOW:
            low_miles += distance
        elif risk.risk_level == RiskLevel.MODERATE:
            moderate_miles += distance
        elif risk.risk_level == RiskLevel.HIGH:
            high_miles += distance
        elif risk.risk_level == RiskLevel.SEVERE:
            severe_miles += distance
        elif risk.risk_level == RiskLevel.NO_TRAVEL:
            no_travel_miles += distance
        else:
            data_unavailable_miles += distance

        if risk.risk_score is None:
            has_unavailable_score = True
        else:
            weighted_score_sum += distance * risk.risk_score

    if total_distance <= 0.0:
        raise InvalidRouteDataError(
            "Total route distance must be greater than zero miles."
        )

    if total_duration_minutes is not None:
        resolved_duration = _validate_non_negative_number(
            total_duration_minutes, "total_duration_minutes"
        )
    else:
        resolved_duration = segment_duration_sum

    average_risk_score: float | None = (
        None if has_unavailable_score else weighted_score_sum / total_distance
    )

    reasons: list[str] = []
    if no_travel_miles > 0.0:
        reasons.append(
            f"Contains {no_travel_miles:.2f} miles classified as No Travel."
        )
    if has_incomplete_weather:
        reasons.append(
            f"Contains incomplete weather data across {incomplete_weather_miles:.2f} miles."
        )

    is_eligible = len(reasons) == 0

    return RouteRiskSummary(
        route_id=route_id.strip(),
        route_name=resolved_name,
        total_distance_miles=total_distance,
        low_risk_miles=low_miles,
        moderate_risk_miles=moderate_miles,
        high_risk_miles=high_miles,
        severe_risk_miles=severe_miles,
        no_travel_miles=no_travel_miles,
        data_unavailable_miles=data_unavailable_miles,
        incomplete_weather_miles=incomplete_weather_miles,
        average_risk_score=average_risk_score,
        total_duration_minutes=resolved_duration,
        has_incomplete_weather=has_incomplete_weather,
        is_eligible=is_eligible,
        ineligibility_reasons=tuple(reasons),
    )


def _derive_exclusion_reasons(route: RouteRiskSummary) -> tuple[str, ...]:
    """Return explicit exclusion reasons for an ineligible route."""
    reasons = list(route.ineligibility_reasons)
    if not reasons:
        if route.no_travel_miles > 0.0:
            reasons.append(
                f"Contains {route.no_travel_miles:.2f} miles classified as No Travel."
            )
        if route.has_incomplete_weather or route.data_unavailable_miles > 0.0:
            reasons.append("Contains incomplete or unavailable weather data.")
        if route.average_risk_score is None and not route.has_incomplete_weather:
            reasons.append("Average risk score is unavailable.")
        if not reasons:
            reasons.append("Route marked ineligible.")
    return tuple(reasons)


def _route_sort_key(route: RouteRiskSummary) -> tuple[float, float, float, float, str]:
    """Lexicographical priority key: Severe -> High -> Average Risk -> Duration."""
    assert route.average_risk_score is not None
    return (
        route.severe_risk_miles,
        route.high_risk_miles,
        route.average_risk_score,
        route.total_duration_minutes,
        route.route_id,
    )


def _build_ranking_explanation(
    winner: RouteRiskSummary,
    alternatives: Sequence[RouteRiskSummary],
    ineligible: Sequence[RouteRiskSummary],
) -> str:
    """Explain clearly why the recommended route ranked first under assignment priorities."""
    winner_score = (
        f"{winner.average_risk_score:.4f}"
        if winner.average_risk_score is not None
        else "unavailable"
    )
    summary_metrics = (
        f"{winner.severe_risk_miles:.2f} Severe mi, "
        f"{winner.high_risk_miles:.2f} High mi, "
        f"avg risk {winner_score}, "
        f"duration {winner.total_duration_minutes:.1f} min"
    )

    if not alternatives:
        base_msg = (
            f"Recommended '{winner.route_name}' ({winner.route_id}) as the only "
            f"eligible route ({summary_metrics})."
        )
    else:
        runner_up = alternatives[0]
        assert winner.average_risk_score is not None
        assert runner_up.average_risk_score is not None

        if winner.severe_risk_miles < runner_up.severe_risk_miles:
            decisive_reason = (
                f"fewest Severe-risk miles ({winner.severe_risk_miles:.2f} vs "
                f"{runner_up.severe_risk_miles:.2f} mi)"
            )
        elif winner.high_risk_miles < runner_up.high_risk_miles:
            decisive_reason = (
                f"fewest High-risk miles ({winner.high_risk_miles:.2f} vs "
                f"{runner_up.high_risk_miles:.2f} mi) after tying on Severe miles"
            )
        elif winner.average_risk_score < runner_up.average_risk_score:
            decisive_reason = (
                f"lowest distance-weighted average risk score "
                f"({winner.average_risk_score:.4f} vs {runner_up.average_risk_score:.4f}) "
                "after tying on Severe and High miles"
            )
        elif winner.total_duration_minutes < runner_up.total_duration_minutes:
            decisive_reason = (
                f"shortest travel duration ({winner.total_duration_minutes:.1f} vs "
                f"{runner_up.total_duration_minutes:.1f} min) after tying on Severe miles, "
                "High miles, and average risk score"
            )
        else:
            decisive_reason = (
                f"identical risk and duration metrics ({summary_metrics}) with "
                f"deterministic tie-break over '{runner_up.route_name}'"
            )

        base_msg = (
            f"Recommended '{winner.route_name}' ({winner.route_id}) over "
            f"'{runner_up.route_name}' ({runner_up.route_id}) due to {decisive_reason}. "
            f"Selected route metrics: {summary_metrics}."
        )

    if ineligible:
        base_msg += (
            f" Excluded {len(ineligible)} ineligible route(s) due to No Travel "
            "conditions or incomplete weather data."
        )
    return base_msg


def recommend_route(routes: Sequence[RouteRiskSummary]) -> RouteRecommendationResult:
    """Rank eligible routes lexicographically and exclude unsafe or incomplete routes.

    Ranking priority order:
    1. Fewest Severe miles
    2. Fewest High miles
    3. Lowest distance-weighted average risk score
    4. Shortest travel duration
    """
    if not routes:
        return RouteRecommendationResult(
            recommended_route=None,
            ordered_alternatives=(),
            ineligible_routes=(),
            exclusion_reasons={},
            recommendation_explanation="No candidate routes were provided for evaluation.",
        )

    eligible: list[RouteRiskSummary] = []
    ineligible: list[RouteRiskSummary] = []
    exclusion_reasons: dict[str, tuple[str, ...]] = {}

    for route in routes:
        route_actually_eligible = (
            route.is_eligible
            and route.no_travel_miles == 0.0
            and not route.has_incomplete_weather
            and route.data_unavailable_miles == 0.0
            and route.average_risk_score is not None
        )
        if route_actually_eligible:
            eligible.append(route)
        else:
            ineligible.append(route)
            exclusion_reasons[route.route_id] = _derive_exclusion_reasons(route)

    if not eligible:
        details = "; ".join(
            f"{route.route_id}: {' '.join(exclusion_reasons[route.route_id])}"
            for route in ineligible
        )
        return RouteRecommendationResult(
            recommended_route=None,
            ordered_alternatives=(),
            ineligible_routes=tuple(ineligible),
            exclusion_reasons=exclusion_reasons,
            recommendation_explanation=(
                "No safe route can be recommended because all candidate routes were "
                f"excluded ({details})."
            ),
        )

    ranked = sorted(eligible, key=_route_sort_key)
    recommended = ranked[0]
    alternatives = tuple(ranked[1:])

    explanation = _build_ranking_explanation(recommended, alternatives, ineligible)

    return RouteRecommendationResult(
        recommended_route=recommended,
        ordered_alternatives=alternatives,
        ineligible_routes=tuple(ineligible),
        exclusion_reasons=exclusion_reasons,
        recommendation_explanation=explanation,
    )
