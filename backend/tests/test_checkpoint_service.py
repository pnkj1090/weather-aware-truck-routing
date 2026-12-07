"""Comprehensive tests for checkpoint generation, geometry interpolation, ETAs, and API integration."""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from services.checkpoint_service import (
    METERS_PER_MILE,
    CheckpointGenerationError,
    _haversine_meters,
    _spherical_interpolate,
    generate_route_checkpoints,
)
from services.routing_service import (
    NormalizedRoute,
    RouteInstruction,
    RouteSegmentSummary,
)


def _build_route(
    *,
    route_id: str = "route-test",
    coordinates: list[list[float]],
    total_distance_miles: float,
    total_duration_seconds: float,
    instructions: list[RouteInstruction] | None = None,
    segments: list[RouteSegmentSummary] | None = None,
    departure_time: str = "2026-12-10T08:00:00-06:00",
) -> NormalizedRoute:
    total_distance_meters = total_distance_miles * METERS_PER_MILE
    return NormalizedRoute(
        route_id=route_id,
        route_name="Test HGV Route",
        routing_preference="fastest",
        total_distance_meters=total_distance_meters,
        total_distance_miles=total_distance_miles,
        total_duration_seconds=total_duration_seconds,
        total_duration_minutes=total_duration_seconds / 60.0,
        geometry={"type": "LineString", "coordinates": coordinates},
        coordinates=coordinates,
        segments=segments or [],
        instructions=instructions or [],
        departure_time=departure_time,
        is_traffic_aware=False,
    )


class CheckpointIntervalTests(SimpleTestCase):
    """Test 10, 25, and 50 mile intervals and boundary route lengths."""

    def test_10_25_50_mile_intervals_with_incomplete_final_segment(self) -> None:
        # Straight east-west line along equator (~1 degree lon ~ 69.17 miles)
        coords = [[0.0, 0.0], [1.0, 0.0]]
        route = _build_route(
            coordinates=coords,
            total_distance_miles=62.5,
            total_duration_seconds=3600.0,
        )

        cp_10 = generate_route_checkpoints(route, checkpoint_interval_miles=10)
        self.assertEqual(
            [cp.distance_from_origin_miles for cp in cp_10],
            [10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 62.5],
        )
        self.assertEqual(
            [cp.segment_distance_miles for cp in cp_10],
            [10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 2.5],
        )
        self.assertAlmostEqual(sum(cp.segment_distance_miles for cp in cp_10), 62.5, places=9)

        cp_25 = generate_route_checkpoints(route, checkpoint_interval_miles=25)
        self.assertEqual(
            [cp.distance_from_origin_miles for cp in cp_25],
            [25.0, 50.0, 62.5],
        )
        self.assertEqual(
            [cp.segment_distance_miles for cp in cp_25],
            [25.0, 25.0, 12.5],
        )

        cp_50 = generate_route_checkpoints(route, checkpoint_interval_miles=50)
        self.assertEqual(
            [cp.distance_from_origin_miles for cp in cp_50],
            [50.0, 62.5],
        )
        self.assertEqual(
            [cp.segment_distance_miles for cp in cp_50],
            [50.0, 12.5],
        )

    def test_short_route_shorter_than_interval_returns_single_destination_checkpoint(self) -> None:
        route = _build_route(
            coordinates=[[-87.6298, 41.8781], [-87.7500, 41.8000]],
            total_distance_miles=12.4,
            total_duration_seconds=900.0,
        )
        checkpoints = generate_route_checkpoints(route, checkpoint_interval_miles=25)
        self.assertEqual(len(checkpoints), 1)
        self.assertEqual(checkpoints[0].sequence_number, 1)
        self.assertEqual(checkpoints[0].distance_from_origin_miles, 12.4)
        self.assertEqual(checkpoints[0].segment_distance_miles, 12.4)
        self.assertAlmostEqual(checkpoints[0].latitude, 41.8000, places=5)
        self.assertAlmostEqual(checkpoints[0].longitude, -87.7500, places=5)

    def test_route_exact_multiple_or_equal_to_interval_avoids_duplicate_destination(self) -> None:
        # Exactly equal to 25 miles
        route_25 = _build_route(
            coordinates=[[0.0, 0.0], [0.5, 0.0]],
            total_distance_miles=25.0,
            total_duration_seconds=1800.0,
        )
        cp_25 = generate_route_checkpoints(route_25, checkpoint_interval_miles=25)
        self.assertEqual(len(cp_25), 1)
        self.assertEqual(cp_25[0].distance_from_origin_miles, 25.0)

        # Exact multiple: 50 miles with 25-mile interval -> 25 and 50 only
        route_50 = _build_route(
            coordinates=[[0.0, 0.0], [1.0, 0.0]],
            total_distance_miles=50.0,
            total_duration_seconds=3600.0,
        )
        cp_50 = generate_route_checkpoints(route_50, checkpoint_interval_miles=25)
        self.assertEqual(len(cp_50), 2)
        self.assertEqual([cp.distance_from_origin_miles for cp in cp_50], [25.0, 50.0])
        self.assertEqual([cp.segment_distance_miles for cp in cp_50], [25.0, 25.0])


