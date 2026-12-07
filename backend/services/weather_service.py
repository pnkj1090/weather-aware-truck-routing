"""Open-Meteo weather normalization, caching, ETA matching, and 0-48h slider generation."""

from __future__ import annotations

import logging
import math
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any, Final

from django.conf import settings
from django.core.cache import cache

from services.checkpoint_service import parse_departure_utc
from services.open_meteo_client import OpenMeteoClient, OpenMeteoError, format_open_meteo_hour

if TYPE_CHECKING:
    from services.checkpoint_service import Checkpoint
    from services.routing_service import NormalizedRoute

logger = logging.getLogger(__name__)

FORECAST_SLIDER_START_OFFSET_HOURS: Final[int] = 0
FORECAST_SLIDER_END_OFFSET_HOURS: Final[int] = 48
FORECAST_SLIDER_STEP_HOURS: Final[int] = 1
_COORD_DEDUP_DECIMALS: Final[int] = 4

_WIND_UNIT_TO_MPH: Final[dict[str, float]] = {
    "mph": 1.0,
    "mp/h": 1.0,
    "km/h": 1.0 / 1.609344,
    "kmh": 1.0 / 1.609344,
    "m/s": 3.6 / 1.609344,
    "ms-1": 3.6 / 1.609344,
    "kn": 1.15077944802354,
    "knots": 1.15077944802354,
}

_PRECIP_UNIT_TO_INCH: Final[dict[str, float]] = {
    "inch": 1.0,
    "in": 1.0,
    "inches": 1.0,
    "mm": 1.0 / 25.4,
    "cm": 1.0 / 2.54,
    "m": 39.37007874015748,
}


class WeatherNormalizationError(ValueError):
    """Raised when provider weather units or values are invalid or corrupted."""


@dataclass(frozen=True, slots=True)
class WeatherObservation:
    """Normalized weather values matched to a specific checkpoint ETA or timestamp."""

    forecast_timestamp_utc: str
    wind_speed_mph: float | None
    rain_in_hr: float | None
    snowfall_in_hr: float | None
    missing_fields: tuple[str, ...]
    is_complete: bool


@dataclass(frozen=True, slots=True)
class SliderCheckpointObservation:
    """Forecast slider weather observation tied to a specific route checkpoint."""

    route_id: str
    checkpoint_id: str
    latitude: float
    longitude: float
    wind_speed_mph: float | None
    rain_in_hr: float | None
    snowfall_in_hr: float | None
    missing_fields: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ForecastSliderFrame:
    """Single hourly frame in the 0-48 hour forecast slider."""

    offset_hours: int
    timestamp_utc: str
    observations: list[SliderCheckpointObservation]


@dataclass(frozen=True, slots=True)
class ForecastSlider:
    """0-48 hour forecast slider dataset for map visualization."""

    departure_time: str
    start_offset_hours: int
    end_offset_hours: int
    step_hours: int
    frames: list[ForecastSliderFrame]


@dataclass(frozen=True, slots=True)
class WeatherAttribution:
    """Required attribution metadata for Open-Meteo free weather data."""

    provider: str = "Open-Meteo"
    attribution: str = "Weather data by Open-Meteo.com"
    attribution_url: str = "https://open-meteo.com/"


@dataclass(frozen=True, slots=True)
class _HourlySlot:
    wind_speed_mph: float | None
    rain_in_hr: float | None
    snowfall_in_hr: float | None


@dataclass(frozen=True, slots=True)
class NormalizedLocationForecast:
    """Normalized hourly forecast series for one geographic coordinate."""

    slots: dict[int, _HourlySlot]
    min_epoch: int
    max_epoch: int


def _normalize_coord_key(lat: float, lon: float) -> tuple[float, float]:
    return round(float(lat), _COORD_DEDUP_DECIMALS), round(float(lon), _COORD_DEDUP_DECIMALS)


def _format_utc_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _floor_hour_utc(dt: datetime) -> datetime:
    utc = dt.astimezone(timezone.utc)
    return utc.replace(minute=0, second=0, microsecond=0)


