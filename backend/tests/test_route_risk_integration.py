"""End-to-end integration tests connecting routes, checkpoints, weather, risk, and ranking."""

from __future__ import annotations

import math
from dataclasses import replace
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import requests
from django.core.cache import cache
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from services.checkpoint_service import METERS_PER_MILE, generate_route_checkpoints
from services.route_analysis_service import RouteAnalysisError, analyze_routes_safety
from services.routing_service import NormalizedRoute
from services.weather_service import WeatherObservation


def _epoch(hour: int, day: int = 10) -> int:
    return int(datetime(2026, 12, day, hour, 0, tzinfo=timezone.utc).timestamp())


def _make_route_with_weather(
    *,
    route_id: str,
    route_name: str,
    segment_weather: list[tuple[float, WeatherObservation]],
    total_duration_minutes: float,
    departure_time: str = "2026-12-10T14:00:00Z",
) -> NormalizedRoute:
    total_miles = sum(dist for dist, _ in segment_weather)
    # Construct a valid 2-point geometry and override checkpoints cleanly with exact segment distances
    base_route = NormalizedRoute(
        route_id=route_id,
        route_name=route_name,
        routing_preference="fastest",
        total_distance_meters=total_miles * METERS_PER_MILE,
        total_distance_miles=total_miles,
        total_duration_seconds=total_duration_minutes * 60.0,
        total_duration_minutes=total_duration_minutes,
        geometry={"type": "LineString", "coordinates": [[-87.6, 41.8], [-87.0, 41.8]]},
        coordinates=[[-87.6, 41.8], [-87.0, 41.8]],
        segments=[],
        instructions=[],
        departure_time=departure_time,
        is_traffic_aware=False,
    )
    # Build checkpoints matching exact segment distances
    from services.checkpoint_service import Checkpoint

    cps: list[Checkpoint] = []
    cum_miles = 0.0
    for idx, (seg_dist, obs) in enumerate(segment_weather, start=1):
        cum_miles += seg_dist
        frac = cum_miles / total_miles
        cps.append(
            Checkpoint(
                checkpoint_id=f"{route_id}_cp_{idx}",
                sequence_number=idx,
                latitude=41.8,
                longitude=-87.6 + 0.6 * frac,
                distance_from_origin_miles=cum_miles,
                segment_distance_miles=seg_dist,
                cumulative_duration_seconds=(total_duration_minutes * 60.0) * frac,
                estimated_arrival_time=obs.forecast_timestamp_utc,
                eta_method="proportional_distance_fallback",
                weather_at_eta=obs,
            )
        )
    return replace(base_route, checkpoints=cps)


def _obs(
    wind: float | None = 10.0,
    rain: float | None = 0.0,
    snow: float | None = 0.0,
    ts: str = "2026-12-10T15:00:00Z",
) -> WeatherObservation:
    missing: list[str] = []
    if wind is None:
        missing.append("wind_speed_mph")
    if rain is None:
        missing.append("rain_in_hr")
    if snow is None:
        missing.append("snowfall_in_hr")
    return WeatherObservation(
        forecast_timestamp_utc=ts,
        wind_speed_mph=wind,
        rain_in_hr=rain,
        snowfall_in_hr=snow,
        missing_fields=tuple(missing),
        is_complete=len(missing) == 0,
    )


