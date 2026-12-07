"""Weather classification and checkpoint risk evaluation engine.

This module is pure Python business logic with zero dependencies on Django
views, database models, or external APIs.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum
from typing import Final


class InvalidWeatherInputError(ValueError):
    """Raised when weather or cargo inputs are negative, non-finite, or non-numeric."""


class RiskLevel(str, Enum):
    """Discrete weather and checkpoint risk classifications."""

    LOW = "Low"
    MODERATE = "Moderate"
    HIGH = "High"
    SEVERE = "Severe"
    NO_TRAVEL = "No Travel"
    DATA_UNAVAILABLE = "DATA_UNAVAILABLE"


RISK_SCORES: Final[dict[RiskLevel, int | None]] = {
    RiskLevel.LOW: 0,
    RiskLevel.MODERATE: 1,
    RiskLevel.HIGH: 2,
    RiskLevel.SEVERE: 3,
    RiskLevel.NO_TRAVEL: 4,
    RiskLevel.DATA_UNAVAILABLE: None,
}

_SEVERITY_ORDER: Final[dict[RiskLevel, int]] = {
    RiskLevel.LOW: 0,
    RiskLevel.MODERATE: 1,
    RiskLevel.HIGH: 2,
    RiskLevel.SEVERE: 3,
    RiskLevel.NO_TRAVEL: 4,
}

CARGO_WEIGHT_MODERATE_OVERRIDE_LB: Final[float] = 30_000.0
CARGO_WEIGHT_HEAVY_OVERRIDE_LB: Final[float] = 40_000.0


@dataclass(frozen=True, slots=True)
class CheckpointRiskResult:
    """Complete risk evaluation output for a single route checkpoint."""

    risk_level: RiskLevel
    risk_score: int | None
    wind_classification: RiskLevel
    base_wind_classification: RiskLevel
    rain_classification: RiskLevel
    snow_classification: RiskLevel
    applied_overrides: tuple[str, ...]
    explanations: tuple[str, ...]
    missing_fields: tuple[str, ...]
    is_weather_complete: bool

    @property
    def is_eligible(self) -> bool:
        """Whether this checkpoint can be part of an eligible route recommendation."""
        return self.is_weather_complete and self.risk_level != RiskLevel.NO_TRAVEL


def _validate_non_negative_number(value: float, field_name: str) -> float:
    """Validate that a required numeric input is finite, non-boolean, and >= 0."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise InvalidWeatherInputError(
            f"{field_name} must be a real number, got {type(value).__name__}."
        )
    numeric = float(value)
    if not math.isfinite(numeric):
        raise InvalidWeatherInputError(f"{field_name} must be finite, got {value!r}.")
    if numeric < 0.0:
        raise InvalidWeatherInputError(
            f"{field_name} cannot be negative, got {numeric}."
        )
    return numeric


def _validate_optional_weather_value(
    value: float | None, field_name: str
) -> float | None:
    """Validate an optional weather measurement without treating None as zero."""
    if value is None:
        return None
    return _validate_non_negative_number(value, field_name)


def classify_wind(wind_mph: float | None) -> RiskLevel:
    """Classify wind speed (mph) without load overrides or rounding.

    Thresholds:
    - Low: wind < 25
    - Moderate: 25 <= wind < 35
    - High: 35 <= wind < 45
    - Severe: 45 <= wind < 55
    - No Travel: wind >= 55
    """
    validated = _validate_optional_weather_value(wind_mph, "wind_mph")
    if validated is None:
        return RiskLevel.DATA_UNAVAILABLE
    if validated < 25.0:
        return RiskLevel.LOW
    if validated < 35.0:
        return RiskLevel.MODERATE
    if validated < 45.0:
        return RiskLevel.HIGH
    if validated < 55.0:
        return RiskLevel.SEVERE
    return RiskLevel.NO_TRAVEL


def classify_rain(rain_in_hr: float | None) -> RiskLevel:
    """Classify rainfall intensity (inches/hour) without rounding.

    Thresholds:
    - Low: rain < 0.10
    - Moderate: 0.10 <= rain < 0.25
    - High: 0.25 <= rain < 0.50
    - Severe: 0.50 <= rain <= 1.00
    - No Travel: rain > 1.00
    """
    validated = _validate_optional_weather_value(rain_in_hr, "rain_in_hr")
    if validated is None:
        return RiskLevel.DATA_UNAVAILABLE
    if validated < 0.10:
        return RiskLevel.LOW
    if validated < 0.25:
        return RiskLevel.MODERATE
    if validated < 0.50:
        return RiskLevel.HIGH
    if validated <= 1.00:
        return RiskLevel.SEVERE
    return RiskLevel.NO_TRAVEL


def classify_snow(snow_in_hr: float | None) -> RiskLevel:
    """Classify snowfall intensity (inches/hour) without rounding.

    Thresholds:
    - Low: snow < 0.5
    - Moderate: 0.5 <= snow < 1.0
    - High: 1.0 <= snow < 2.0
    - Severe: 2.0 <= snow <= 3.0
    - No Travel: snow > 3.0
    """
    validated = _validate_optional_weather_value(snow_in_hr, "snow_in_hr")
    if validated is None:
        return RiskLevel.DATA_UNAVAILABLE
    if validated < 0.5:
        return RiskLevel.LOW
    if validated < 1.0:
        return RiskLevel.MODERATE
    if validated < 2.0:
        return RiskLevel.HIGH
    if validated <= 3.0:
        return RiskLevel.SEVERE
    return RiskLevel.NO_TRAVEL


