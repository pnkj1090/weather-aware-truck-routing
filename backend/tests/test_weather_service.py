"""Comprehensive tests for Open-Meteo normalization, ETA matching, 49-frame slider, caching, and API integration."""

from __future__ import annotations

import math
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import requests
from django.core.cache import cache
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from services.checkpoint_service import METERS_PER_MILE, generate_route_checkpoints
from services.open_meteo_client import OpenMeteoClient
from services.routing_service import NormalizedRoute
from services.weather_service import (
    WeatherNormalizationError,
    attach_weather_to_routes,
    fetch_forecasts_for_coordinates,
    match_weather_at_timestamp,
    normalize_location_forecast,
    normalize_numeric_measurement,
)


def _epoch(year: int, month: int, day: int, hour: int) -> int:
    return int(datetime(year, month, day, hour, 0, tzinfo=timezone.utc).timestamp())


def _sample_hourly_payload(
    *,
    start_hour: int = 13,
    hours: int = 52,
    wind_unit: str = "mph",
    precip_unit: str = "inch",
    snow_unit: str = "inch",
    winds: list[float | None] | None = None,
    rains: list[float | None] | None = None,
    showers: list[float | None] | None = None,
    snows: list[float | None] | None = None,
) -> dict[str, object]:
    base_epoch = _epoch(2026, 12, 10, start_hour)
    times = [base_epoch + i * 3600 for i in range(hours)]
    return {
        "latitude": 41.88,
        "longitude": -87.63,
        "hourly_units": {
            "time": "unixtime",
            "wind_speed_10m": wind_unit,
            "rain": precip_unit,
            "showers": precip_unit,
            "snowfall": snow_unit,
        },
        "hourly": {
            "time": times,
            "wind_speed_10m": winds if winds is not None else [10.0 + i for i in range(hours)],
            "rain": rains if rains is not None else [0.10] * hours,
            "showers": showers if showers is not None else [0.05] * hours,
            "snowfall": snows if snows is not None else [0.20] * hours,
        },
    }


class WeatherNormalizationTests(SimpleTestCase):
    """Test weather unit conversion, rain+showers sum, null/missing, and invalid values."""

    def test_rain_plus_showers_and_requested_units_normalization(self) -> None:
        payload = _sample_hourly_payload(
            hours=3,
            winds=[20.0, 25.0, 30.0],
            rains=[0.12, 0.0, 0.25],
            showers=[0.08, 0.05, 0.15],
            snows=[0.0, 0.5, 1.0],
        )
        forecast = normalize_location_forecast(payload)
        slot0 = forecast.slots[_epoch(2026, 12, 10, 13)]
        self.assertAlmostEqual(slot0.wind_speed_mph or 0.0, 20.0)
        self.assertAlmostEqual(slot0.rain_in_hr or 0.0, 0.20)
        self.assertAlmostEqual(slot0.snowfall_in_hr or 0.0, 0.0)

    def test_explicit_unit_conversions_from_metric_to_imperial(self) -> None:
        # 16.09344 km/h == 10.0 mph; 25.4 mm == 1.0 inch; 2.54 cm == 1.0 inch
        payload = _sample_hourly_payload(
            hours=2,
            wind_unit="km/h",
            precip_unit="mm",
            snow_unit="cm",
            winds=[16.09344, 32.18688],
            rains=[12.7, 25.4],
            showers=[12.7, 0.0],
            snows=[2.54, 5.08],
        )
        forecast = normalize_location_forecast(payload)
        slot0 = forecast.slots[_epoch(2026, 12, 10, 13)]
        self.assertAlmostEqual(slot0.wind_speed_mph or 0.0, 10.0, places=6)
        self.assertAlmostEqual(slot0.rain_in_hr or 0.0, 1.0, places=6)
        self.assertAlmostEqual(slot0.snowfall_in_hr or 0.0, 1.0, places=6)

        # Also verify m/s -> mph (10 m/s == 22.3693629 mph)
        payload_ms = _sample_hourly_payload(
            hours=1,
            wind_unit="m/s",
            winds=[10.0],
            rains=[0.0],
            showers=[0.0],
            snows=[0.0],
        )
        slot_ms = normalize_location_forecast(payload_ms).slots[_epoch(2026, 12, 10, 13)]
        self.assertAlmostEqual(slot_ms.wind_speed_mph or 0.0, 22.3693629, places=4)

    def test_missing_and_null_values_remain_none_never_zero(self) -> None:
        payload = _sample_hourly_payload(
            hours=2,
            winds=[None, 18.0],
            rains=[0.10, 0.20],
            showers=[0.05, None],  # rain=0.20 + showers=None -> rain_in_hr must be None!
            snows=[None, 0.5],
        )
        forecast = normalize_location_forecast(payload)
        s0 = forecast.slots[_epoch(2026, 12, 10, 13)]
        s1 = forecast.slots[_epoch(2026, 12, 10, 14)]

        self.assertIsNone(s0.wind_speed_mph)
        self.assertAlmostEqual(s0.rain_in_hr or 0.0, 0.15)
        self.assertIsNone(s0.snowfall_in_hr)

        self.assertEqual(s1.wind_speed_mph, 18.0)
        self.assertIsNone(s1.rain_in_hr)
        self.assertEqual(s1.snowfall_in_hr, 0.5)

        # Missing showers array altogether -> rain_in_hr must remain None
        payload_missing_var = _sample_hourly_payload(hours=1)
        del payload_missing_var["hourly"]["showers"]  # type: ignore[index]
        s_missing = normalize_location_forecast(payload_missing_var).slots[_epoch(2026, 12, 10, 13)]
        self.assertIsNone(s_missing.rain_in_hr)

    def test_invalid_values_and_unknown_units_raise_error(self) -> None:
        for bad in (-0.1, math.nan, math.inf, True, "fast"):
            with self.subTest(bad=bad):
                with self.assertRaises(WeatherNormalizationError):
                    normalize_numeric_measurement(bad, 1.0, "wind_speed_10m")

        bad_unit_payload = _sample_hourly_payload(hours=1, wind_unit="furlongs/fortnight")
        with self.assertRaises(WeatherNormalizationError):
            normalize_location_forecast(bad_unit_payload)