class RouteSafetyAnalysisServiceTests(SimpleTestCase):
    """Test checkpoint risk evaluation, route aggregation, and ranking via analyze_routes_safety."""

    def test_checkpoint_risk_levels_and_load_overrides(self) -> None:
        route = _make_route_with_weather(
            route_id="r-levels",
            route_name="All Levels Route",
            segment_weather=[
                (25.0, _obs(wind=10.0, rain=0.0, snow=0.0)),      # Low (0)
                (25.0, _obs(wind=26.0, rain=0.0, snow=0.0)),      # Moderate (1)
                (25.0, _obs(wind=36.0, rain=0.0, snow=0.0)),      # High (2) -> overridden to Severe with >40k lb!
                (25.0, _obs(wind=10.0, rain=0.60, snow=0.0)),     # Severe (3)
            ],
            total_duration_minutes=120.0,
        )

        analyzed, rec = analyze_routes_safety([route], cargo_weight_lb=42_000.0)
        cps = analyzed[0].checkpoints
        self.assertEqual(cps[0].risk_assessment.risk_level, "Low")  # type: ignore[union-attr]
        self.assertEqual(cps[1].risk_assessment.risk_level, "Moderate")  # type: ignore[union-attr]
        self.assertEqual(cps[2].risk_assessment.base_wind_classification, "High")  # type: ignore[union-attr]
        self.assertEqual(cps[2].risk_assessment.wind_classification, "Severe")  # type: ignore[union-attr]
        self.assertEqual(cps[2].risk_assessment.risk_level, "Severe")  # type: ignore[union-attr]
        self.assertEqual(len(cps[2].risk_assessment.applied_overrides), 1)  # type: ignore[union-attr]
        self.assertEqual(cps[3].risk_assessment.risk_level, "Severe")  # type: ignore[union-attr]

        summary = analyzed[0].risk_summary
        assert summary is not None
        self.assertEqual(summary.low_risk_miles, 25.0)
        self.assertEqual(summary.moderate_risk_miles, 25.0)
        self.assertEqual(summary.high_risk_miles, 0.0)
        self.assertEqual(summary.severe_risk_miles, 50.0)
        # (25*0 + 25*1 + 25*3 + 25*3) / 100 = 175 / 100 = 1.75
        self.assertAlmostEqual(summary.average_risk_score or 0.0, 1.75, places=6)
        self.assertTrue(summary.is_eligible)
        self.assertEqual(rec.recommended_route_id, "r-levels")

    def test_missing_weather_fields_and_known_no_travel_retention(self) -> None:
        route_missing_wind = _make_route_with_weather(
            route_id="r-miss-wind",
            route_name="Missing Wind",
            segment_weather=[(25.0, _obs(wind=None, rain=0.0, snow=0.0))],
            total_duration_minutes=30.0,
        )
        route_missing_rain_snow = _make_route_with_weather(
            route_id="r-miss-precip",
            route_name="Missing Precip",
            segment_weather=[
                (25.0, _obs(wind=10.0, rain=None, snow=0.0)),
                (25.0, _obs(wind=10.0, rain=0.0, snow=None)),
            ],
            total_duration_minutes=60.0,
        )
        route_nt_incomplete = _make_route_with_weather(
            route_id="r-nt-inc",
            route_name="Known No Travel + Missing Rain",
            segment_weather=[(25.0, _obs(wind=56.0, rain=None, snow=0.0))],
            total_duration_minutes=30.0,
        )

        analyzed, rec = analyze_routes_safety(
            [route_missing_wind, route_missing_rain_snow, route_nt_incomplete],
            cargo_weight_lb=25_000.0,
        )

        self.assertIsNone(rec.recommended_route_id)
        self.assertEqual(rec.ordered_route_ids, [])
        self.assertEqual(len(rec.ineligible_routes), 3)

        cp_wind = analyzed[0].checkpoints[0].risk_assessment
        assert cp_wind is not None
        self.assertEqual(cp_wind.risk_level, "DATA_UNAVAILABLE")
        self.assertIsNone(cp_wind.risk_score)
        self.assertFalse(cp_wind.is_weather_complete)
        self.assertFalse(cp_wind.is_eligible)
        self.assertEqual(cp_wind.missing_fields, ["wind_mph"])

        cp_nt = analyzed[2].checkpoints[0].risk_assessment
        assert cp_nt is not None
        self.assertEqual(cp_nt.risk_level, "No Travel")
        self.assertEqual(cp_nt.risk_score, 4)
        self.assertFalse(cp_nt.is_weather_complete)
        self.assertFalse(cp_nt.is_eligible)
        self.assertEqual(cp_nt.missing_fields, ["rain_in_hr"])

        nt_summary = analyzed[2].risk_summary
        assert nt_summary is not None
        self.assertEqual(nt_summary.no_travel_miles, 25.0)
        self.assertEqual(nt_summary.incomplete_weather_miles, 25.0)
        self.assertFalse(nt_summary.is_eligible)

    def test_ranking_priorities_and_exclusions(self) -> None:
        # 1. Unsafe shortest route (No Travel via 46 mph wind + 35,000 lb cargo) -> excluded
        unsafe = _make_route_with_weather(
            route_id="unsafe",
            route_name="Unsafe Short",
            segment_weather=[(30.0, _obs(wind=46.0, rain=0.0, snow=0.0))],
            total_duration_minutes=30.0,
        )
        # 2. Severe = 25 mi, High = 0, duration = 90
        more_severe = _make_route_with_weather(
            route_id="more-severe",
            route_name="More Severe",
            segment_weather=[
                (25.0, _obs(wind=46.0, rain=0.0, snow=0.0)),  # Severe at <=30k? Wait: cargo=25k -> Severe!
                (50.0, _obs(wind=10.0, rain=0.0, snow=0.0)),
            ],
            total_duration_minutes=90.0,
        )
        # 3. Severe = 10 mi, High = 25 mi, avg = (10*3 + 25*2 + 40*0)/75 = 80/75 = 1.0667
        tied_severe_more_high = _make_route_with_weather(
            route_id="more-high",
            route_name="More High",
            segment_weather=[
                (10.0, _obs(wind=46.0, rain=0.0, snow=0.0)),  # Severe
                (25.0, _obs(wind=36.0, rain=0.0, snow=0.0)),  # High
                (40.0, _obs(wind=10.0, rain=0.0, snow=0.0)),  # Low
            ],
            total_duration_minutes=80.0,
        )
        # 4. Severe = 10 mi, High = 10 mi, avg = (10*3 + 10*2 + 55*1)/75 = 105/75 = 1.40
        higher_avg = _make_route_with_weather(
            route_id="higher-avg",
            route_name="Higher Avg Risk",
            segment_weather=[
                (10.0, _obs(wind=46.0, rain=0.0, snow=0.0)),  # Severe
                (10.0, _obs(wind=36.0, rain=0.0, snow=0.0)),  # High
                (55.0, _obs(wind=26.0, rain=0.0, snow=0.0)),  # Moderate
            ],
            total_duration_minutes=70.0,
        )
        # 5. Severe = 10 mi, High = 10 mi, avg = (10*3 + 10*2 + 55*0)/75 = 50/75 = 0.6667, slower (110m vs 95m)
        slower_winner_tie = _make_route_with_weather(
            route_id="slower-tie",
            route_name="Slower Tie",
            segment_weather=[
                (10.0, _obs(wind=46.0, rain=0.0, snow=0.0)),  # Severe
                (10.0, _obs(wind=36.0, rain=0.0, snow=0.0)),  # High
                (55.0, _obs(wind=10.0, rain=0.0, snow=0.0)),  # Low
            ],
            total_duration_minutes=110.0,
        )
        # 6. Severe = 10 mi, High = 10 mi, avg = 0.6667, faster (95m) -> WINNER!
        winner = _make_route_with_weather(
            route_id="winner",
            route_name="Safest Fastest",
            segment_weather=[
                (10.0, _obs(wind=46.0, rain=0.0, snow=0.0)),  # Severe
                (10.0, _obs(wind=36.0, rain=0.0, snow=0.0)),  # High
                (55.0, _obs(wind=10.0, rain=0.0, snow=0.0)),  # Low
            ],
            total_duration_minutes=95.0,
        )

        # Wait: make sure unsafe has wind=56 so it's No Travel even at 25,000 lb!
        unsafe_nt = replace(
            unsafe,
            checkpoints=[
                replace(
                    unsafe.checkpoints[0],
                    weather_at_eta=_obs(wind=56.0, rain=0.0, snow=0.0),
                )
            ],
        )

        analyzed, rec = analyze_routes_safety(
            [unsafe_nt, more_severe, tied_severe_more_high, higher_avg, slower_winner_tie, winner],
            cargo_weight_lb=25_000.0,
        )

        self.assertEqual(rec.recommended_route_id, "winner")
        self.assertEqual(
            rec.ordered_route_ids,
            ["winner", "slower-tie", "higher-avg", "more-high", "more-severe"],
        )
        self.assertEqual([r.route_id for r in rec.ineligible_routes], ["unsafe"])

        status_by_id = {r.route_id: (r.recommendation_status, r.recommendation_rank) for r in analyzed}
        self.assertEqual(status_by_id["winner"], ("recommended", 1))
        self.assertEqual(status_by_id["slower-tie"], ("alternative", 2))
        self.assertEqual(status_by_id["unsafe"], ("ineligible", None))

    def test_empty_routes_or_segment_mismatch_raises_route_analysis_error(self) -> None:
        with self.assertRaises(RouteAnalysisError):
            analyze_routes_safety([], cargo_weight_lb=25_000.0)

        bad_route = _make_route_with_weather(
            route_id="bad-sum",
            route_name="Bad Sum",
            segment_weather=[(25.0, _obs())],
            total_duration_minutes=30.0,
        )
        mismatched = replace(bad_route, total_distance_miles=50.0)
        with self.assertRaises(RouteAnalysisError):
            analyze_routes_safety([mismatched], cargo_weight_lb=25_000.0)


