"""Comprehensive automated tests for route risk summary and ranking engine."""

from __future__ import annotations

import math

from django.test import SimpleTestCase

from services.risk_engine import CheckpointRiskResult, evaluate_checkpoint_risk
from services.route_scoring import (
    InvalidRouteDataError,
    RouteSegment,
    recommend_route,
    summarize_route_risk,
)


def _make_checkpoint(
    *,
    wind: float | None = 10.0,
    rain: float | None = 0.0,
    snow: float | None = 0.0,
    cargo: float = 25_000.0,
) -> CheckpointRiskResult:
    return evaluate_checkpoint_risk(
        wind_mph=wind,
        rain_in_hr=rain,
        snow_in_hr=snow,
        cargo_weight_lb=cargo,
    )


class RouteRiskSummaryTests(SimpleTestCase):
    """Test route-level mileage breakdown, weighted average, and eligibility."""

    def test_route_mileage_breakdown_and_weighted_average(self) -> None:
        segments = [
            RouteSegment(distance_miles=40.0, checkpoint_risk=_make_checkpoint(wind=10.0), duration_minutes=40.0),  # Low=0
            RouteSegment(distance_miles=20.0, checkpoint_risk=_make_checkpoint(wind=30.0), duration_minutes=25.0),  # Mod=1
            RouteSegment(distance_miles=30.0, checkpoint_risk=_make_checkpoint(wind=40.0), duration_minutes=35.0),  # High=2
            RouteSegment(distance_miles=10.0, checkpoint_risk=_make_checkpoint(wind=50.0), duration_minutes=15.0),  # Severe=3
        ]
        summary = summarize_route_risk("route-a", segments, route_name="North Corridor")

        self.assertEqual(summary.total_distance_miles, 100.0)
        self.assertEqual(summary.low_risk_miles, 40.0)
        self.assertEqual(summary.moderate_risk_miles, 20.0)
        self.assertEqual(summary.high_risk_miles, 30.0)
        self.assertEqual(summary.severe_risk_miles, 10.0)
        self.assertEqual(summary.no_travel_miles, 0.0)
        self.assertEqual(summary.data_unavailable_miles, 0.0)
        self.assertEqual(summary.total_duration_minutes, 115.0)
        # (40*0 + 20*1 + 30*2 + 10*3) / 100 = 110 / 100 = 1.10
        self.assertAlmostEqual(summary.average_risk_score or 0.0, 1.10, places=6)
        self.assertTrue(summary.is_eligible)
        self.assertFalse(summary.has_incomplete_weather)
        self.assertEqual(summary.ineligibility_reasons, ())

    def test_incomplete_weather_returns_unavailable_average_and_ineligible(self) -> None:
        segments = [
            RouteSegment(distance_miles=50.0, checkpoint_risk=_make_checkpoint(wind=10.0)),
            RouteSegment(distance_miles=25.0, checkpoint_risk=_make_checkpoint(wind=10.0, rain=None)),
        ]
        summary = summarize_route_risk("route-inc", segments, total_duration_minutes=90.0)

        self.assertEqual(summary.total_distance_miles, 75.0)
        self.assertEqual(summary.low_risk_miles, 50.0)
        self.assertEqual(summary.data_unavailable_miles, 25.0)
        self.assertIsNone(summary.average_risk_score)
        self.assertTrue(summary.has_incomplete_weather)
        self.assertFalse(summary.is_eligible)
        self.assertTrue(len(summary.ineligibility_reasons) >= 1)

    def test_no_travel_miles_disqualifies_route(self) -> None:
        segments = [
            RouteSegment(distance_miles=80.0, checkpoint_risk=_make_checkpoint(wind=10.0)),
            RouteSegment(distance_miles=5.0, checkpoint_risk=_make_checkpoint(wind=55.0)),
        ]
        summary = summarize_route_risk("route-nt", segments, total_duration_minutes=85.0)

        self.assertEqual(summary.no_travel_miles, 5.0)
        self.assertFalse(summary.is_eligible)
        self.assertIn("No Travel", " ".join(summary.ineligibility_reasons))

    def test_no_travel_with_missing_weather_still_marked_incomplete_and_ineligible(self) -> None:
        segments = [
            RouteSegment(distance_miles=50.0, checkpoint_risk=_make_checkpoint(wind=56.0, snow=None)),
        ]
        summary = summarize_route_risk("route-nt-inc", segments, total_duration_minutes=60.0)

        self.assertEqual(summary.no_travel_miles, 50.0)
        self.assertEqual(summary.incomplete_weather_miles, 50.0)
        self.assertTrue(summary.has_incomplete_weather)
        self.assertFalse(summary.is_eligible)
        self.assertEqual(len(summary.ineligibility_reasons), 2)

    def test_invalid_route_inputs_raise_error(self) -> None:
        with self.assertRaises(InvalidRouteDataError):
            summarize_route_risk("r1", [])
        with self.assertRaises(InvalidRouteDataError):
            summarize_route_risk(
                "r1",
                [RouteSegment(distance_miles=0.0, checkpoint_risk=_make_checkpoint())],
                total_duration_minutes=10.0,
            )
        with self.assertRaises(InvalidRouteDataError):
            RouteSegment(distance_miles=-5.0, checkpoint_risk=_make_checkpoint())
        with self.assertRaises(InvalidRouteDataError):
            RouteSegment(distance_miles=math.nan, checkpoint_risk=_make_checkpoint())