def apply_load_specific_wind_rules(
    wind_mph: float | None,
    base_wind_classification: RiskLevel,
    cargo_weight_lb: float,
) -> tuple[RiskLevel, tuple[str, ...]]:
    """Apply cargo-weight wind overrides before overall checkpoint risk evaluation.

    Rules:
    1. Wind >= 55 mph: No Travel for every load.
    2. 45 <= wind < 55 mph AND cargo_weight_lb > 30,000 lb: override to No Travel.
    3. 35 <= wind < 45 mph AND cargo_weight_lb > 40,000 lb: override to Severe.
    """
    validated_weight = _validate_non_negative_number(cargo_weight_lb, "cargo_weight_lb")
    validated_wind = _validate_optional_weather_value(wind_mph, "wind_mph")

    if validated_wind is None or base_wind_classification == RiskLevel.DATA_UNAVAILABLE:
        return RiskLevel.DATA_UNAVAILABLE, ()

    if validated_wind >= 55.0:
        return RiskLevel.NO_TRAVEL, ()

    if (
        45.0 <= validated_wind < 55.0
        and validated_weight > CARGO_WEIGHT_MODERATE_OVERRIDE_LB
    ):
        return (
            RiskLevel.NO_TRAVEL,
            (
                "Load rule applied: wind 45-54.99 mph with cargo > 30,000 lb "
                f"({validated_weight:,.0f} lb) escalated wind risk from Severe to No Travel.",
            ),
        )

    if (
        35.0 <= validated_wind < 45.0
        and validated_weight > CARGO_WEIGHT_HEAVY_OVERRIDE_LB
    ):
        return (
            RiskLevel.SEVERE,
            (
                "Load rule applied: wind 35-44.99 mph with cargo > 40,000 lb "
                f"({validated_weight:,.0f} lb) escalated wind risk from High to Severe.",
            ),
        )

    return base_wind_classification, ()


def evaluate_checkpoint_risk(
    wind_mph: float | None,
    rain_in_hr: float | None,
    snow_in_hr: float | None,
    cargo_weight_lb: float,
) -> CheckpointRiskResult:
    """Evaluate overall checkpoint risk from weather conditions and cargo weight.

    Missing weather fields are never coerced to zero or Low risk. If any field is
    missing, overall risk becomes DATA_UNAVAILABLE unless a known condition
    independently establishes No Travel; in both cases the checkpoint is flagged
    as having incomplete weather data.
    """
    validated_wind = _validate_optional_weather_value(wind_mph, "wind_mph")
    validated_rain = _validate_optional_weather_value(rain_in_hr, "rain_in_hr")
    validated_snow = _validate_optional_weather_value(snow_in_hr, "snow_in_hr")
    validated_weight = _validate_non_negative_number(cargo_weight_lb, "cargo_weight_lb")

    missing_fields_list: list[str] = []
    if validated_wind is None:
        missing_fields_list.append("wind_mph")
    if validated_rain is None:
        missing_fields_list.append("rain_in_hr")
    if validated_snow is None:
        missing_fields_list.append("snow_in_hr")
    missing_fields = tuple(missing_fields_list)
    is_weather_complete = len(missing_fields) == 0

    base_wind_class = classify_wind(validated_wind)
    effective_wind_class, applied_overrides = apply_load_specific_wind_rules(
        validated_wind, base_wind_class, validated_weight
    )
    rain_class = classify_rain(validated_rain)
    snow_class = classify_snow(validated_snow)

    known_classifications = [
        level
        for level in (effective_wind_class, rain_class, snow_class)
        if level != RiskLevel.DATA_UNAVAILABLE
    ]

    explanations: list[str] = []
    if validated_wind is not None:
        explanations.append(
            f"Wind {validated_wind} mph classified as {effective_wind_class.value}"
            + (
                f" (base {base_wind_class.value}, cargo {validated_weight:,.0f} lb)."
                if effective_wind_class != base_wind_class
                else "."
            )
        )
    else:
        explanations.append("Wind data missing (wind_mph).")

    if validated_rain is not None:
        explanations.append(
            f"Rain {validated_rain} in/hr classified as {rain_class.value}."
        )
    else:
        explanations.append("Rain data missing (rain_in_hr).")

    if validated_snow is not None:
        explanations.append(
            f"Snow {validated_snow} in/hr classified as {snow_class.value}."
        )
    else:
        explanations.append("Snow data missing (snow_in_hr).")

    explanations.extend(applied_overrides)

    if RiskLevel.NO_TRAVEL in known_classifications:
        overall_risk = RiskLevel.NO_TRAVEL
        if not is_weather_complete:
            explanations.append(
                "No Travel triggered by known condition(s) despite incomplete weather data: "
                + ", ".join(missing_fields)
                + "."
            )
    elif not is_weather_complete:
        overall_risk = RiskLevel.DATA_UNAVAILABLE
        explanations.append(
            "Overall checkpoint risk is DATA_UNAVAILABLE because weather data is incomplete: "
            + ", ".join(missing_fields)
            + "."
        )
    else:
        overall_risk = max(
            known_classifications,
            key=lambda level: _SEVERITY_ORDER[level],
        )

    risk_score = RISK_SCORES[overall_risk]

    return CheckpointRiskResult(
        risk_level=overall_risk,
        risk_score=risk_score,
        wind_classification=effective_wind_class,
        base_wind_classification=base_wind_class,
        rain_classification=rain_class,
        snow_classification=snow_class,
        applied_overrides=applied_overrides,
        explanations=tuple(explanations),
        missing_fields=missing_fields,
        is_weather_complete=is_weather_complete,
    )