@override_settings(ORS_API_KEY="test-ors-api-key", ORS_BASE_URL="https://api.heigit.org")
class EndToEndRouteApiRiskIntegrationTests(APITestCase):
    """End-to-end POST /api/routes/ tests with mocked ORS and Open-Meteo responses."""

    def setUp(self) -> None:
        super().setUp()
        cache.clear()

    def _ors_three_routes_response(self) -> MagicMock:
        # Three distinct routes (~1145 km -> long-route strategy triggers fastest, shortest, recommended)
        r1 = {
            "type": "Feature",
            "id": "route_fast",
            "geometry": {
                "type": "LineString",
                "coordinates": [[-87.6298, 41.8781], [-84.0, 41.5], [-74.0060, 40.7128]],
            },
            "properties": {
                "summary": {"distance": 50.0 * METERS_PER_MILE, "duration": 3600.0},
                "segments": [],
            },
        }
        r2 = {
            "type": "Feature",
            "id": "route_short",
            "geometry": {
                "type": "LineString",
                "coordinates": [[-87.6298, 41.8781], [-83.0, 40.0], [-74.0060, 40.7128]],
            },
            "properties": {
                "summary": {"distance": 45.0 * METERS_PER_MILE, "duration": 3300.0},
                "segments": [],
            },
        }
        r3 = {
            "type": "Feature",
            "id": "route_rec",
            "geometry": {
                "type": "LineString",
                "coordinates": [[-87.6298, 41.8781], [-83.0, 42.3], [-74.0060, 40.7128]],
            },
            "properties": {
                "summary": {"distance": 55.0 * METERS_PER_MILE, "duration": 3900.0},
                "segments": [],
            },
        }
        return [r1, r2, r3]

    def test_missing_and_invalid_cargo_weight_rejected(self) -> None:
        url = reverse("api:truck-routes")
        base = {
            "origin": {"latitude": 41.8781, "longitude": -87.6298},
            "destination": {"latitude": 40.7128, "longitude": -74.0060},
            "departure_time": "2026-12-10T08:00:00-06:00",
        }
        # Missing cargo_weight_lb must be rejected (400)
        resp_missing = self.client.post(url, base, format="json")
        self.assertEqual(resp_missing.status_code, status.HTTP_400_BAD_REQUEST)

        # Null, negative, boolean rejected
        for bad in (None, -1, -0.5, True, False):
            resp = self.client.post(url, {**base, "cargo_weight_lb": bad}, format="json")
            self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

        from api.serializers import RouteRequestSerializer

        for non_finite in (math.nan, math.inf, -math.inf):
            ser = RouteRequestSerializer(data={**base, "cargo_weight_lb": non_finite})
            self.assertFalse(ser.is_valid())

    @patch("services.open_meteo_client.requests.get")
    @patch("services.ors_client.requests.post")
    def test_end_to_end_recommendation_ignores_slider_and_ranks_by_weather_at_eta(
        self, mock_ors_post: MagicMock, mock_om_get: MagicMock
    ) -> None:
        routes = self._ors_three_routes_response()
        mock_ors_post.side_effect = [
            MagicMock(status_code=200, json=MagicMock(return_value={"type": "FeatureCollection", "features": [routes[0]]})),
            MagicMock(status_code=200, json=MagicMock(return_value={"type": "FeatureCollection", "features": [routes[1]]})),
            MagicMock(status_code=200, json=MagicMock(return_value={"type": "FeatureCollection", "features": [routes[2]]})),
        ]

        # Departure is 2026-12-10T14:00:00Z; all route ETAs are within 14:00-15:05Z (first 2 hours).
        # Make route_short (shortest) encounter 46 mph wind at ETA (which with 35,000 lb -> No Travel!),
        # route_fast encounter 38 mph wind (High), and route_rec encounter 12 mph wind (Low) at ETA,
        # while putting extreme 70 mph hurricane wind at slider offset +24h so we verify slider does NOT affect recommendation!
        base_epoch = _epoch(14)
        times = [base_epoch + h * 3600 for h in range(52)]

        def om_side_effect(_url: str, *, params: dict[str, object], **_kwargs: object) -> MagicMock:
            lats = [float(x) for x in str(params["latitude"]).split(",")]
            lons = [float(x) for x in str(params["longitude"]).split(",")]
            items = []
            for lat, _lon in zip(lats, lons):
                winds = [12.0] * len(times)
                if lat < 40.5:
                    # Southern route_short midpoint (40.0) -> 46 mph at ETA (hours 0..2)
                    winds[0] = 46.0
                    winds[1] = 46.0
                    winds[2] = 46.0
                elif 41.0 <= lat <= 41.6:
                    # route_fast midpoint (41.5) -> 38 mph at ETA
                    winds[0] = 38.0
                    winds[1] = 38.0
                    winds[2] = 38.0
                # Put 70 mph wind at offset +24h for ALL points (slider only!)
                winds[24] = 70.0
                items.append(
                    {
                        "latitude": lat,
                        "longitude": -84.0,
                        "hourly_units": {
                            "time": "unixtime",
                            "wind_speed_10m": "mph",
                            "rain": "inch",
                            "showers": "inch",
                            "snowfall": "inch",
                        },
                        "hourly": {
                            "time": times,
                            "wind_speed_10m": winds,
                            "rain": [0.0] * len(times),
                            "showers": [0.0] * len(times),
                            "snowfall": [0.0] * len(times),
                        },
                    }
                )
            resp = MagicMock()
            resp.status_code = 200
            resp.json.return_value = items[0] if len(items) == 1 else items
            return resp

        mock_om_get.side_effect = om_side_effect

        url = reverse("api:truck-routes")
        response = self.client.post(
            url,
            {
                "origin": {"latitude": 41.8781, "longitude": -87.6298},
                "destination": {"latitude": 40.7128, "longitude": -74.0060},
                "departure_time": "2026-12-10T08:00:00-06:00",
                "checkpoint_interval_miles": 25,
                "cargo_weight_lb": 35000,
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        body = response.json()
        self.assertEqual(body["cargo_weight_lb"], 35000.0)
        self.assertEqual(body["checkpoint_interval_miles"], 25)
        self.assertEqual(len(body["forecast_slider"]["frames"]), 49)

        # Verify slider frame 24 reflects 70 mph wind without altering ETA recommendation
        self.assertEqual(body["forecast_slider"]["frames"][24]["observations"][0]["wind_speed_mph"], 70.0)

        rec = body["recommendation"]
        # route_short is excluded due to 46 mph + 35,000 lb -> No Travel!
        # route_rec (Low) beats route_fast (High)!
        self.assertEqual(rec["recommended_route_id"], "route_rec")
        self.assertEqual(rec["ordered_route_ids"], ["route_rec", "route_fast"])
        self.assertEqual(len(rec["ineligible_routes"]), 1)
        self.assertEqual(rec["ineligible_routes"][0]["route_id"], "route_short")
        self.assertTrue(any("No Travel" in r for r in rec["ineligible_routes"][0]["reasons"]))

        # Verify every checkpoint has both weather_at_eta and risk_assessment
        for route in body["routes"]:
            self.assertIn("risk_summary", route)
            self.assertIn("recommendation_status", route)
            for cp in route["checkpoints"]:
                self.assertIn("weather_at_eta", cp)
                self.assertIn("risk_assessment", cp)

    @patch("services.open_meteo_client.requests.get", side_effect=requests.Timeout("om down"))
    @patch("services.ors_client.requests.post")
    def test_weather_failure_returns_routes_with_no_recommendation_and_no_fake_low_risk(
        self, mock_ors_post: MagicMock, _mock_om_get: MagicMock
    ) -> None:
        routes = self._ors_three_routes_response()
        mock_ors_post.side_effect = [
            MagicMock(status_code=200, json=MagicMock(return_value={"type": "FeatureCollection", "features": [routes[0]]})),
            MagicMock(status_code=200, json=MagicMock(return_value={"type": "FeatureCollection", "features": [routes[1]]})),
            MagicMock(status_code=200, json=MagicMock(return_value={"type": "FeatureCollection", "features": [routes[2]]})),
        ]

        url = reverse("api:truck-routes")
        response = self.client.post(
            url,
            {
                "origin": {"latitude": 41.8781, "longitude": -87.6298},
                "destination": {"latitude": 40.7128, "longitude": -74.0060},
                "departure_time": "2026-12-10T08:00:00-06:00",
                "cargo_weight_lb": 25000,
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        body = response.json()
        self.assertEqual(body["route_count"], 3)
        self.assertIsNone(body["recommendation"]["recommended_route_id"])
        self.assertEqual(body["recommendation"]["ordered_route_ids"], [])
        self.assertEqual(len(body["recommendation"]["ineligible_routes"]), 3)

        for route in body["routes"]:
            self.assertEqual(route["recommendation_status"], "ineligible")
            self.assertIsNone(route["recommendation_rank"])
            self.assertFalse(route["risk_summary"]["is_eligible"])
            self.assertIsNone(route["risk_summary"]["average_risk_score"])
            self.assertEqual(route["risk_summary"]["low_risk_miles"], 0.0)
            for cp in route["checkpoints"]:
                self.assertEqual(cp["risk_assessment"]["risk_level"], "DATA_UNAVAILABLE")
                self.assertIsNone(cp["risk_assessment"]["risk_score"])
                self.assertFalse(cp["risk_assessment"]["is_weather_complete"])
                self.assertFalse(cp["risk_assessment"]["is_eligible"])