class EtaWeatherMatchingTests(SimpleTestCase):
    """Test ETA-based wind interpolation and preceding-hour precipitation matching."""

    def setUp(self) -> None:
        super().setUp()
        # Hours: 13:00, 14:00, 15:00, 16:00
        self.forecast = normalize_location_forecast(
            _sample_hourly_payload(
                start_hour=13,
                hours=4,
                winds=[10.0, 20.0, 32.0, 40.0],
                rains=[0.05, 0.10, 0.30, 0.60],
                showers=[0.01, 0.02, 0.05, 0.10],
                snows=[0.0, 0.2, 0.8, 1.5],
            )
        )

    def test_exact_hour_eta_uses_exact_wind_and_preceding_hour_precip(self) -> None:
        eta = datetime(2026, 12, 10, 14, 0, tzinfo=timezone.utc)
        obs = match_weather_at_timestamp(self.forecast, eta)
        self.assertTrue(obs.is_complete)
        self.assertEqual(obs.wind_speed_mph, 20.0)
        # Preceding-hour accumulation ending at 14:00 -> 0.10 + 0.02 = 0.12
        self.assertAlmostEqual(obs.rain_in_hr or 0.0, 0.12, places=6)
        self.assertAlmostEqual(obs.snowfall_in_hr or 0.0, 0.2, places=6)

    def test_between_hours_eta_interpolates_wind_and_uses_end_of_interval_precip(self) -> None:
        # 14:35: 35/60 between 14:00 (wind 20) and 15:00 (wind 32) => 20 + (35/60)*12 = 27.0 mph
        # Rain/snow: 15:00 observation covering 14:00-15:00 => rain 0.30+0.05=0.35, snow 0.8
        eta = datetime(2026, 12, 10, 14, 35, tzinfo=timezone.utc)
        obs = match_weather_at_timestamp(self.forecast, eta)
        self.assertTrue(obs.is_complete)
        self.assertAlmostEqual(obs.wind_speed_mph or 0.0, 27.0, places=6)
        self.assertAlmostEqual(obs.rain_in_hr or 0.0, 0.35, places=6)
        self.assertAlmostEqual(obs.snowfall_in_hr or 0.0, 0.8, places=6)

    def test_missing_surrounding_hour_makes_interpolated_wind_unavailable(self) -> None:
        # Remove 15:00 wind -> 14:35 wind must be None while 15:00 precip if present or missing
        partial = normalize_location_forecast(
            _sample_hourly_payload(
                start_hour=14,
                hours=2,
                winds=[20.0, None],
                rains=[0.1, 0.3],
                showers=[0.0, 0.1],
                snows=[0.0, 0.5],
            )
        )
        eta = datetime(2026, 12, 10, 14, 35, tzinfo=timezone.utc)
        obs = match_weather_at_timestamp(partial, eta)
        self.assertIsNone(obs.wind_speed_mph)
        self.assertAlmostEqual(obs.rain_in_hr or 0.0, 0.4, places=6)
        self.assertAlmostEqual(obs.snowfall_in_hr or 0.0, 0.5, places=6)
        self.assertEqual(obs.missing_fields, ("wind_speed_mph",))
        self.assertFalse(obs.is_complete)

    def test_eta_outside_forecast_range_is_unavailable(self) -> None:
        eta_after = datetime(2026, 12, 10, 20, 0, tzinfo=timezone.utc)
        obs = match_weather_at_timestamp(self.forecast, eta_after)
        self.assertFalse(obs.is_complete)
        self.assertIsNone(obs.wind_speed_mph)
        self.assertIsNone(obs.rain_in_hr)
        self.assertIsNone(obs.snowfall_in_hr)
        self.assertEqual(obs.missing_fields, ("wind_speed_mph", "rain_in_hr", "snowfall_in_hr"))


