"""HTTP client for the free Open-Meteo Forecast API (no API key required)."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Sequence
from datetime import datetime, timezone
from typing import Any, Final

import requests
from django.conf import settings

logger = logging.getLogger(__name__)

OPEN_METEO_HOURLY_VARIABLES: Final[tuple[str, ...]] = (
    "wind_speed_10m",
    "rain",
    "showers",
    "snowfall",
)
DEFAULT_OPEN_METEO_BATCH_SIZE: Final[int] = 20


class OpenMeteoError(Exception):
    """Base exception for Open-Meteo forecast retrieval failures."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int = 502,
        error_code: str = "open_meteo_error",
        request_id: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.error_code = error_code
        self.request_id = request_id


class OpenMeteoRateLimitError(OpenMeteoError):
    """Raised when Open-Meteo returns HTTP 429."""

    def __init__(self, message: str, *, request_id: str | None = None) -> None:
        super().__init__(
            message,
            status_code=429,
            error_code="open_meteo_rate_limited",
            request_id=request_id,
        )


class OpenMeteoValidationError(OpenMeteoError):
    """Raised when Open-Meteo rejects forecast parameters (HTTP 400)."""

    def __init__(self, message: str, *, request_id: str | None = None) -> None:
        super().__init__(
            message,
            status_code=400,
            error_code="open_meteo_invalid_request",
            request_id=request_id,
        )


class OpenMeteoTimeoutError(OpenMeteoError):
    """Raised when an Open-Meteo request times out."""

    def __init__(self, message: str, *, request_id: str | None = None) -> None:
        super().__init__(
            message,
            status_code=504,
            error_code="open_meteo_timeout",
            request_id=request_id,
        )


class OpenMeteoConnectionError(OpenMeteoError):
    """Raised when a connection error prevents reaching Open-Meteo."""

    def __init__(self, message: str, *, request_id: str | None = None) -> None:
        super().__init__(
            message,
            status_code=502,
            error_code="open_meteo_connection_error",
            request_id=request_id,
        )


class OpenMeteoBadResponseError(OpenMeteoError):
    """Raised when Open-Meteo returns 5xx, malformed JSON, or incomplete location payloads."""

    def __init__(self, message: str, *, request_id: str | None = None) -> None:
        super().__init__(
            message,
            status_code=502,
            error_code="open_meteo_bad_response",
            request_id=request_id,
        )


def format_open_meteo_hour(dt: datetime) -> str:
    """Format a timezone-aware datetime as a UTC hour string accepted by Open-Meteo."""
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:00")


