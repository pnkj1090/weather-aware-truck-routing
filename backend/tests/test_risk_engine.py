"""Comprehensive automated tests for weather classification and checkpoint risk engine."""

from __future__ import annotations

import math

from django.test import SimpleTestCase

from services.risk_engine import (
    InvalidWeatherInputError,
    RiskLevel,
    classify_rain,
    classify_snow,
    classify_wind,
    evaluate_checkpoint_risk,
)


class WeatherThresholdTests(SimpleTestCase):
    """Test every weather threshold and exact boundary without rounding."""

    def test_wind_thresholds_and_exact_boundaries(self) -> None:
        cases = [
            (0.0, RiskLevel.LOW),
            (24.99, RiskLevel.LOW),
            (24.999, RiskLevel.LOW),
            (25.0, RiskLevel.MODERATE),
            (34.99, RiskLevel.MODERATE),
            (34.999, RiskLevel.MODERATE),
            (35.0, RiskLevel.HIGH),
            (44.99, RiskLevel.HIGH),
            (44.999, RiskLevel.HIGH),
            (45.0, RiskLevel.SEVERE),
            (54.99, RiskLevel.SEVERE),
            (54.999, RiskLevel.SEVERE),
            (55.0, RiskLevel.NO_TRAVEL),
            (80.0, RiskLevel.NO_TRAVEL),
        ]
        for wind_mph, expected in cases:
            with self.subTest(wind_mph=wind_mph):
                self.assertEqual(classify_wind(wind_mph), expected)

    def test_rain_thresholds_and_exact_boundaries(self) -> None:
        cases = [
            (0.0, RiskLevel.LOW),
            (0.099, RiskLevel.LOW),
            (0.0999, RiskLevel.LOW),
            (0.10, RiskLevel.MODERATE),
            (0.249, RiskLevel.MODERATE),
            (0.2499, RiskLevel.MODERATE),
            (0.25, RiskLevel.HIGH),
            (0.499, RiskLevel.HIGH),
            (0.4999, RiskLevel.HIGH),
            (0.50, RiskLevel.SEVERE),
            (1.00, RiskLevel.SEVERE),
            (1.001, RiskLevel.NO_TRAVEL),
        ]
        for rain_in_hr, expected in cases:
            with self.subTest(rain_in_hr=rain_in_hr):
                self.assertEqual(classify_rain(rain_in_hr), expected)

    def test_snow_thresholds_and_exact_boundaries(self) -> None:
        cases = [
            (0.0, RiskLevel.LOW),
            (0.499, RiskLevel.LOW),
            (0.4999, RiskLevel.LOW),
            (0.5, RiskLevel.MODERATE),
            (0.999, RiskLevel.MODERATE),
            (0.9999, RiskLevel.MODERATE),
            (1.0, RiskLevel.HIGH),
            (1.999, RiskLevel.HIGH),
            (1.9999, RiskLevel.HIGH),
            (2.0, RiskLevel.SEVERE),
            (3.0, RiskLevel.SEVERE),
            (3.001, RiskLevel.NO_TRAVEL),
        ]
        for snow_in_hr, expected in cases:
            with self.subTest(snow_in_hr=snow_in_hr):
                self.assertEqual(classify_snow(snow_in_hr), expected)