class RouteRecommendationTests(SimpleTestCase):
    """Test lexicographical route ranking, tie-breaking, and exclusions."""

    def test_excludes_no_travel_and_incomplete_and_does_not_pick_shortest(self) -> None:
        # Shortest route has No Travel
        shortest_unsafe = summarize_route_risk(
            "short-unsafe",
            [
                RouteSegment(45.0, _make_checkpoint(wind=10.0), 45.0),
                RouteSegment(5.0, _make_checkpoint(wind=55.0), 5.0),
            ],
            route_name="Shortest Unsafe",
        )
        # Second shortest has incomplete weather
        incomplete_route = summarize_route_risk(
            "incomplete",
            [RouteSegment(60.0, _make_checkpoint(wind=10.0, snow=None), 60.0)],
            route_name="Incomplete Weather",
        )
        # Longer route has Severe miles, but fewer Severe miles than another severe route -> eligible
        safer_longer = summarize_route_risk(
            "safer-longer",
            [
                RouteSegment(90.0, _make_checkpoint(wind=10.0), 90.0),
                RouteSegment(10.0, _make_checkpoint(wind=45.0), 12.0),  # Severe
            ],
            route_name="Safer Longer",
        )

        result = recommend_route([shortest_unsafe, incomplete_route, safer_longer])

        self.assertIsNotNone(result.recommended_route)
        assert result.recommended_route is not None
        self.assertEqual(result.recommended_route.route_id, "safer-longer")
        self.assertEqual(result.ordered_alternatives, ())
        self.assertEqual(
            {r.route_id for r in result.ineligible_routes},
            {"short-unsafe", "incomplete"},
        )
        self.assertIn("short-unsafe", result.exclusion_reasons)
        self.assertIn("incomplete", result.exclusion_reasons)

    def test_priority_1_fewest_severe_miles_beats_lower_high_and_duration(self) -> None:
        # Route A: 5 Severe mi, 0 High mi, shorter duration
        route_a = summarize_route_risk(
            "route-a",
            [
                RouteSegment(95.0, _make_checkpoint(wind=10.0), 90.0),
                RouteSegment(5.0, _make_checkpoint(wind=46.0), 10.0),
            ],
        )
        # Route B: 2 Severe mi, 40 High mi, longer duration -> still wins on fewer Severe mi!
        route_b = summarize_route_risk(
            "route-b",
            [
                RouteSegment(58.0, _make_checkpoint(wind=10.0), 80.0),
                RouteSegment(40.0, _make_checkpoint(wind=38.0), 50.0),
                RouteSegment(2.0, _make_checkpoint(wind=46.0), 10.0),
            ],
        )

        result = recommend_route([route_a, route_b])
        assert result.recommended_route is not None
        self.assertEqual(result.recommended_route.route_id, "route-b")
        self.assertEqual(result.ordered_alternatives[0].route_id, "route-a")
        self.assertIn("Severe-risk miles", result.recommendation_explanation)

    def test_priority_2_fewest_high_miles_breaks_severe_tie(self) -> None:
        # Tie on Severe = 5.0 mi. Route B has fewer High miles (5 vs 15), even with higher avg risk or duration
        route_a = summarize_route_risk(
            "route-a",
            [
                RouteSegment(80.0, _make_checkpoint(wind=10.0), 80.0),
                RouteSegment(15.0, _make_checkpoint(wind=38.0), 15.0),
                RouteSegment(5.0, _make_checkpoint(wind=46.0), 5.0),
            ],
        )
        route_b = summarize_route_risk(
            "route-b",
            [
                RouteSegment(90.0, _make_checkpoint(wind=28.0), 110.0),  # Moderate=1 pushes avg higher
                RouteSegment(5.0, _make_checkpoint(wind=38.0), 10.0),
                RouteSegment(5.0, _make_checkpoint(wind=46.0), 10.0),
            ],
        )

        result = recommend_route([route_a, route_b])
        assert result.recommended_route is not None
        self.assertEqual(result.recommended_route.route_id, "route-b")
        self.assertIn("High-risk miles", result.recommendation_explanation)

    def test_priority_3_lowest_average_risk_breaks_severe_and_high_tie(self) -> None:
        # Tie on Severe = 0, High = 10 mi. Route A has Moderate segments (higher avg); Route B has Low segments (lower avg), even though Route B takes longer
        route_a = summarize_route_risk(
            "route-a",
            [
                RouteSegment(90.0, _make_checkpoint(wind=28.0), 80.0),  # Mod=1
                RouteSegment(10.0, _make_checkpoint(wind=38.0), 10.0),  # High=2 -> avg = 1.1
            ],
        )
        route_b = summarize_route_risk(
            "route-b",
            [
                RouteSegment(90.0, _make_checkpoint(wind=10.0), 110.0),  # Low=0
                RouteSegment(10.0, _make_checkpoint(wind=38.0), 20.0),   # High=2 -> avg = 0.2
            ],
        )

        result = recommend_route([route_a, route_b])
        assert result.recommended_route is not None
        self.assertEqual(result.recommended_route.route_id, "route-b")
        self.assertIn("average risk score", result.recommendation_explanation)

    def test_priority_4_shortest_duration_breaks_risk_ties(self) -> None:
        # Identical Severe=0, High=10, avg risk=0.2; Route B is faster (95 vs 125 min)
        route_a = summarize_route_risk(
            "route-a",
            [
                RouteSegment(90.0, _make_checkpoint(wind=10.0), 110.0),
                RouteSegment(10.0, _make_checkpoint(wind=38.0), 15.0),
            ],
        )
        route_b = summarize_route_risk(
            "route-b",
            [
                RouteSegment(90.0, _make_checkpoint(wind=10.0), 85.0),
                RouteSegment(10.0, _make_checkpoint(wind=38.0), 10.0),
            ],
        )

        result = recommend_route([route_a, route_b])
        assert result.recommended_route is not None
        self.assertEqual(result.recommended_route.route_id, "route-b")
        self.assertIn("shortest travel duration", result.recommendation_explanation)

    def test_returns_no_recommendation_when_all_routes_ineligible(self) -> None:
        route_no_travel = summarize_route_risk(
            "r-no-travel",
            [RouteSegment(20.0, _make_checkpoint(wind=60.0), 25.0)],
        )
        route_incomplete = summarize_route_risk(
            "r-incomplete",
            [RouteSegment(30.0, _make_checkpoint(rain=None), 30.0)],
        )

        result = recommend_route([route_no_travel, route_incomplete])

        self.assertIsNone(result.recommended_route)
        self.assertEqual(result.ordered_alternatives, ())
        self.assertEqual(len(result.ineligible_routes), 2)
        self.assertIn("No safe route can be recommended", result.recommendation_explanation)
        self.assertIn("r-no-travel", result.exclusion_reasons)
        self.assertIn("r-incomplete", result.exclusion_reasons)
