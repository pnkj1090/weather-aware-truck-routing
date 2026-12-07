"""Tests for HeiGIT Pelias location autocomplete API with mocked HTTP responses."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import requests
from django.test import override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase


def _mock_response(status_code: int, payload: object, *, is_json: bool = True) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    if is_json:
        resp.json.return_value = payload
    else:
        resp.json.side_effect = ValueError("Invalid JSON")
    return resp


@override_settings(ORS_API_KEY="test-ors-api-key", ORS_BASE_URL="https://api.heigit.org")
class GeocodingApiTests(APITestCase):
    """Test /api/locations/autocomplete/ with mocked HeiGIT Pelias responses."""

    @patch("services.ors_client.requests.get")
    def test_valid_autocomplete_returns_multiple_suggestions(
        self, mock_get: MagicMock
    ) -> None:
        mock_get.return_value = _mock_response(
            200,
            {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [-87.65005, 41.85003]},
                        "properties": {
                            "gid": "whosonfirst:locality:85940195",
                            "layer": "locality",
                            "name": "Chicago",
                            "label": "Chicago, IL, USA",
                            "country": "United States",
                            "region": "Illinois",
                            "region_a": "IL",
                            "locality": "Chicago",
                        },
                    },
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [-87.6356, 41.50615]},
                        "properties": {
                            "gid": "whosonfirst:locality:85940200",
                            "layer": "locality",
                            "name": "Chicago Heights",
                            "label": "Chicago Heights, IL, USA",
                            "country": "United States",
                            "region": "Illinois",
                            "region_a": "IL",
                            "locality": "Chicago Heights",
                        },
                    },
                ],
            },
        )

        url = reverse("api:location-autocomplete")
        response = self.client.get(url, {"q": "Chicago", "limit": 5})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        body = response.json()
        self.assertEqual(body["status"], "success")
        self.assertEqual(body["count"], 2)

        first = body["suggestions"][0]
        self.assertEqual(first["location_id"], "whosonfirst:locality:85940195")
        self.assertEqual(first["label"], "Chicago, IL, USA")
        self.assertAlmostEqual(first["latitude"], 41.85003)
        self.assertAlmostEqual(first["longitude"], -87.65005)
        self.assertEqual(first["address"]["region_a"], "IL")
        self.assertNotIn("test-ors-api-key", response.content.decode("utf-8"))

        args, kwargs = mock_get.call_args
        self.assertEqual(args[0], "https://api.heigit.org/pelias/v1/autocomplete")
        self.assertEqual(kwargs["params"], {"text": "Chicago", "size": 5})
        self.assertEqual(kwargs["headers"]["Authorization"], "test-ors-api-key")

    @patch("services.ors_client.requests.get")
    def test_autocomplete_handles_empty_suggestions(self, mock_get: MagicMock) -> None:
        mock_get.return_value = _mock_response(200, {"type": "FeatureCollection", "features": []})

        url = reverse("api:location-autocomplete")
        response = self.client.get(url, {"q": "ZzzNonexistent", "limit": 5})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.json()["count"], 0)
        self.assertEqual(response.json()["suggestions"], [])

    def test_autocomplete_rejects_invalid_queries(self) -> None:
        url = reverse("api:location-autocomplete")
        for params in (
            {},
            {"q": ""},
            {"q": "a"},
            {"q": "Chicago", "limit": 0},
            {"q": "Chicago", "limit": 6},
        ):
            with self.subTest(params=params):
                response = self.client.get(url, params)
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertEqual(response.json()["status"], "error")

    @patch("services.ors_client.requests.get")
    def test_autocomplete_rejects_feature_with_missing_coordinates(
        self, mock_get: MagicMock
    ) -> None:
        mock_get.return_value = _mock_response(
            200,
            {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "geometry": None,
                        "properties": {"gid": "id:1", "label": "Broken Place"},
                    }
                ],
            },
        )

        url = reverse("api:location-autocomplete")
        response = self.client.get(url, {"q": "Broken"})
        self.assertEqual(response.status_code, status.HTTP_502_BAD_GATEWAY)
        self.assertEqual(response.json()["error_code"], "ors_bad_response")

    @override_settings(ORS_API_KEY="")
    def test_missing_api_key_returns_503(self) -> None:
        url = reverse("api:location-autocomplete")
        response = self.client.get(url, {"q": "Chicago"})
        self.assertEqual(response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertEqual(response.json()["error_code"], "ors_not_configured")

    @patch("services.ors_client.requests.get")
    def test_provider_errors_are_mapped_cleanly(self, mock_get: MagicMock) -> None:
        url = reverse("api:location-autocomplete")

        mock_get.return_value = _mock_response(401, {"error": "Unauthorized"})
        r_401 = self.client.get(url, {"q": "Chicago"})
        self.assertEqual(r_401.status_code, status.HTTP_502_BAD_GATEWAY)
        self.assertEqual(r_401.json()["error_code"], "ors_authentication_failed")

        mock_get.return_value = _mock_response(429, {"error": "Rate limit exceeded"})
        r_429 = self.client.get(url, {"q": "Chicago"})
        self.assertEqual(r_429.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertEqual(r_429.json()["error_code"], "ors_rate_limited")

        mock_get.return_value = _mock_response(503, {"error": "Service unavailable"})
        r_5xx = self.client.get(url, {"q": "Chicago"})
        self.assertEqual(r_5xx.status_code, status.HTTP_502_BAD_GATEWAY)
        self.assertEqual(r_5xx.json()["error_code"], "ors_bad_response")

        mock_get.side_effect = requests.Timeout("timed out")
        r_timeout = self.client.get(url, {"q": "Chicago"})
        self.assertEqual(r_timeout.status_code, status.HTTP_504_GATEWAY_TIMEOUT)
        self.assertEqual(r_timeout.json()["error_code"], "ors_timeout")