class ForecastSliderAndCachingTests(SimpleTestCase):
    """Test 49-frame forecast slider, deduplication, batching, and Django caching."""

    def setUp(self) -> None:
        super().setUp()
        cache.clear()

    @patch("services.open_meteo_client.requests.get")
    def test_49_frame_slider_deduplication_and_cache_hits(self, mock_get: MagicMock) -> None:
        def side_effect(_url: str, *, params: dict[str, object], **_kwargs: object) -> MagicMock:
            lats = str(params["latitude"]).split(",")
            payload = (
                _sample_hourly_payload(start_hour=14, hours=52)
                if len(lats) == 1
                else [_sample_hourly_payload(start_hour=14, hours=52) for _ in lats]
            )
            resp = MagicMock()
            resp.status_code = 200
            resp.json.return_value = payload
            return resp

        mock_get.side_effect = side_effect

        departure = "2026-12-10T08:00:00-06:00"  # 14:00:00Z
        route1 = NormalizedRoute(
            route_id="r1",
            route_name="Route 1",
            routing_preference="fastest",
            total_distance_meters=50.0 * METERS_PER_MILE,
            total_distance_miles=50.0,
            total_duration_seconds=3600.0,
            total_duration_minutes=60.0,
            geometry={"type": "LineString", "coordinates": [[-87.6, 41.8], [-87.0, 41.8]]},
            coordinates=[[-87.6, 41.8], [-87.0, 41.8]],
            segments=[],
            instructions=[],
            departure_time=departure,
            is_traffic_aware=False,
        )
        # Route 2 shares the exact same destination coordinate (-87.0, 41.8) -> deduplicated!
        route2 = NormalizedRoute(
            route_id="r2",
            route_name="Route 2",
            routing_preference="shortest",
            total_distance_meters=50.0 * METERS_PER_MILE,
            total_distance_miles=50.0,
            total_duration_seconds=4200.0,
            total_duration_minutes=70.0,
            geometry={"type": "LineString", "coordinates": [[-87.6, 41.8], [-87.3, 41.9], [-87.0, 41.8]]},
            coordinates=[[-87.6, 41.8], [-87.3, 41.9], [-87.0, 41.8]],
            segments=[],
            instructions=[],
            departure_time=departure,
            is_traffic_aware=False,
        )
        from dataclasses import replace

        r1_with_cp = replace(route1, checkpoints=generate_route_checkpoints(route1, 25, departure))
        r2_with_cp = replace(route2, checkpoints=generate_route_checkpoints(route2, 25, departure))
        original_r1_etas = [cp.estimated_arrival_time for cp in r1_with_cp.checkpoints]

        enriched, slider, attribution, warnings = attach_weather_to_routes(
            [r1_with_cp, r2_with_cp],
            departure_time=departure,
        )

        self.assertEqual(warnings, [])
        self.assertEqual(attribution.provider, "Open-Meteo")
        # 4 total checkpoints across 2 routes, sharing destination -> only 3 unique coordinates sent in 1 batch!
        self.assertEqual(mock_get.call_count, 1)
        sent_lats = str(mock_get.call_args.kwargs["params"]["latitude"]).split(",")
        self.assertEqual(len(sent_lats), 3)

        # Verify slider has 49 frames (0..48) and checkpoint ETAs were NOT altered
        self.assertEqual(slider.start_offset_hours, 0)
        self.assertEqual(slider.end_offset_hours, 48)
        self.assertEqual(len(slider.frames), 49)
        self.assertEqual(slider.frames[0].offset_hours, 0)
        self.assertEqual(slider.frames[0].timestamp_utc, "2026-12-10T14:00:00Z")
        self.assertEqual(slider.frames[48].offset_hours, 48)
        self.assertEqual(slider.frames[48].timestamp_utc, "2026-12-12T14:00:00Z")
        self.assertEqual(len(slider.frames[0].observations), 4)
        self.assertEqual(
            [cp.estimated_arrival_time for cp in enriched[0].checkpoints],
            original_r1_etas,
        )

        # Repeat exact same trip -> 0 additional Open-Meteo requests due to cache hit!
        attach_weather_to_routes([r1_with_cp, r2_with_cp], departure_time=departure)
        self.assertEqual(mock_get.call_count, 1)

        # After cache expiration/clear -> fetches again
        cache.clear()
        attach_weather_to_routes([r1_with_cp, r2_with_cp], departure_time=departure)
        self.assertEqual(mock_get.call_count, 2)

    @override_settings(WEATHER_CACHE_TTL_SECONDS=0)
    @patch("services.open_meteo_client.requests.get")
    def test_batch_processing_for_many_unique_coordinates(self, mock_get: MagicMock) -> None:
        coords = [(40.0 + i * 0.05, -88.0 + i * 0.05) for i in range(25)]

        def side_effect(_url: str, *, params: dict[str, object], **_kwargs: object) -> MagicMock:
            lats = str(params["latitude"]).split(",")
            payload = (
                _sample_hourly_payload(start_hour=14, hours=4)
                if len(lats) == 1
                else [_sample_hourly_payload(start_hour=14, hours=4) for _ in lats]
            )
            resp = MagicMock()
            resp.status_code = 200
            resp.json.return_value = payload
            return resp

        mock_get.side_effect = side_effect

        forecasts, warnings = fetch_forecasts_for_coordinates(
            coords,
            start_hour_utc=datetime(2026, 12, 10, 14, 0, tzinfo=timezone.utc),
            end_hour_utc=datetime(2026, 12, 10, 17, 0, tzinfo=timezone.utc),
            client=OpenMeteoClient(batch_size=20),
        )
        self.assertEqual(warnings, [])
        self.assertEqual(len(forecasts), 25)
        self.assertEqual(mock_get.call_count, 2)