class LoadSpecificOverrideTests(SimpleTestCase):
    """Test cargo-weight wind overrides and exact weight boundaries."""

    def test_45_mph_wind_30000_lb_does_not_trigger_override(self) -> None:
        result = evaluate_checkpoint_risk(
            wind_mph=45.0,
            rain_in_hr=0.0,
            snow_in_hr=0.0,
            cargo_weight_lb=30_000.0,
        )
        self.assertEqual(result.base_wind_classification, RiskLevel.SEVERE)
        self.assertEqual(result.wind_classification, RiskLevel.SEVERE)
        self.assertEqual(result.risk_level, RiskLevel.SEVERE)
        self.assertEqual(result.risk_score, 3)
        self.assertEqual(result.applied_overrides, ())
        self.assertTrue(result.is_eligible)

    def test_45_mph_wind_30001_lb_overrides_to_no_travel(self) -> None:
        result = evaluate_checkpoint_risk(
            wind_mph=45.0,
            rain_in_hr=0.0,
            snow_in_hr=0.0,
            cargo_weight_lb=30_001.0,
        )
        self.assertEqual(result.base_wind_classification, RiskLevel.SEVERE)
        self.assertEqual(result.wind_classification, RiskLevel.NO_TRAVEL)
        self.assertEqual(result.risk_level, RiskLevel.NO_TRAVEL)
        self.assertEqual(result.risk_score, 4)
        self.assertEqual(len(result.applied_overrides), 1)
        self.assertFalse(result.is_eligible)

    def test_54_99_mph_wind_30001_lb_overrides_to_no_travel(self) -> None:
        result = evaluate_checkpoint_risk(
            wind_mph=54.99,
            rain_in_hr=0.0,
            snow_in_hr=0.0,
            cargo_weight_lb=30_001.0,
        )
        self.assertEqual(result.wind_classification, RiskLevel.NO_TRAVEL)
        self.assertEqual(result.risk_level, RiskLevel.NO_TRAVEL)
        self.assertEqual(result.risk_score, 4)

    def test_35_mph_wind_40000_lb_does_not_trigger_override(self) -> None:
        result = evaluate_checkpoint_risk(
            wind_mph=35.0,
            rain_in_hr=0.0,
            snow_in_hr=0.0,
            cargo_weight_lb=40_000.0,
        )
        self.assertEqual(result.base_wind_classification, RiskLevel.HIGH)
        self.assertEqual(result.wind_classification, RiskLevel.HIGH)
        self.assertEqual(result.risk_level, RiskLevel.HIGH)
        self.assertEqual(result.risk_score, 2)
        self.assertEqual(result.applied_overrides, ())

    def test_35_mph_wind_40001_lb_overrides_to_severe(self) -> None:
        result = evaluate_checkpoint_risk(
            wind_mph=35.0,
            rain_in_hr=0.0,
            snow_in_hr=0.0,
            cargo_weight_lb=40_001.0,
        )
        self.assertEqual(result.base_wind_classification, RiskLevel.HIGH)
        self.assertEqual(result.wind_classification, RiskLevel.SEVERE)
        self.assertEqual(result.risk_level, RiskLevel.SEVERE)
        self.assertEqual(result.risk_score, 3)
        self.assertEqual(len(result.applied_overrides), 1)
        self.assertTrue(result.is_eligible)

    def test_55_mph_wind_is_no_travel_for_all_loads(self) -> None:
        for weight in (0.0, 15_000.0, 30_000.0, 30_001.0, 40_000.0, 40_001.0, 80_000.0):
            with self.subTest(cargo_weight_lb=weight):
                result = evaluate_checkpoint_risk(
                    wind_mph=55.0,
                    rain_in_hr=0.0,
                    snow_in_hr=0.0,
                    cargo_weight_lb=weight,
                )
                self.assertEqual(result.wind_classification, RiskLevel.NO_TRAVEL)
                self.assertEqual(result.risk_level, RiskLevel.NO_TRAVEL)
                self.assertEqual(result.risk_score, 4)
                self.assertFalse(result.is_eligible)