def _ceil_hour_utc(dt: datetime) -> datetime:
    utc = dt.astimezone(timezone.utc)
    floored = utc.replace(minute=0, second=0, microsecond=0)
    if utc == floored:
        return floored
    return floored + timedelta(hours=1)


def normalize_numeric_measurement(
    raw_value: Any,
    conversion_factor: float,
    field_name: str,
) -> float | None:
    """Convert a numeric weather value using conversion_factor while preserving None."""
    if raw_value is None:
        return None
    if isinstance(raw_value, bool) or not isinstance(raw_value, (int, float)):
        raise WeatherNormalizationError(
            f"Weather field '{field_name}' must be numeric or null, got {type(raw_value).__name__}."
        )
    numeric = float(raw_value)
    if not math.isfinite(numeric):
        raise WeatherNormalizationError(
            f"Weather field '{field_name}' contains non-finite value {raw_value!r}."
        )
    if numeric < 0.0:
        raise WeatherNormalizationError(
            f"Weather field '{field_name}' cannot be negative, got {numeric}."
        )
    return numeric * conversion_factor


def _resolve_unit_factor(
    hourly_units: dict[str, Any],
    variable_name: str,
    unit_map: dict[str, float],
    *,
    required_if_present: bool,
) -> float:
    raw_unit = hourly_units.get(variable_name)
    if raw_unit is None:
        if required_if_present:
            raise WeatherNormalizationError(
                f"Open-Meteo response is missing hourly_units for '{variable_name}'."
            )
        return 1.0
    unit_key = str(raw_unit).strip().lower()
    if unit_key not in unit_map:
        raise WeatherNormalizationError(
            f"Unsupported unit {raw_unit!r} for Open-Meteo variable '{variable_name}'."
        )
    return unit_map[unit_key]


def normalize_location_forecast(
    raw_payload: dict[str, Any],
) -> NormalizedLocationForecast:
    """Normalize a single-location Open-Meteo forecast payload into hourly UTC slots."""
    if not isinstance(raw_payload, dict):
        raise WeatherNormalizationError("Open-Meteo location payload must be an object.")

    hourly = raw_payload.get("hourly")
    hourly_units = raw_payload.get("hourly_units")
    if not isinstance(hourly, dict):
        raise WeatherNormalizationError("Open-Meteo response is missing 'hourly' object.")
    if not isinstance(hourly_units, dict):
        raise WeatherNormalizationError("Open-Meteo response is missing 'hourly_units' object.")

    raw_times = hourly.get("time")
    if not isinstance(raw_times, list) or not raw_times:
        raise WeatherNormalizationError("Open-Meteo 'hourly.time' must be a non-empty list.")

    wind_arr = hourly.get("wind_speed_10m")
    rain_arr = hourly.get("rain")
    showers_arr = hourly.get("showers")
    snow_arr = hourly.get("snowfall")

    wind_factor = _resolve_unit_factor(
        hourly_units,
        "wind_speed_10m",
        _WIND_UNIT_TO_MPH,
        required_if_present=wind_arr is not None,
    )
    rain_factor = _resolve_unit_factor(
        hourly_units,
        "rain",
        _PRECIP_UNIT_TO_INCH,
        required_if_present=rain_arr is not None,
    )
    showers_factor = _resolve_unit_factor(
        hourly_units,
        "showers",
        _PRECIP_UNIT_TO_INCH,
        required_if_present=showers_arr is not None,
    )
    snow_factor = _resolve_unit_factor(
        hourly_units,
        "snowfall",
        _PRECIP_UNIT_TO_INCH,
        required_if_present=snow_arr is not None,
    )

    slots: dict[int, _HourlySlot] = {}
    for idx, raw_epoch in enumerate(raw_times):
        if isinstance(raw_epoch, bool) or not isinstance(raw_epoch, (int, float)):
            raise WeatherNormalizationError(
                f"Invalid Open-Meteo unixtime entry at index {idx}."
            )
        epoch_float = float(raw_epoch)
        if not math.isfinite(epoch_float):
            raise WeatherNormalizationError(
                f"Non-finite Open-Meteo unixtime entry at index {idx}."
            )
        epoch = int(round(epoch_float))

        raw_wind = (
            wind_arr[idx]
            if isinstance(wind_arr, list) and idx < len(wind_arr)
            else None
        )
        raw_rain = (
            rain_arr[idx]
            if isinstance(rain_arr, list) and idx < len(rain_arr)
            else None
        )
        raw_showers = (
            showers_arr[idx]
            if isinstance(showers_arr, list) and idx < len(showers_arr)
            else None
        )
        raw_snow = (
            snow_arr[idx]
            if isinstance(snow_arr, list) and idx < len(snow_arr)
            else None
        )

        wind_mph = normalize_numeric_measurement(raw_wind, wind_factor, "wind_speed_10m")
        rain_val = normalize_numeric_measurement(raw_rain, rain_factor, "rain")
        showers_val = normalize_numeric_measurement(raw_showers, showers_factor, "showers")
        snow_in_hr = normalize_numeric_measurement(raw_snow, snow_factor, "snowfall")

        # Never treat missing rain or missing showers as 0
        rain_in_hr = (
            (rain_val + showers_val)
            if (rain_val is not None and showers_val is not None)
            else None
        )

        slots[epoch] = _HourlySlot(
            wind_speed_mph=wind_mph,
            rain_in_hr=rain_in_hr,
            snowfall_in_hr=snow_in_hr,
        )

    epochs = sorted(slots.keys())
    return NormalizedLocationForecast(
        slots=slots,
        min_epoch=epochs[0],
        max_epoch=epochs[-1],
    )