@override_settings(ORS_API_KEY="test-ors-api-key", ORS_BASE_URL="https://api.heigit.org")
class RouteApiWeatherIntegrationTests(APITestCase):
    """Test POST /api/routes/ weather attachment, attribution, and graceful degradation."""

    def setUp(self) -> None:
        super().setUp()
        cache.clear()

    @patch("services.open_meteo_client.requests.get", side_effect=requests.Timeout("om timeout"))
    @patch("services.ors_client.requests.post")
    def test_open_meteo_failure_preserves_routes_and_checkpoints_with_unavailable_weather(
        self, mock_ors_post: MagicMock, _mock_om_get: MagicMock
    ) -> None:
        dist_m = 50.0 * METERS_PER_MILE
        ors_resp = MagicMock()
        ors_resp.status_code = 200
        ors_resp.json.return_value = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "id": "route_1",
                    "geometry": {
                        "type": "LineString",
                        "coordinates": [[-87.6298, 41.8781], [-88.0817, 41.5250]],
                    },
                    "properties": {
                        "summary": {"distance": dist_m, "duration": 3600.0},
                        "segments": [],
                    },
                }
            ],
        }
        mock_ors_post.return_value = ors_resp

        url = reverse("api:truck-routes")
        response = self.client.post(
            url,
            {
                "origin": {"latitude": 41.8781, "longitude": -87.6298},
                "destination": {"latitude": 41.5250, "longitude": -88.0817},
                "departure_time": "2026-12-10T08:00:00-06:00",
                "checkpoint_interval_miles": 25,
                "cargo_weight_lb": 25000,
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        body = response.json()
        self.assertEqual(body["status"], "success")
        self.assertEqual(body["route_count"], 1)
        self.assertEqual(len(body["routes"][0]["checkpoints"]), 2)
        self.assertEqual(body["weather_attribution"]["provider"], "Open-Meteo")
        self.assertEqual(body["weather_attribution"]["attribution"], "Weather data by Open-Meteo.com")
        self.assertEqual(body["weather_attribution"]["attribution_url"], "https://open-meteo.com/")
        self.assertTrue(any("Weather forecasts temporarily unavailable" in w for w in body["warnings"]))

        cp1 = body["routes"][0]["checkpoints"][0]
        self.assertEqual(cp1["distance_from_origin_miles"], 25.0)
        self.assertIsNone(cp1["weather_at_eta"]["wind_speed_mph"])
        self.assertIsNone(cp1["weather_at_eta"]["rain_in_hr"])
        self.assertIsNone(cp1["weather_at_eta"]["snowfall_in_hr"])
        self.assertFalse(cp1["weather_at_eta"]["is_complete"])
        self.assertEqual(len(body["forecast_slider"]["frames"]), 49)

    @patch("services.open_meteo_client.requests.get")
    @patch("services.ors_client.requests.post")
    def test_route_api_attaches_eta_weather_and_49_frame_slider(
        self, mock_ors_post: MagicMock, mock_om_get: MagicMock
    ) -> None:
        dist_m = 50.0 * METERS_PER_MILE
        ors_resp = MagicMock()
        ors_resp.status_code = 200
        ors_resp.json.return_value = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "id": "route_1",
                    "geometry": {
                        "type": "LineString",
                        "coordinates": [[-87.6298, 41.8781], [-88.0817, 41.5250]],
                    },
                    "properties": {
                        "summary": {"distance": dist_m, "duration": 3600.0},
                        "segments": [],
                    },
                }
            ],
        }
        mock_ors_post.return_value = ors_resp

        def om_side_effect(_url: str, *, params: dict[str, object], **_kwargs: object) -> MagicMock:
            lats = str(params["latitude"]).split(",")
            payload = (
                _sample_hourly_payload(start_hour=14, hours=52)
                if len(lats) == 1
                else [_sample_hourly_payload(start_hour=14, hours=52) for _ in lats]
            )
            resp = MagicMock()
            resp.status_code = 200
            resp.json.return_value = payload
            return resp

        mock_om_get.side_effect = om_side_effect

        url = reverse("api:truck-routes")
        response = self.client.post(
            url,
            {
                "origin": {"latitude": 41.8781, "longitude": -87.6298},
                "destination": {"latitude": 41.5250, "longitude": -88.0817},
                "departure_time": "2026-12-10T08:00:00-06:00",
                "checkpoint_interval_miles": 25,
                "cargo_weight_lb": 25000,
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        body = response.json()
        self.assertEqual(body["route_count"], 1)
        self.assertEqual(body["weather_attribution"]["provider"], "Open-Meteo")
        self.assertEqual(len(body["forecast_slider"]["frames"]), 49)
        for cp in body["routes"][0]["checkpoints"]:
            self.assertTrue(cp["weather_at_eta"]["is_complete"])
            self.assertIsNotNone(cp["weather_at_eta"]["wind_speed_mph"])
            self.assertAlmostEqual(cp["weather_at_eta"]["rain_in_hr"], 0.15, places=6)
            self.assertAlmostEqual(cp["weather_at_eta"]["snowfall_in_hr"], 0.20, places=6)
