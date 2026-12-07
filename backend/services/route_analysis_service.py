"""End-to-end route safety evaluation connecting checkpoints, weather, risk, and ranking.

Orchestrates Phase 2 (risk_engine.py and route_scoring.py) over Phase 4/5
enriched truck routes without duplicating threshold or ranking logic.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Literal

from services.checkpoint_service import Checkpoint
from services.risk_engine import (
    CheckpointRiskResult,
    InvalidWeatherInputError,
    evaluate_checkpoint_risk,
)
from services.route_scoring import (
    InvalidRouteDataError,
    RouteRiskSummary,
    RouteSegment,
    recommend_route,
    summarize_route_risk,
)
from services.routing_service import NormalizedRoute

logger = logging.getLogger(__name__)

_SEGMENT_DISTANCE_TOLERANCE_MILES = 1e-3

RecommendationStatus = Literal["recommended", "alternative", "ineligible"]


class RouteAnalysisError(Exception):
    """Raised when route safety evaluation or ranking cannot be completed safely."""

    def __init__(self, message: str, *, status_code: int = 500) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True, slots=True)
class CheckpointRiskAssessment:
    """JSON-serializable checkpoint risk assessment derived from risk_engine.py."""

    risk_level: str
    risk_score: int | None
    wind_classification: str
    rain_classification: str
    snow_classification: str
    base_wind_classification: str
    applied_overrides: list[str]
    explanations: list[str]
    missing_fields: list[str]
    is_weather_complete: bool
    is_eligible: bool


@dataclass(frozen=True, slots=True)
class RouteRiskSummaryOutput:
    """JSON-serializable route risk summary derived from route_scoring.py."""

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
    ineligibility_reasons: list[str]


@dataclass(frozen=True, slots=True)
class IneligibleRouteInfo:
    """Concise exclusion entry for an ineligible route."""

    route_id: str
    route_name: str
    reasons: list[str]


@dataclass(frozen=True, slots=True)
class RouteRecommendationOutput:
    """Top-level recommendation summary for API responses."""

    recommended_route_id: str | None
    ordered_route_ids: list[str]
    ineligible_routes: list[IneligibleRouteInfo]
    explanation: str


def _to_checkpoint_risk_assessment(
    risk_result: CheckpointRiskResult,
) -> CheckpointRiskAssessment:
    return CheckpointRiskAssessment(
        risk_level=risk_result.risk_level.value,
        risk_score=risk_result.risk_score,
        wind_classification=risk_result.wind_classification.value,
        rain_classification=risk_result.rain_classification.value,
        snow_classification=risk_result.snow_classification.value,
        base_wind_classification=risk_result.base_wind_classification.value,
        applied_overrides=list(risk_result.applied_overrides),
        explanations=list(risk_result.explanations),
        missing_fields=list(risk_result.missing_fields),
        is_weather_complete=risk_result.is_weather_complete,
        is_eligible=risk_result.is_eligible,
    )


def _to_route_summary_output(summary: RouteRiskSummary) -> RouteRiskSummaryOutput:
    return RouteRiskSummaryOutput(
        total_distance_miles=summary.total_distance_miles,
        low_risk_miles=summary.low_risk_miles,
        moderate_risk_miles=summary.moderate_risk_miles,
        high_risk_miles=summary.high_risk_miles,
        severe_risk_miles=summary.severe_risk_miles,
        no_travel_miles=summary.no_travel_miles,
        data_unavailable_miles=summary.data_unavailable_miles,
        incomplete_weather_miles=summary.incomplete_weather_miles,
        average_risk_score=summary.average_risk_score,
        total_duration_minutes=summary.total_duration_minutes,
        has_incomplete_weather=summary.has_incomplete_weather,
        is_eligible=summary.is_eligible,
        ineligibility_reasons=list(summary.ineligibility_reasons),
    )


def analyze_routes_safety(
    routes: Sequence[NormalizedRoute],
    *,
    cargo_weight_lb: float,
    request_id: str | None = None,
) -> tuple[list[NormalizedRoute], RouteRecommendationOutput]:
    """Evaluate checkpoint risks, aggregate route summaries, and rank routes.

    Uses each checkpoint's weather_at_eta (never forecast_slider) and its
    preceding segment_distance_miles.
    """
    if not routes:
        raise RouteAnalysisError(
            "Cannot perform route safety analysis on an empty route list.",
            status_code=400,
        )

    if (
        isinstance(cargo_weight_lb, bool)
        or not isinstance(cargo_weight_lb, (int, float))
        or not math.isfinite(float(cargo_weight_lb))
        or float(cargo_weight_lb) < 0.0
    ):
        raise RouteAnalysisError(
            "cargo_weight_lb must be a finite non-negative number for route safety analysis.",
            status_code=400,
        )

    validated_cargo_weight = float(cargo_weight_lb)
    route_summaries: list[RouteRiskSummary] = []
    routes_with_assessments: list[NormalizedRoute] = []

    for route in routes:
        if not route.checkpoints:
            raise RouteAnalysisError(
                f"Route '{route.route_id}' has no checkpoints for risk evaluation.",
                status_code=500,
            )

        evaluated_checkpoints: list[Checkpoint] = []
        route_segments: list[RouteSegment] = []
        segment_distance_sum = 0.0

        for cp in route.checkpoints:
            weather = cp.weather_at_eta
            wind_mph = weather.wind_speed_mph if weather is not None else None
            rain_in_hr = weather.rain_in_hr if weather is not None else None
            snow_in_hr = weather.snowfall_in_hr if weather is not None else None

            try:
                cp_risk = evaluate_checkpoint_risk(
                    wind_mph=wind_mph,
                    rain_in_hr=rain_in_hr,
                    snow_in_hr=snow_in_hr,
                    cargo_weight_lb=validated_cargo_weight,
                )
            except InvalidWeatherInputError as exc:
                logger.error(
                    "[request_id=%s] Risk evaluation failed at checkpoint %s: %s",
                    request_id,
                    cp.checkpoint_id,
                    exc,
                )
                raise RouteAnalysisError(
                    f"Weather risk evaluation failed for checkpoint '{cp.checkpoint_id}': {exc}",
                    status_code=500,
                ) from exc

            try:
                segment = RouteSegment(
                    distance_miles=cp.segment_distance_miles,
                    checkpoint_risk=cp_risk,
                )
            except InvalidRouteDataError as exc:
                logger.error(
                    "[request_id=%s] Invalid route segment at checkpoint %s: %s",
                    request_id,
                    cp.checkpoint_id,
                    exc,
                )
                raise RouteAnalysisError(
                    f"Invalid segment data for checkpoint '{cp.checkpoint_id}': {exc}",
                    status_code=500,
                ) from exc

            segment_distance_sum += cp.segment_distance_miles
            route_segments.append(segment)
            evaluated_checkpoints.append(
                replace(cp, risk_assessment=_to_checkpoint_risk_assessment(cp_risk))
            )

        if (
            abs(segment_distance_sum - route.total_distance_miles)
            > _SEGMENT_DISTANCE_TOLERANCE_MILES
        ):
            raise RouteAnalysisError(
                f"Segment distances ({segment_distance_sum:.4f} mi) for route '{route.route_id}' "
                f"do not reconcile with authoritative route distance ({route.total_distance_miles:.4f} mi).",
                status_code=500,
            )

        try:
            summary = summarize_route_risk(
                route_id=route.route_id,
                segments=route_segments,
                total_duration_minutes=route.total_duration_minutes,
                route_name=route.route_name,
            )
        except InvalidRouteDataError as exc:
            logger.error(
                "[request_id=%s] Route risk summary failed for %s: %s",
                request_id,
                route.route_id,
                exc,
            )
            raise RouteAnalysisError(
                f"Route risk aggregation failed for '{route.route_id}': {exc}",
                status_code=500,
            ) from exc

        route_summaries.append(summary)
        routes_with_assessments.append(
            replace(
                route,
                checkpoints=evaluated_checkpoints,
                risk_summary=_to_route_summary_output(summary),
            )
        )

    rec_result = recommend_route(route_summaries)

    ordered_ids: list[str] = []
    if rec_result.recommended_route is not None:
        ordered_ids.append(rec_result.recommended_route.route_id)
        ordered_ids.extend(alt.route_id for alt in rec_result.ordered_alternatives)

    rank_lookup = {route_id: idx for idx, route_id in enumerate(ordered_ids, start=1)}

    final_routes: list[NormalizedRoute] = []
    for route in routes_with_assessments:
        rank = rank_lookup.get(route.route_id)
        if rank == 1:
            rec_status: RecommendationStatus = "recommended"
        elif rank is not None:
            rec_status = "alternative"
        else:
            rec_status = "ineligible"

        final_routes.append(
            replace(
                route,
                recommendation_status=rec_status,
                recommendation_rank=rank,
            )
        )

    ineligible_list = [
        IneligibleRouteInfo(
            route_id=r.route_id,
            route_name=r.route_name,
            reasons=list(rec_result.exclusion_reasons.get(r.route_id, r.ineligibility_reasons)),
        )
        for r in rec_result.ineligible_routes
    ]

    recommendation_output = RouteRecommendationOutput(
        recommended_route_id=(
            rec_result.recommended_route.route_id
            if rec_result.recommended_route is not None
            else None
        ),
        ordered_route_ids=ordered_ids,
        ineligible_routes=ineligible_list,
        explanation=rec_result.recommendation_explanation,
    )

    return final_routes, recommendation_output