def match_weather_at_timestamp(
    forecast: NormalizedLocationForecast | None,
    target_dt: datetime,
) -> WeatherObservation:
    """Match forecast observations to an exact UTC target timestamp.

    - Wind (wind_speed_10m) is treated as an instantaneous reading at the hour
      and linearly interpolated between surrounding hourly timestamps.
    - Rain (rain + showers) and snowfall are preceding-hour accumulations; for
      an ETA between hours (e.g. 14:35), the observation at the end of that
      interval (15:00, covering 14:00-15:00) is selected. At an exact hour
      boundary (14:00), the preceding-hour observation ending at 14:00 is used.
    """
    target_utc = target_dt.astimezone(timezone.utc)
    iso_ts = _format_utc_iso(target_utc)
    target_epoch = target_utc.timestamp()

    if (
        forecast is None
        or not forecast.slots
        or target_epoch < forecast.min_epoch
        or target_epoch > forecast.max_epoch
    ):
        return WeatherObservation(
            forecast_timestamp_utc=iso_ts,
            wind_speed_mph=None,
            rain_in_hr=None,
            snowfall_in_hr=None,
            missing_fields=("wind_speed_mph", "rain_in_hr", "snowfall_in_hr"),
            is_complete=False,
        )

    h0 = int(math.floor(target_epoch / 3600.0)) * 3600
    is_exact_hour = abs(target_epoch - h0) < 1e-6
    h1 = h0 if is_exact_hour else h0 + 3600

    # 1. Instantaneous wind matching / linear interpolation
    wind_mph: float | None = None
    if is_exact_hour:
        slot0 = forecast.slots.get(h0)
        if slot0 is not None:
            wind_mph = slot0.wind_speed_mph
    else:
        slot0 = forecast.slots.get(h0)
        slot1 = forecast.slots.get(h1)
        if (
            slot0 is not None
            and slot1 is not None
            and slot0.wind_speed_mph is not None
            and slot1.wind_speed_mph is not None
        ):
            alpha = (target_epoch - h0) / 3600.0
            wind_mph = slot0.wind_speed_mph + alpha * (
                slot1.wind_speed_mph - slot0.wind_speed_mph
            )

    # 2. Preceding-hour rain and snowfall matching
    slot_end = forecast.slots.get(h1)
    rain_in_hr = slot_end.rain_in_hr if slot_end is not None else None
    snowfall_in_hr = slot_end.snowfall_in_hr if slot_end is not None else None

    missing: list[str] = []
    if wind_mph is None:
        missing.append("wind_speed_mph")
    if rain_in_hr is None:
        missing.append("rain_in_hr")
    if snowfall_in_hr is None:
        missing.append("snowfall_in_hr")

    return WeatherObservation(
        forecast_timestamp_utc=iso_ts,
        wind_speed_mph=wind_mph,
        rain_in_hr=rain_in_hr,
        snowfall_in_hr=snowfall_in_hr,
        missing_fields=tuple(missing),
        is_complete=len(missing) == 0,
    )