class CheckpointCombinationAndValidationTests(SimpleTestCase):
    """Test overall risk selection, missing data handling, and invalid value rejection."""

    def test_most_severe_condition_determines_overall_risk(self) -> None:
        # Moderate wind + High rain + Severe snow -> Severe
        result = evaluate_checkpoint_risk(
            wind_mph=28.0,
            rain_in_hr=0.30,
            snow_in_hr=2.5,
            cargo_weight_lb=20_000.0,
        )
        self.assertEqual(result.wind_classification, RiskLevel.MODERATE)
        self.assertEqual(result.rain_classification, RiskLevel.HIGH)
        self.assertEqual(result.snow_classification, RiskLevel.SEVERE)
        self.assertEqual(result.risk_level, RiskLevel.SEVERE)
        self.assertEqual(result.risk_score, 3)
        self.assertTrue(result.is_weather_complete)
        self.assertEqual(result.missing_fields, ())
        self.assertGreaterEqual(len(result.explanations), 3)

    def test_load_override_applied_before_overall_checkpoint_risk(self) -> None:
        # Wind 40 mph (High) + 45,000 lb -> wind overridden to Severe -> beats Moderate rain
        result = evaluate_checkpoint_risk(
            wind_mph=40.0,
            rain_in_hr=0.15,
            snow_in_hr=0.0,
            cargo_weight_lb=45_000.0,
        )
        self.assertEqual(result.wind_classification, RiskLevel.SEVERE)
        self.assertEqual(result.rain_classification, RiskLevel.MODERATE)
        self.assertEqual(result.snow_classification, RiskLevel.LOW)
        self.assertEqual(result.risk_level, RiskLevel.SEVERE)
        self.assertEqual(result.risk_score, 3)

    def test_missing_weather_is_never_treated_as_low_or_zero(self) -> None:
        result = evaluate_checkpoint_risk(
            wind_mph=10.0,
            rain_in_hr=None,
            snow_in_hr=0.0,
            cargo_weight_lb=25_000.0,
        )
        self.assertEqual(result.wind_classification, RiskLevel.LOW)
        self.assertEqual(result.rain_classification, RiskLevel.DATA_UNAVAILABLE)
        self.assertEqual(result.snow_classification, RiskLevel.LOW)
        self.assertEqual(result.risk_level, RiskLevel.DATA_UNAVAILABLE)
        self.assertIsNone(result.risk_score)
        self.assertEqual(result.missing_fields, ("rain_in_hr",))
        self.assertFalse(result.is_weather_complete)
        self.assertFalse(result.is_eligible)

    def test_all_missing_weather_returns_data_unavailable(self) -> None:
        result = evaluate_checkpoint_risk(
            wind_mph=None,
            rain_in_hr=None,
            snow_in_hr=None,
            cargo_weight_lb=25_000.0,
        )
        self.assertEqual(result.risk_level, RiskLevel.DATA_UNAVAILABLE)
        self.assertIsNone(result.risk_score)
        self.assertEqual(result.missing_fields, ("wind_mph", "rain_in_hr", "snow_in_hr"))
        self.assertFalse(result.is_weather_complete)
        self.assertFalse(result.is_eligible)

    def test_known_no_travel_retained_when_other_weather_fields_missing(self) -> None:
        # Rain > 1.00 establishes No Travel even though snow is missing
        result = evaluate_checkpoint_risk(
            wind_mph=15.0,
            rain_in_hr=1.20,
            snow_in_hr=None,
            cargo_weight_lb=20_000.0,
        )
        self.assertEqual(result.risk_level, RiskLevel.NO_TRAVEL)
        self.assertEqual(result.risk_score, 4)
        self.assertEqual(result.missing_fields, ("snow_in_hr",))
        self.assertFalse(result.is_weather_complete)
        self.assertFalse(result.is_eligible)

    def test_load_override_no_travel_retained_when_other_fields_missing(self) -> None:
        # Wind 48 mph + cargo 35,000 lb -> No Travel, even when rain & snow are missing
        result = evaluate_checkpoint_risk(
            wind_mph=48.0,
            rain_in_hr=None,
            snow_in_hr=None,
            cargo_weight_lb=35_000.0,
        )
        self.assertEqual(result.wind_classification, RiskLevel.NO_TRAVEL)
        self.assertEqual(result.risk_level, RiskLevel.NO_TRAVEL)
        self.assertEqual(result.risk_score, 4)
        self.assertEqual(result.missing_fields, ("rain_in_hr", "snow_in_hr"))
        self.assertFalse(result.is_weather_complete)
        self.assertFalse(result.is_eligible)

    def test_rejects_negative_non_finite_and_invalid_values(self) -> None:
        invalid_kwargs = [
            {"wind_mph": -0.1, "rain_in_hr": 0.0, "snow_in_hr": 0.0, "cargo_weight_lb": 10_000},
            {"wind_mph": 0.0, "rain_in_hr": -0.01, "snow_in_hr": 0.0, "cargo_weight_lb": 10_000},
            {"wind_mph": 0.0, "rain_in_hr": 0.0, "snow_in_hr": -1.0, "cargo_weight_lb": 10_000},
            {"wind_mph": 0.0, "rain_in_hr": 0.0, "snow_in_hr": 0.0, "cargo_weight_lb": -100},
            {"wind_mph": math.nan, "rain_in_hr": 0.0, "snow_in_hr": 0.0, "cargo_weight_lb": 10_000},
            {"wind_mph": 0.0, "rain_in_hr": math.inf, "snow_in_hr": 0.0, "cargo_weight_lb": 10_000},
            {"wind_mph": 0.0, "rain_in_hr": 0.0, "snow_in_hr": -math.inf, "cargo_weight_lb": 10_000},
            {"wind_mph": 0.0, "rain_in_hr": 0.0, "snow_in_hr": 0.0, "cargo_weight_lb": math.nan},
            {"wind_mph": True, "rain_in_hr": 0.0, "snow_in_hr": 0.0, "cargo_weight_lb": 10_000},
            {"wind_mph": 0.0, "rain_in_hr": 0.0, "snow_in_hr": 0.0, "cargo_weight_lb": None},
        ]
        for kwargs in invalid_kwargs:
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(InvalidWeatherInputError):
                    evaluate_checkpoint_risk(**kwargs)  # type: ignore[arg-type]