class CheckpointGeometryAndDistanceTests(SimpleTestCase):
    """Test geometry interpolation, multi-bend paths, duplicate coords, and distance reconciliation."""

    def test_bent_route_places_checkpoints_on_actual_geometry_legs(self) -> None:
        # L-shaped route: (0,0) -> (1,0) [east] -> (1,1) [north]
        # Equal leg lengths (~69.17 miles each); midpoint (50% of 100 miles = 50 mi) must be at the corner (1, 0)!
        coords = [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0]]
        route = _build_route(
            coordinates=coords,
            total_distance_miles=100.0,
            total_duration_seconds=5400.0,
        )
        checkpoints = generate_route_checkpoints(route, checkpoint_interval_miles=50)

        self.assertEqual(len(checkpoints), 2)
        corner_cp = checkpoints[0]
        self.assertAlmostEqual(corner_cp.latitude, 0.0, places=3)
        self.assertAlmostEqual(corner_cp.longitude, 1.0, places=3)
        self.assertEqual(checkpoints[1].latitude, 1.0)
        self.assertEqual(checkpoints[1].longitude, 1.0)

    def test_long_route_uses_spherical_interpolation(self) -> None:
        # High-latitude long great-circle segment where SLERP deviates noticeably from naive linear midpoint
        p1 = (60.0, -100.0)
        p2 = (60.0, 20.0)
        expected_mid_lat, expected_mid_lon = _spherical_interpolate(p1[0], p1[1], p2[0], p2[1], 0.5)
        self.assertGreater(expected_mid_lat, 70.0)  # Great circle arches poleward

        total_miles = _haversine_meters(p1[0], p1[1], p2[0], p2[1]) / METERS_PER_MILE
        route = _build_route(
            coordinates=[[p1[1], p1[0]], [p2[1], p2[0]]],
            total_distance_miles=total_miles,
            total_duration_seconds=10000.0,
        )
        checkpoints = generate_route_checkpoints(route, checkpoint_interval_miles=50)
        # Verify an interior checkpoint follows great-circle latitude (> 60 deg) rather than flat 60 deg
        mid_cp = checkpoints[len(checkpoints) // 2]
        self.assertGreater(mid_cp.latitude, 65.0)

    def test_handles_duplicate_consecutive_coordinates_and_summary_discrepancy(self) -> None:
        coords = [
            [-87.6298, 41.8781],
            [-87.6298, 41.8781],  # duplicate vertex
            [-86.9000, 41.8781],
            [-86.9000, 41.8781],  # duplicate vertex
            [-86.1581, 41.8781],
        ]
        # Authoritative summary distance slightly differs (~2% higher) from straight Haversine length
        raw_geom_miles = (
            _haversine_meters(41.8781, -87.6298, 41.8781, -86.9000)
            + _haversine_meters(41.8781, -86.9000, 41.8781, -86.1581)
        ) / METERS_PER_MILE
        auth_miles = raw_geom_miles * 1.02

        route = _build_route(
            coordinates=coords,
            total_distance_miles=auth_miles,
            total_duration_seconds=4200.0,
        )
        checkpoints = generate_route_checkpoints(route, checkpoint_interval_miles=25)
        self.assertAlmostEqual(
            sum(cp.segment_distance_miles for cp in checkpoints),
            auth_miles,
            places=8,
        )
        self.assertAlmostEqual(checkpoints[-1].distance_from_origin_miles, auth_miles, places=8)

    def test_rejects_invalid_geometry_zero_length_and_invalid_inputs(self) -> None:
        # Fewer than 2 coordinates
        with self.assertRaises(CheckpointGenerationError):
            generate_route_checkpoints(
                _build_route(coordinates=[[-87.6, 41.8]], total_distance_miles=10.0, total_duration_seconds=600.0),
                checkpoint_interval_miles=10,
            )

        # All coordinates identical (zero-length geometry)
        with self.assertRaises(CheckpointGenerationError):
            generate_route_checkpoints(
                _build_route(
                    coordinates=[[-87.6, 41.8], [-87.6, 41.8]],
                    total_distance_miles=10.0,
                    total_duration_seconds=600.0,
                ),
                checkpoint_interval_miles=10,
            )

        # Out-of-range coordinate
        with self.assertRaises(CheckpointGenerationError):
            generate_route_checkpoints(
                _build_route(
                    coordinates=[[-87.6, 95.0], [-86.0, 41.0]],
                    total_distance_miles=10.0,
                    total_duration_seconds=600.0,
                ),
                checkpoint_interval_miles=10,
            )

        # Zero total distance
        with self.assertRaises(CheckpointGenerationError):
            generate_route_checkpoints(
                _build_route(
                    coordinates=[[-87.6, 41.8], [-86.0, 41.0]],
                    total_distance_miles=0.0,
                    total_duration_seconds=600.0,
                ),
                checkpoint_interval_miles=10,
            )

        # Invalid interval & naive timestamp
        valid_route = _build_route(
            coordinates=[[-87.6, 41.8], [-86.0, 41.0]],
            total_distance_miles=50.0,
            total_duration_seconds=3000.0,
        )
        with self.assertRaises(CheckpointGenerationError):
            generate_route_checkpoints(valid_route, checkpoint_interval_miles=15)
        with self.assertRaises(CheckpointGenerationError):
            generate_route_checkpoints(
                valid_route,
                checkpoint_interval_miles=25,
                departure_time="2026-12-10T08:00:00",
            )


class CheckpointEtaTests(SimpleTestCase):
    """Test step-based duration interpolation, fallback behavior, and timezone UTC conversion."""

    def test_step_interpolated_eta_across_multiple_segments_and_instructions(self) -> None:
        # 50 miles total = 80467.2 meters.
        # Segment 1 (first 25 mi = 40233.6 m): slow urban driving taking 2400s across 2 steps
        # Segment 2 (next 25 mi = 40233.6 m): fast highway taking 1200s
        half_m = 25.0 * METERS_PER_MILE
        instructions = [
            RouteInstruction("Turn onto local road", half_m * 0.5, 1200.0, "Local St", 1, [0, 1]),
            RouteInstruction("Merge onto highway", half_m * 0.5, 1200.0, "Ramp", 2, [1, 2]),
            RouteInstruction("Continue on I-80", half_m, 1200.0, "I-80", 3, [2, 3]),
        ]
        # Total summary duration slightly differs (3636s vs 3600s -> scaled by 1.01x)
        route = _build_route(
            coordinates=[[0.0, 0.0], [0.25, 0.0], [0.5, 0.0], [1.0, 0.0]],
            total_distance_miles=50.0,
            total_duration_seconds=3636.0,
            instructions=instructions,
            departure_time="2026-12-10T08:00:00-06:00",  # 14:00:00Z
        )

        checkpoints = generate_route_checkpoints(route, checkpoint_interval_miles=25)
        self.assertEqual(len(checkpoints), 2)
        self.assertEqual(checkpoints[0].eta_method, "step_interpolated")
        self.assertEqual(checkpoints[1].eta_method, "step_interpolated")

        # 25-mile checkpoint should be 2400 * (3636 / 3600) = 2424.0s (NOT half of 3636!)
        self.assertAlmostEqual(checkpoints[0].cumulative_duration_seconds, 2424.0, places=6)
        self.assertEqual(checkpoints[0].estimated_arrival_time, "2026-12-10T14:40:24Z")

        # Final checkpoint must match departure UTC + total duration = 14:00:00Z + 3636s = 15:00:36Z
        self.assertAlmostEqual(checkpoints[1].cumulative_duration_seconds, 3636.0, places=6)
        self.assertEqual(checkpoints[1].estimated_arrival_time, "2026-12-10T15:00:36Z")

    def test_proportional_fallback_when_steps_missing_or_inconsistent(self) -> None:
        # Case 1: Empty instructions -> proportional fallback
        route_no_steps = _build_route(
            coordinates=[[0.0, 0.0], [1.0, 0.0]],
            total_distance_miles=50.0,
            total_duration_seconds=3600.0,
            instructions=[],
            departure_time="2026-12-10T08:00:00-06:00",
        )
        cp_no_steps = generate_route_checkpoints(route_no_steps, checkpoint_interval_miles=25)
        self.assertEqual(cp_no_steps[0].eta_method, "proportional_distance_fallback")
        self.assertAlmostEqual(cp_no_steps[0].cumulative_duration_seconds, 1800.0, places=6)
        self.assertEqual(cp_no_steps[0].estimated_arrival_time, "2026-12-10T14:30:00Z")
        self.assertEqual(cp_no_steps[1].estimated_arrival_time, "2026-12-10T15:00:00Z")

        # Case 2: Inconsistent step distances (steps sum to only 50% of summary distance) -> fallback
        inconsistent_steps = [
            RouteInstruction("Broken step", 25.0 * METERS_PER_MILE, 1800.0, "Rd", 1, [0, 1]),
        ]
        route_inconsistent = _build_route(
            coordinates=[[0.0, 0.0], [1.0, 0.0]],
            total_distance_miles=50.0,
            total_duration_seconds=3600.0,
            instructions=inconsistent_steps,
            departure_time="2026-12-10T08:00:00-06:00",
        )
        cp_inconsistent = generate_route_checkpoints(route_inconsistent, checkpoint_interval_miles=25)
        self.assertEqual(cp_inconsistent[0].eta_method, "proportional_distance_fallback")
        self.assertEqual(cp_inconsistent[1].eta_method, "proportional_distance_fallback")

        # Case 3: Negative step duration -> fallback
        negative_step = [
            RouteInstruction("Bad duration", 50.0 * METERS_PER_MILE, -10.0, "Rd", 1, [0, 1]),
        ]
        route_neg = _build_route(
            coordinates=[[0.0, 0.0], [1.0, 0.0]],
            total_distance_miles=50.0,
            total_duration_seconds=3600.0,
            instructions=negative_step,
            departure_time="2026-12-10T08:00:00-06:00",
        )
        cp_neg = generate_route_checkpoints(route_neg, checkpoint_interval_miles=25)
        self.assertEqual(cp_neg[0].eta_method, "proportional_distance_fallback")

    def test_destination_eta_matches_departure_plus_duration_across_timezones(self) -> None:
        route = _build_route(
            coordinates=[[0.0, 0.0], [1.0, 0.0]],
            total_distance_miles=50.0,
            total_duration_seconds=5400.0,
            departure_time="2026-12-10T18:30:00+05:30",  # 13:00:00Z
        )
        checkpoints = generate_route_checkpoints(route, checkpoint_interval_miles=25)
        expected_final_dt = datetime.fromisoformat("2026-12-10T18:30:00+05:30").astimezone(
            timezone.utc
        ) + timedelta(seconds=5400.0)
        self.assertEqual(
            checkpoints[-1].estimated_arrival_time,
            expected_final_dt.isoformat().replace("+00:00", "Z"),
        )


def _mock_ors_response(features: list[dict[str, object]]) -> MagicMock:
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {"type": "FeatureCollection", "features": features}
    return resp


def _mock_open_meteo_get(_url: str, *, params: dict[str, object], **_kwargs: object) -> MagicMock:
    base_epoch = int(datetime(2026, 12, 10, 14, 0, tzinfo=timezone.utc).timestamp())
    times = [base_epoch + h * 3600 for h in range(72)]
    lat_param = str(params.get("latitude", ""))
    count = len([x for x in lat_param.split(",") if x]) if lat_param else 1
    single = {
        "latitude": 41.8,
        "longitude": -87.6,
        "hourly_units": {
            "time": "unixtime",
            "wind_speed_10m": "mph",
            "rain": "inch",
            "showers": "inch",
            "snowfall": "inch",
        },
        "hourly": {
            "time": times,
            "wind_speed_10m": [10.0] * len(times),
            "rain": [0.0] * len(times),
            "showers": [0.0] * len(times),
            "snowfall": [0.0] * len(times),
        },
    }
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = single if count <= 1 else [dict(single) for _ in range(count)]
    return resp


@override_settings(ORS_API_KEY="test-ors-api-key", ORS_BASE_URL="https://api.heigit.org")
class RouteApiCheckpointIntegrationTests(APITestCase):
    """Test POST /api/routes/ checkpoint intervals, cargo weight validation, and responses."""

    def setUp(self) -> None:
        super().setUp()
        cache.clear()
        self._om_patcher = patch(
            "services.open_meteo_client.requests.get",
            side_effect=_mock_open_meteo_get,
        )
        self._om_patcher.start()
        self.addCleanup(self._om_patcher.stop)

    @patch("services.ors_client.requests.post")
    def test_default_25_mile_interval_and_cargo_weight_not_passed_to_ors(
        self, mock_post: MagicMock
    ) -> None:
        dist_m = 62.5 * METERS_PER_MILE
        mock_post.return_value = _mock_ors_response(
            [
                {
                    "type": "Feature",
                    "id": "route_1",
                    "geometry": {
                        "type": "LineString",
                        "coordinates": [[-87.6298, 41.8781], [-88.0817, 41.5250]],
                    },
                    "properties": {
                        "summary": {"distance": dist_m, "duration": 5400.0},
                        "segments": [
                            {
                                "distance": dist_m,
                                "duration": 5400.0,
                                "steps": [
                                    {
                                        "distance": dist_m,
                                        "duration": 5400.0,
                                        "type": 11,
                                        "instruction": "Head southwest",
                                        "name": "I-55 S",
                                        "way_points": [0, 1],
                                    }
                                ],
                            }
                        ],
                    },
                }
            ]
        )

        url = reverse("api:truck-routes")
        payload = {
            "origin": {"latitude": 41.8781, "longitude": -87.6298, "label": "Chicago, IL"},
            "destination": {"latitude": 41.5250, "longitude": -88.0817, "label": "Joliet, IL"},
            "departure_time": "2026-12-10T08:00:00-06:00",
            "cargo_weight_lb": 32000,
        }
        response = self.client.post(url, payload, format="json")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        body = response.json()
        self.assertEqual(body["checkpoint_interval_miles"], 25)
        self.assertEqual(body["cargo_weight_lb"], 32000.0)
        self.assertEqual(body["route_count"], 1)

        route = body["routes"][0]
        self.assertEqual(len(route["checkpoints"]), 3)
        self.assertEqual(
            [cp["distance_from_origin_miles"] for cp in route["checkpoints"]],
            [25.0, 50.0, 62.5],
        )
        self.assertEqual(route["checkpoints"][0]["checkpoint_id"], "route_1_cp_1")
        self.assertEqual(route["checkpoints"][0]["eta_method"], "step_interpolated")

        # Verify cargo_weight_lb was NEVER passed to ORS
        for call in mock_post.call_args_list:
            ors_json = call.kwargs["json"]
            self.assertEqual(ors_json["options"], {"vehicle_type": "hgv"})
            self.assertNotIn("weight", ors_json["options"])
            self.assertNotIn("cargo_weight_lb", ors_json)

    @patch("services.ors_client.requests.post")
    def test_custom_10_mile_interval_applied_to_all_routes(self, mock_post: MagicMock) -> None:
        dist_m = 30.0 * METERS_PER_MILE
        features = [
            {
                "type": "Feature",
                "id": f"r_{idx}",
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[-87.6298, 41.8781], [-87.7 - idx * 0.05, 41.7], [-88.0817, 41.5250]],
                },
                "properties": {
                    "summary": {"distance": dist_m, "duration": 2700.0},
                    "segments": [],
                },
            }
            for idx in range(1, 4)
        ]
        mock_post.return_value = _mock_ors_response(features)

        url = reverse("api:truck-routes")
        payload = {
            "origin": {"latitude": 41.8781, "longitude": -87.6298},
            "destination": {"latitude": 41.5250, "longitude": -88.0817},
            "departure_time": "2026-12-10T08:00:00-06:00",
            "checkpoint_interval_miles": 10,
            "cargo_weight_lb": 25000,
        }
        response = self.client.post(url, payload, format="json")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        body = response.json()
        self.assertEqual(body["checkpoint_interval_miles"], 10)
        self.assertEqual(body["route_count"], 3)
        for route in body["routes"]:
            self.assertEqual(
                [cp["distance_from_origin_miles"] for cp in route["checkpoints"]],
                [10.0, 20.0, 30.0],
            )
            self.assertEqual(route["checkpoints"][0]["eta_method"], "proportional_distance_fallback")

    def test_rejects_invalid_checkpoint_intervals_and_cargo_weights(self) -> None:
        url = reverse("api:truck-routes")
        base_payload = {
            "origin": {"latitude": 41.8781, "longitude": -87.6298},
            "destination": {"latitude": 41.5250, "longitude": -88.0817},
            "departure_time": "2026-12-10T08:00:00-06:00",
            "cargo_weight_lb": 25000,
        }

        for bad_interval in (0, 15, 30, -25, True, "fast"):
            with self.subTest(bad_interval=bad_interval):
                resp = self.client.post(
                    url,
                    {**base_payload, "checkpoint_interval_miles": bad_interval},
                    format="json",
                )
                self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

        for bad_weight in (-1, -0.01, True, False, "heavy"):
            with self.subTest(bad_weight=bad_weight):
                resp = self.client.post(
                    url,
                    {**base_payload, "cargo_weight_lb": bad_weight},
                    format="json",
                )
                self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

        # Also test non-finite float via serializer directly since JSON disallows NaN/Inf by default
        from api.serializers import RouteRequestSerializer

        for non_finite in (math.nan, math.inf, -math.inf):
            serializer = RouteRequestSerializer(
                data={**base_payload, "cargo_weight_lb": non_finite}
            )
            self.assertFalse(serializer.is_valid())
