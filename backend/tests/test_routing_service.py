"""Tests for OpenRouteService HGV truck routing, normalization, and error handling."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import requests
from django.core.cache import cache
from django.test import override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase


def _mock_open_meteo_payload_for_coords(count: int) -> object:
    base_epoch = int(datetime(2026, 12, 10, 14, 0, tzinfo=timezone.utc).timestamp())
    times = [base_epoch + h * 3600 for h in range(72)]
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
            "wind_speed_10m": [12.0] * len(times),
            "rain": [0.02] * len(times),
            "showers": [0.01] * len(times),
            "snowfall": [0.0] * len(times),
        },
    }
    if count <= 1:
        return single
    return [dict(single) for _ in range(count)]


def _mock_open_meteo_get(_url: str, *, params: dict[str, object], **_kwargs: object) -> MagicMock:
    lat_param = str(params.get("latitude", ""))
    count = len([x for x in lat_param.split(",") if x]) if lat_param else 1
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = _mock_open_meteo_payload_for_coords(count)
    return resp


def _mock_response(status_code: int, payload: object, *, is_json: bool = True) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    if is_json:
        resp.json.return_value = payload
    else:
        resp.json.side_effect = ValueError("Invalid JSON")
    return resp


def _make_ors_feature(
    coords: list[list[float]],
    *,
    distance_m: float,
    duration_s: float,
    feature_id: str | None = None,
) -> dict[str, object]:
    feature: dict[str, object] = {
        "type": "Feature",
        "geometry": {
            "type": "LineString",
            "coordinates": coords,
        },
        "properties": {
            "summary": {
                "distance": distance_m,
                "duration": duration_s,
            },
            "segments": [
                {
                    "distance": distance_m,
                    "duration": duration_s,
                    "steps": [
                        {
                            "distance": distance_m,
                            "duration": duration_s,
                            "type": 11,
                            "instruction": "Head east on I-80 E",
                            "name": "I-80 E",
                            "way_points": [0, len(coords) - 1],
                        }
                    ],
                }
            ],
        },
    }
    if feature_id is not None:
        feature["id"] = feature_id
    return feature


# Short corridor (< 100 km straight line: ~47 km)
_SHORT_REQUEST = {
    "origin": {"latitude": 41.8781, "longitude": -87.6298, "label": "Chicago, IL"},
    "destination": {"latitude": 41.5250, "longitude": -88.0817, "label": "Joliet, IL"},
    "departure_time": "2026-12-10T08:00:00-06:00",
    "cargo_weight_lb": 25000,
}

# Long corridor (> 100 km straight line: ~1,145 km)
_LONG_REQUEST = {
    "origin": {"latitude": 41.8781, "longitude": -87.6298, "label": "Chicago, IL"},
    "destination": {"latitude": 40.7128, "longitude": -74.0060, "label": "New York, NY"},
    "departure_time": "2026-12-10T08:00:00-06:00",
    "cargo_weight_lb": 25000,
}

_SHORT_PATH_1 = [[-87.6298, 41.8781], [-87.8500, 41.7000], [-88.0817, 41.5250]]
_SHORT_PATH_2 = [[-87.6298, 41.8781], [-87.9500, 41.8000], [-88.0817, 41.5250]]
_SHORT_PATH_3 = [[-87.6298, 41.8781], [-87.7000, 41.5500], [-88.0817, 41.5250]]

_LONG_PATH_1 = [[-87.6298, 41.8781], [-84.0000, 41.5000], [-74.0060, 40.7128]]
_LONG_PATH_2 = [[-87.6298, 41.8781], [-83.0000, 40.0000], [-74.0060, 40.7128]]
_LONG_PATH_3 = [[-87.6298, 41.8781], [-83.0000, 42.3000], [-74.0060, 40.7128]]


@override_settings(ORS_API_KEY="test-ors-api-key", ORS_BASE_URL="https://api.heigit.org")
class TruckRoutingApiTests(APITestCase):
    """Test POST /api/routes/ and OpenRouteService HGV integration."""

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
    def test_short_route_uses_alternative_routes_and_extracts_three_hgv_routes(
        self, mock_post: MagicMock
    ) -> None:
        mock_post.return_value = _mock_response(
            200,
            {
                "type": "FeatureCollection",
                "features": [
                    _make_ors_feature(_SHORT_PATH_1, distance_m=64373.76, duration_s=2700.5, feature_id="r1"),
                    _make_ors_feature(_SHORT_PATH_2, distance_m=68100.25, duration_s=2850.0, feature_id="r2"),
                    _make_ors_feature(_SHORT_PATH_3, distance_m=71200.50, duration_s=3100.25, feature_id="r3"),
                ],
            },
        )

        url = reverse("api:truck-routes")
        response = self.client.post(url, _SHORT_REQUEST, format="json")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()
        self.assertEqual(data["status"], "success")
        self.assertEqual(data["route_count"], 3)
        self.assertEqual(len(data["routes"]), 3)
        self.assertEqual(data["warnings"], [])
        self.assertNotIn("test-ors-api-key", response.content.decode("utf-8"))

        self.assertEqual(mock_post.call_count, 1)
        args, kwargs = mock_post.call_args
        self.assertEqual(
            args[0],
            "https://api.heigit.org/openrouteservice/v2/directions/driving-hgv/geojson",
        )
        self.assertEqual(kwargs["headers"]["Authorization"], "test-ors-api-key")
        body = kwargs["json"]
        self.assertEqual(body["coordinates"], [[-87.6298, 41.8781], [-88.0817, 41.5250]])
        self.assertEqual(body["preference"], "fastest")
        self.assertTrue(body["instructions"])
        self.assertTrue(body["geometry"])
        self.assertEqual(
            body["alternative_routes"],
            {"target_count": 2, "share_factor": 0.6, "weight_factor": 1.4},
        )
        self.assertEqual(body["options"], {"vehicle_type": "hgv"})

        # Verify unrounded conversion and preserved departure time / baseline flag
        route1 = data["routes"][0]
        self.assertEqual(route1["routing_preference"], "fastest")
        self.assertEqual(route1["total_distance_meters"], 64373.76)
        self.assertAlmostEqual(route1["total_distance_miles"], 64373.76 / 1609.344, places=10)
        self.assertEqual(route1["total_duration_seconds"], 2700.5)
        self.assertAlmostEqual(route1["total_duration_minutes"], 2700.5 / 60.0, places=10)
        self.assertEqual(route1["geometry"]["type"], "LineString")
        self.assertEqual(route1["coordinates"][0], [-87.6298, 41.8781])
        self.assertEqual(route1["departure_time"], "2026-12-10T08:00:00-06:00")
        self.assertFalse(route1["is_traffic_aware"])
        self.assertEqual(len(route1["instructions"]), 1)

    @patch("services.ors_client.requests.post")
    def test_long_route_queries_fastest_shortest_recommended_without_alternative_routes(
        self, mock_post: MagicMock
    ) -> None:
        mock_post.side_effect = [
            _mock_response(
                200,
                {
                    "type": "FeatureCollection",
                    "features": [_make_ors_feature(_LONG_PATH_1, distance_m=1270000.0, duration_s=42000.0)],
                },
            ),
            _mock_response(
                200,
                {
                    "type": "FeatureCollection",
                    "features": [_make_ors_feature(_LONG_PATH_2, distance_m=1240000.0, duration_s=45000.0)],
                },
            ),
            _mock_response(
                200,
                {
                    "type": "FeatureCollection",
                    "features": [_make_ors_feature(_LONG_PATH_3, distance_m=1290000.0, duration_s=43000.0)],
                },
            ),
        ]

        url = reverse("api:truck-routes")
        response = self.client.post(url, _LONG_REQUEST, format="json")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()
        self.assertEqual(data["route_count"], 3)
        self.assertEqual(mock_post.call_count, 3)

        prefs = [call.kwargs["json"]["preference"] for call in mock_post.call_args_list]
        self.assertEqual(prefs, ["fastest", "shortest", "recommended"])
        for call in mock_post.call_args_list:
            self.assertNotIn("alternative_routes", call.kwargs["json"])
            self.assertEqual(call.kwargs["json"]["options"], {"vehicle_type": "hgv"})

        self.assertEqual(
            [r["routing_preference"] for r in data["routes"]],
            ["fastest", "shortest", "recommended"],
        )

    @patch("services.ors_client.requests.post")
    def test_short_line_exceeding_road_distance_limit_falls_back_to_three_preferences(
        self, mock_post: MagicMock
    ) -> None:
        mock_post.side_effect = [
            _mock_response(
                400,
                {"error": {"code": 2004, "message": "Alternative routes distance limit of 100 km exceeded."}},
            ),
            _mock_response(
                200,
                {"type": "FeatureCollection", "features": [_make_ors_feature(_SHORT_PATH_1, distance_m=112000.0, duration_s=4500.0)]},
            ),
            _mock_response(
                200,
                {"type": "FeatureCollection", "features": [_make_ors_feature(_SHORT_PATH_2, distance_m=108000.0, duration_s=4800.0)]},
            ),
            _mock_response(
                200,
                {"type": "FeatureCollection", "features": [_make_ors_feature(_SHORT_PATH_3, distance_m=115000.0, duration_s=4600.0)]},
            ),
        ]

        url = reverse("api:truck-routes")
        response = self.client.post(url, _SHORT_REQUEST, format="json")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()
        self.assertEqual(data["route_count"], 3)
        self.assertTrue(any("100 km" in w for w in data["warnings"]))

    @patch("services.ors_client.requests.post")
    def test_deduplicates_routes_and_warns_without_fabricating_when_fewer_than_three(
        self, mock_post: MagicMock
    ) -> None:
        mock_post.side_effect = [
            _mock_response(
                200,
                {
                    "type": "FeatureCollection",
                    "features": [
                        _make_ors_feature(_LONG_PATH_1, distance_m=1270000.0, duration_s=42000.0),
                    ],
                },
            ),
            _mock_response(
                200,
                {
                    "type": "FeatureCollection",
                    "features": [
                        # Duplicate geometry of fastest
                        _make_ors_feature(_LONG_PATH_1, distance_m=1270000.0, duration_s=42000.0),
                    ],
                },
            ),
            _mock_response(
                200,
                {
                    "type": "FeatureCollection",
                    "features": [
                        _make_ors_feature(_LONG_PATH_2, distance_m=1290000.0, duration_s=43000.0),
                    ],
                },
            ),
        ]

        url = reverse("api:truck-routes")
        response = self.client.post(url, _LONG_REQUEST, format="json")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()
        self.assertEqual(data["route_count"], 2)
        self.assertEqual(len(data["routes"]), 2)
        self.assertEqual(len(data["warnings"]), 1)
        self.assertIn("2 distinct HGV truck route", data["warnings"][0])

    @patch("services.ors_client.requests.post")
    def test_missing_geometry_in_feature_returns_502(self, mock_post: MagicMock) -> None:
        mock_post.return_value = _mock_response(
            200,
            {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "geometry": None,
                        "properties": {"summary": {"distance": 1000, "duration": 60}},
                    }
                ],
            },
        )

        url = reverse("api:truck-routes")
        response = self.client.post(url, _LONG_REQUEST, format="json")
        self.assertEqual(response.status_code, status.HTTP_502_BAD_GATEWAY)
        self.assertEqual(response.json()["error_code"], "ors_bad_response")

    @patch("services.ors_client.requests.post")
    def test_no_routes_available_returns_404(self, mock_post: MagicMock) -> None:
        mock_post.return_value = _mock_response(200, {"type": "FeatureCollection", "features": []})

        url = reverse("api:truck-routes")
        response = self.client.post(url, _LONG_REQUEST, format="json")
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(response.json()["error_code"], "no_routes_found")

    def test_request_validation_rejects_invalid_payloads(self) -> None:
        url = reverse("api:truck-routes")
        invalid_payloads = [
            {"origin": _LONG_REQUEST["origin"], "departure_time": "2026-12-10T08:00:00Z"},
            {
                "origin": {"latitude": 95.0, "longitude": -87.6298},
                "destination": _LONG_REQUEST["destination"],
                "departure_time": "2026-12-10T08:00:00Z",
            },
            {
                "origin": _LONG_REQUEST["origin"],
                "destination": _LONG_REQUEST["origin"],
                "departure_time": "2026-12-10T08:00:00Z",
            },
            {
                "origin": _LONG_REQUEST["origin"],
                "destination": _LONG_REQUEST["destination"],
                "departure_time": "2026-12-10T08:00:00",
            },
        ]
        for payload in invalid_payloads:
            with self.subTest(payload=payload):
                response = self.client.post(url, payload, format="json")
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    @override_settings(ORS_API_KEY="")
    def test_missing_api_key_returns_503(self) -> None:
        url = reverse("api:truck-routes")
        response = self.client.post(url, _LONG_REQUEST, format="json")
        self.assertEqual(response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertEqual(response.json()["error_code"], "ors_not_configured")

    @patch("services.ors_client.requests.post")
    def test_error_handling_401_403_429_5xx_timeout_and_malformed_json(
        self, mock_post: MagicMock
    ) -> None:
        url = reverse("api:truck-routes")

        for http_code, expected_status, expected_err in (
            (401, status.HTTP_502_BAD_GATEWAY, "ors_authentication_failed"),
            (403, status.HTTP_502_BAD_GATEWAY, "ors_authentication_failed"),
            (429, status.HTTP_429_TOO_MANY_REQUESTS, "ors_rate_limited"),
            (502, status.HTTP_502_BAD_GATEWAY, "ors_bad_response"),
        ):
            with self.subTest(http_code=http_code):
                mock_post.return_value = _mock_response(http_code, {"error": "Provider failure"})
                resp = self.client.post(url, _LONG_REQUEST, format="json")
                self.assertEqual(resp.status_code, expected_status)
                self.assertEqual(resp.json()["error_code"], expected_err)
                self.assertNotIn("test-ors-api-key", resp.content.decode("utf-8"))

        mock_post.return_value = _mock_response(200, None, is_json=False)
        resp_json = self.client.post(url, _LONG_REQUEST, format="json")
        self.assertEqual(resp_json.status_code, status.HTTP_502_BAD_GATEWAY)
        self.assertEqual(resp_json.json()["error_code"], "ors_bad_response")

        mock_post.side_effect = requests.Timeout("timeout")
        resp_timeout = self.client.post(url, _LONG_REQUEST, format="json")
        self.assertEqual(resp_timeout.status_code, status.HTTP_504_GATEWAY_TIMEOUT)
        self.assertEqual(resp_timeout.json()["error_code"], "ors_timeout")