def _build_cache_key(
    norm_coord: tuple[float, float],
    start_hour_utc: datetime,
    end_hour_utc: datetime,
) -> str:
    start_str = format_open_meteo_hour(start_hour_utc)
    end_str = format_open_meteo_hour(end_hour_utc)
    return (
        f"open_meteo:v1:{norm_coord[0]:.4f},{norm_coord[1]:.4f}:"
        f"{start_str}:{end_str}:mph:inch"
    )


def fetch_forecasts_for_coordinates(
    coordinates: Sequence[tuple[float, float]],
    *,
    start_hour_utc: datetime,
    end_hour_utc: datetime,
    client: OpenMeteoClient | None = None,
    request_id: str | None = None,
) -> tuple[dict[tuple[float, float], NormalizedLocationForecast | None], list[str]]:
    """Deduplicate coordinates, check cache, batch-fetch misses, and normalize."""
    req_id = request_id or uuid.uuid4().hex[:12]
    unique_coords: list[tuple[float, float]] = []
    seen_coords: set[tuple[float, float]] = set()
    for lat, lon in coordinates:
        norm = _normalize_coord_key(lat, lon)
        if norm not in seen_coords:
            seen_coords.add(norm)
            unique_coords.append(norm)

    if not unique_coords:
        return {}, []

    ttl_seconds = int(getattr(settings, "WEATHER_CACHE_TTL_SECONDS", 600))
    forecasts_by_coord: dict[tuple[float, float], NormalizedLocationForecast | None] = {}
    uncached_coords: list[tuple[float, float]] = []

    for norm in unique_coords:
        if ttl_seconds > 0:
            cached = cache.get(_build_cache_key(norm, start_hour_utc, end_hour_utc))
            if isinstance(cached, NormalizedLocationForecast):
                forecasts_by_coord[norm] = cached
                continue
        uncached_coords.append(norm)

    warnings: list[str] = []
    if uncached_coords:
        om_client = client or OpenMeteoClient()
        try:
            raw_results = om_client.fetch_forecasts(
                uncached_coords,
                start_hour_utc=start_hour_utc,
                end_hour_utc=end_hour_utc,
                request_id=req_id,
            )
            for norm, raw_payload in zip(uncached_coords, raw_results, strict=True):
                try:
                    normalized = normalize_location_forecast(raw_payload)
                except WeatherNormalizationError as exc:
                    logger.warning(
                        "[request_id=%s] Invalid weather data for %s: %s",
                        req_id,
                        norm,
                        exc,
                    )
                    forecasts_by_coord[norm] = None
                    if not warnings:
                        warnings.append(
                            "Some Open-Meteo weather observations contained invalid values and were marked unavailable."
                        )
                    continue

                forecasts_by_coord[norm] = normalized
                if ttl_seconds > 0:
                    cache.set(
                        _build_cache_key(norm, start_hour_utc, end_hour_utc),
                        normalized,
                        timeout=ttl_seconds,
                    )
        except OpenMeteoError as exc:
            logger.warning(
                "[request_id=%s] Open-Meteo unavailable (%s): %s",
                req_id,
                exc.error_code,
                exc.message,
            )
            for norm in uncached_coords:
                forecasts_by_coord.setdefault(norm, None)
            warnings.append(
                f"Weather forecasts temporarily unavailable ({exc.message}) Routes and checkpoints were preserved with unavailable weather status."
            )

    return forecasts_by_coord, warnings