class OpenMeteoClient:
    """Reusable, batched HTTP client for Open-Meteo Forecast API."""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        timeout_seconds: float | None = None,
        batch_size: int | None = None,
        session: requests.Session | None = None,
    ) -> None:
        self._base_url = (
            base_url
            if base_url is not None
            else getattr(settings, "OPEN_METEO_BASE_URL", "https://api.open-meteo.com/v1")
        ).strip().rstrip("/")
        self._timeout_seconds = (
            timeout_seconds
            if timeout_seconds is not None
            else float(getattr(settings, "OPEN_METEO_TIMEOUT_SECONDS", 15.0))
        )
        self._batch_size = max(
            1,
            batch_size
            if batch_size is not None
            else int(getattr(settings, "OPEN_METEO_BATCH_SIZE", DEFAULT_OPEN_METEO_BATCH_SIZE)),
        )
        self._session = session

    @property
    def batch_size(self) -> int:
        """Maximum number of coordinates sent per Open-Meteo request."""
        return self._batch_size

    def fetch_batch_forecasts(
        self,
        coordinates: Sequence[tuple[float, float]],
        *,
        start_hour_utc: datetime,
        end_hour_utc: datetime,
        request_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Fetch hourly forecasts for a single batch of (latitude, longitude) pairs."""
        req_id = request_id or uuid.uuid4().hex[:12]
        if not coordinates:
            return []
        if len(coordinates) > self._batch_size:
            raise OpenMeteoValidationError(
                f"Batch size {len(coordinates)} exceeds configured limit {self._batch_size}.",
                request_id=req_id,
            )

        endpoint = f"{self._base_url}/forecast"
        params = {
            "latitude": ",".join(f"{lat:.6f}".rstrip("0").rstrip(".") if "." in f"{lat:.6f}" else f"{lat}" for lat, _ in coordinates),
            "longitude": ",".join(f"{lon:.6f}".rstrip("0").rstrip(".") if "." in f"{lon:.6f}" else f"{lon}" for _, lon in coordinates),
            "hourly": ",".join(OPEN_METEO_HOURLY_VARIABLES),
            "wind_speed_unit": "mph",
            "precipitation_unit": "inch",
            "timezone": "UTC",
            "timeformat": "unixtime",
            "start_hour": format_open_meteo_hour(start_hour_utc),
            "end_hour": format_open_meteo_hour(end_hour_utc),
        }

        logger.info(
            "[request_id=%s] Open-Meteo GET %s (%d location(s))",
            req_id,
            endpoint,
            len(coordinates),
        )

        requester = self._session if self._session is not None else requests
        try:
            response = requester.get(
                endpoint,
                params=params,
                headers={"Accept": "application/json"},
                timeout=self._timeout_seconds,
            )
        except requests.Timeout as exc:
            logger.warning(
                "[request_id=%s] Open-Meteo request timed out (%s).",
                req_id,
                type(exc).__name__,
            )
            raise OpenMeteoTimeoutError(
                "Open-Meteo weather forecast request timed out.",
                request_id=req_id,
            ) from exc
        except requests.RequestException as exc:
            logger.error(
                "[request_id=%s] Open-Meteo connection failed (%s).",
                req_id,
                type(exc).__name__,
            )
            raise OpenMeteoConnectionError(
                "Unable to connect to Open-Meteo forecast service.",
                request_id=req_id,
            ) from exc

        status_code = response.status_code
        if status_code == 429:
            logger.warning("[request_id=%s] Open-Meteo rate limit exceeded (429).", req_id)
            raise OpenMeteoRateLimitError(
                "Open-Meteo rate limit exceeded. Weather forecasts are temporarily unavailable.",
                request_id=req_id,
            )
        if status_code == 400:
            logger.warning("[request_id=%s] Open-Meteo rejected request parameters (400).", req_id)
            raise OpenMeteoValidationError(
                "Open-Meteo rejected the forecast query parameters.",
                request_id=req_id,
            )
        if status_code < 200 or status_code >= 300:
            logger.error(
                "[request_id=%s] Open-Meteo upstream error HTTP %s.",
                req_id,
                status_code,
            )
            raise OpenMeteoBadResponseError(
                f"Open-Meteo returned unexpected HTTP status {status_code}.",
                request_id=req_id,
            )

        try:
            payload = response.json()
        except ValueError as exc:
            logger.error("[request_id=%s] Open-Meteo returned invalid JSON.", req_id)
            raise OpenMeteoBadResponseError(
                "Open-Meteo returned malformed JSON.",
                request_id=req_id,
            ) from exc

        expected_count = len(coordinates)
        if expected_count == 1:
            if isinstance(payload, dict):
                return [payload]
            if isinstance(payload, list) and len(payload) == 1 and isinstance(payload[0], dict):
                return [payload[0]]
            raise OpenMeteoBadResponseError(
                "Open-Meteo returned an unexpected single-location response structure.",
                request_id=req_id,
            )

        if not isinstance(payload, list):
            raise OpenMeteoBadResponseError(
                "Open-Meteo multi-location response must be a JSON array.",
                request_id=req_id,
            )
        if len(payload) != expected_count:
            raise OpenMeteoBadResponseError(
                f"Open-Meteo returned {len(payload)} location(s) for a batch of {expected_count}.",
                request_id=req_id,
            )
        for item in payload:
            if not isinstance(item, dict):
                raise OpenMeteoBadResponseError(
                    "Open-Meteo multi-location batch contains a non-object entry.",
                    request_id=req_id,
                )
        return payload

    def fetch_forecasts(
        self,
        coordinates: Sequence[tuple[float, float]],
        *,
        start_hour_utc: datetime,
        end_hour_utc: datetime,
        request_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Fetch hourly forecasts across multiple batches respecting batch_size."""
        req_id = request_id or uuid.uuid4().hex[:12]
        results: list[dict[str, Any]] = []
        for start_idx in range(0, len(coordinates), self._batch_size):
            batch = coordinates[start_idx : start_idx + self._batch_size]
            results.extend(
                self.fetch_batch_forecasts(
                    batch,
                    start_hour_utc=start_hour_utc,
                    end_hour_utc=end_hour_utc,
                    request_id=req_id,
                )
            )
        return results
