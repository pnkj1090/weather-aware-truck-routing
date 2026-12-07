"""Automated tests for the free Open-Meteo HTTP client (mocked HTTP)."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import requests
from django.test import SimpleTestCase

from services.open_meteo_client import (
    OpenMeteoBadResponseError,
    OpenMeteoClient,
    OpenMeteoConnectionError,
    OpenMeteoRateLimitError,
    OpenMeteoTimeoutError,
    OpenMeteoValidationError,
)


def _mock_response(status_code: int, payload: object, *, is_json: bool = True) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    if is_json:
        resp.json.return_value = payload
    else:
        resp.json.side_effect = ValueError("Invalid JSON")
    return resp


class OpenMeteoClientTests(SimpleTestCase):
    """Verify Open-Meteo endpoint, query parameters, batching, and error handling."""

    def setUp(self) -> None:
        super().setUp()
        self.start_utc = datetime(2026, 12, 10, 14, 0, tzinfo=timezone.utc)
        self.end_utc = datetime(2026, 12, 12, 14, 0, tzinfo=timezone.utc)
        self.client = OpenMeteoClient(
            base_url="https://api.open-meteo.com/v1",
            timeout_seconds=10.0,
            batch_size=20,
        )

    @patch("services.open_meteo_client.requests.get")
    def test_single_location_request_parameters_and_dict_response(
        self, mock_get: MagicMock
    ) -> None:
        mock_get.return_value = _mock_response(
            200,
            {"latitude": 41.88, "longitude": -87.63, "hourly": {"time": []}},
        )

        results = self.client.fetch_forecasts(
            [(41.8781, -87.6298)],
            start_hour_utc=self.start_utc,
            end_hour_utc=self.end_utc,
        )

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["latitude"], 41.88)

        args, kwargs = mock_get.call_args
        self.assertEqual(args[0], "https://api.open-meteo.com/v1/forecast")
        params = kwargs["params"]
        self.assertEqual(params["hourly"], "wind_speed_10m,rain,showers,snowfall")
        self.assertEqual(params["wind_speed_unit"], "mph")
        self.assertEqual(params["precipitation_unit"], "inch")
        self.assertEqual(params["timezone"], "UTC")
        self.assertEqual(params["timeformat"], "unixtime")
        self.assertEqual(params["start_hour"], "2026-12-10T14:00")
        self.assertEqual(params["end_hour"], "2026-12-12T14:00")
        self.assertNotIn("apikey", {k.lower() for k in params})
        self.assertNotIn("authorization", {k.lower() for k in kwargs["headers"]})

    @patch("services.open_meteo_client.requests.get")
    def test_multiple_locations_and_batch_splitting(self, mock_get: MagicMock) -> None:
        coords = [(41.0 + i * 0.1, -87.0 - i * 0.1) for i in range(45)]

        def side_effect(_url: str, *, params: dict[str, object], **_kwargs: object) -> MagicMock:
            lats = str(params["latitude"]).split(",")
            if len(lats) == 1:
                return _mock_response(200, {"latitude": float(lats[0]), "hourly": {}})
            return _mock_response(
                200,
                [{"latitude": float(lat), "hourly": {}} for lat in lats],
            )

        mock_get.side_effect = side_effect

        results = self.client.fetch_forecasts(
            coords,
            start_hour_utc=self.start_utc,
            end_hour_utc=self.end_utc,
        )

        self.assertEqual(len(results), 45)
        # 45 coords with batch_size=20 -> 3 HTTP calls: 20, 20, 5
        self.assertEqual(mock_get.call_count, 3)
        batch_sizes = [
            len(str(call.kwargs["params"]["latitude"]).split(","))
            for call in mock_get.call_args_list
        ]
        self.assertEqual(batch_sizes, [20, 20, 5])

    @patch("services.open_meteo_client.requests.get")
    def test_mismatched_multi_location_count_raises_bad_response(
        self, mock_get: MagicMock
    ) -> None:
        mock_get.return_value = _mock_response(200, [{"latitude": 41.0}])
        with self.assertRaises(OpenMeteoBadResponseError):
            self.client.fetch_forecasts(
                [(41.0, -87.0), (42.0, -88.0)],
                start_hour_utc=self.start_utc,
                end_hour_utc=self.end_utc,
            )

    @patch("services.open_meteo_client.requests.get")
    def test_error_handling_429_400_5xx_timeout_connection_and_malformed_json(
        self, mock_get: MagicMock
    ) -> None:
        mock_get.return_value = _mock_response(429, {"error": True})
        with self.assertRaises(OpenMeteoRateLimitError):
            self.client.fetch_forecasts([(41.0, -87.0)], start_hour_utc=self.start_utc, end_hour_utc=self.end_utc)

        mock_get.return_value = _mock_response(400, {"error": True})
        with self.assertRaises(OpenMeteoValidationError):
            self.client.fetch_forecasts([(41.0, -87.0)], start_hour_utc=self.start_utc, end_hour_utc=self.end_utc)

        mock_get.return_value = _mock_response(503, {"error": True})
        with self.assertRaises(OpenMeteoBadResponseError):
            self.client.fetch_forecasts([(41.0, -87.0)], start_hour_utc=self.start_utc, end_hour_utc=self.end_utc)

        mock_get.return_value = _mock_response(200, None, is_json=False)
        with self.assertRaises(OpenMeteoBadResponseError):
            self.client.fetch_forecasts([(41.0, -87.0)], start_hour_utc=self.start_utc, end_hour_utc=self.end_utc)

        mock_get.side_effect = requests.Timeout("timed out")
        with self.assertRaises(OpenMeteoTimeoutError):
            self.client.fetch_forecasts([(41.0, -87.0)], start_hour_utc=self.start_utc, end_hour_utc=self.end_utc)

        mock_get.side_effect = requests.ConnectionError("unreachable")
        with self.assertRaises(OpenMeteoConnectionError):
            self.client.fetch_forecasts([(41.0, -87.0)], start_hour_utc=self.start_utc, end_hour_utc=self.end_utc)