def attach_weather_to_routes(
    routes: Sequence[NormalizedRoute],
    *,
    departure_time: datetime | str,
    client: OpenMeteoClient | None = None,
    request_id: str | None = None,
) -> tuple[list[NormalizedRoute], ForecastSlider, WeatherAttribution, list[str]]:
    """Fetch forecasts and attach ETA weather plus 0-48h slider data to routes."""
    req_id = request_id or uuid.uuid4().hex[:12]
    departure_utc = parse_departure_utc(departure_time)
    departure_str = (
        departure_time
        if isinstance(departure_time, str)
        else departure_time.isoformat()
    )

    slider_end_utc = departure_utc + timedelta(hours=FORECAST_SLIDER_END_OFFSET_HOURS)

    all_coords: list[tuple[float, float]] = []
    min_dt = departure_utc
    max_dt = slider_end_utc

    checkpoint_etas: dict[tuple[str, str], datetime] = {}
    for route in routes:
        for cp in route.checkpoints:
            all_coords.append((cp.latitude, cp.longitude))
            cp_dt = parse_departure_utc(cp.estimated_arrival_time)
            checkpoint_etas[(route.route_id, cp.checkpoint_id)] = cp_dt
            if cp_dt < min_dt:
                min_dt = cp_dt
            if cp_dt > max_dt:
                max_dt = cp_dt

    window_start_utc = _floor_hour_utc(min_dt)
    window_end_utc = _ceil_hour_utc(max_dt)

    forecasts_by_coord, warnings = fetch_forecasts_for_coordinates(
        all_coords,
        start_hour_utc=window_start_utc,
        end_hour_utc=window_end_utc,
        client=client,
        request_id=req_id,
    )

    enriched_routes: list[NormalizedRoute] = []
    for route in routes:
        enriched_checkpoints: list[Checkpoint] = []
        for cp in route.checkpoints:
            norm_coord = _normalize_coord_key(cp.latitude, cp.longitude)
            forecast = forecasts_by_coord.get(norm_coord)
            eta_dt = checkpoint_etas[(route.route_id, cp.checkpoint_id)]
            weather_obs = match_weather_at_timestamp(forecast, eta_dt)
            enriched_checkpoints.append(replace(cp, weather_at_eta=weather_obs))
        enriched_routes.append(replace(route, checkpoints=enriched_checkpoints))

    slider_frames: list[ForecastSliderFrame] = []
    for offset in range(
        FORECAST_SLIDER_START_OFFSET_HOURS,
        FORECAST_SLIDER_END_OFFSET_HOURS + 1,
        FORECAST_SLIDER_STEP_HOURS,
    ):
        frame_dt = departure_utc + timedelta(hours=offset)
        frame_obs: list[SliderCheckpointObservation] = []
        for route in enriched_routes:
            for cp in route.checkpoints:
                norm_coord = _normalize_coord_key(cp.latitude, cp.longitude)
                forecast = forecasts_by_coord.get(norm_coord)
                matched = match_weather_at_timestamp(forecast, frame_dt)
                frame_obs.append(
                    SliderCheckpointObservation(
                        route_id=route.route_id,
                        checkpoint_id=cp.checkpoint_id,
                        latitude=cp.latitude,
                        longitude=cp.longitude,
                        wind_speed_mph=matched.wind_speed_mph,
                        rain_in_hr=matched.rain_in_hr,
                        snowfall_in_hr=matched.snowfall_in_hr,
                        missing_fields=matched.missing_fields,
                    )
                )
        slider_frames.append(
            ForecastSliderFrame(
                offset_hours=offset,
                timestamp_utc=_format_utc_iso(frame_dt),
                observations=frame_obs,
            )
        )

    forecast_slider = ForecastSlider(
        departure_time=departure_str,
        start_offset_hours=FORECAST_SLIDER_START_OFFSET_HOURS,
        end_offset_hours=FORECAST_SLIDER_END_OFFSET_HOURS,
        step_hours=FORECAST_SLIDER_STEP_HOURS,
        frames=slider_frames,
    )

    return enriched_routes, forecast_slider, WeatherAttribution(), warnings
