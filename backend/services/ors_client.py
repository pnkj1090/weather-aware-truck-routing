"""Shared HTTP client for OpenRouteService (HeiGIT) and Pelias API communication.

Sends the API key exclusively via the Authorization HTTP header, never logs
credentials, enforces configured timeouts, and normalizes provider errors.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

import requests
from django.conf import settings

logger = logging.getLogger(__name__)

_PLACEHOLDER_KEYS = frozenset(
    {
        "",
        "your-ors-api-key",
        "replace-with-ors-api-key",
        "changeme",
    }
)


class OrsServiceError(Exception):
    """Base error for OpenRouteService / Pelias integration failures."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int = 502,
        error_code: str = "ors_service_error",
        request_id: str | None = None,
        provider_code: int | str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.error_code = error_code
        self.request_id = request_id
        self.provider_code = provider_code


class OrsConfigurationError(OrsServiceError):
    """Raised when ORS_API_KEY is missing or unconfigured."""

    def __init__(self, message: str, *, request_id: str | None = None) -> None:
        super().__init__(
            message,
            status_code=503,
            error_code="ors_not_configured",
            request_id=request_id,
        )


class OrsAuthenticationError(OrsServiceError):
    """Raised when OpenRouteService rejects API credentials (401/403)."""

    def __init__(self, message: str, *, request_id: str | None = None) -> None:
        super().__init__(
            message,
            status_code=502,
            error_code="ors_authentication_failed",
            request_id=request_id,
        )


class OrsRateLimitError(OrsServiceError):
    """Raised when OpenRouteService enforces rate or quota limits (429)."""

    def __init__(self, message: str, *, request_id: str | None = None) -> None:
        super().__init__(
            message,
            status_code=429,
            error_code="ors_rate_limited",
            request_id=request_id,
        )


class OrsTimeoutError(OrsServiceError):
    """Raised when an OpenRouteService request times out."""

    def __init__(self, message: str, *, request_id: str | None = None) -> None:
        super().__init__(
            message,
            status_code=504,
            error_code="ors_timeout",
            request_id=request_id,
        )


class OrsConnectionError(OrsServiceError):
    """Raised when a connection failure prevents reaching OpenRouteService."""

    def __init__(self, message: str, *, request_id: str | None = None) -> None:
        super().__init__(
            message,
            status_code=502,
            error_code="ors_connection_error",
            request_id=request_id,
        )


class OrsValidationError(OrsServiceError):
    """Raised when request validation fails or ORS rejects parameters (400/404)."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int = 400,
        error_code: str = "ors_invalid_request",
        request_id: str | None = None,
        provider_code: int | str | None = None,
    ) -> None:
        super().__init__(
            message,
            status_code=status_code,
            error_code=error_code,
            request_id=request_id,
            provider_code=provider_code,
        )


class OrsAlternativeRouteLimitError(OrsValidationError):
    """Raised when ORS rejects alternative_routes due to route distance limits."""

    def __init__(
        self,
        message: str,
        *,
        request_id: str | None = None,
        provider_code: int | str | None = None,
    ) -> None:
        super().__init__(
            message,
            status_code=400,
            error_code="ors_alternative_route_limit",
            request_id=request_id,
            provider_code=provider_code,
        )


class OrsBadResponseError(OrsServiceError):
    """Raised when ORS returns 5xx or malformed/unexpected response payloads."""

    def __init__(self, message: str, *, request_id: str | None = None) -> None:
        super().__init__(
            message,
            status_code=502,
            error_code="ors_bad_response",
            request_id=request_id,
        )


class OrsNoRoutesError(OrsServiceError):
    """Raised when no drivable HGV truck routes are available."""

    def __init__(self, message: str, *, request_id: str | None = None) -> None:
        super().__init__(
            message,
            status_code=404,
            error_code="no_routes_found",
            request_id=request_id,
        )


def _extract_ors_error_info(response: requests.Response) -> tuple[int | str | None, str]:
    """Safely parse ORS error code and message without exposing sensitive data."""
    try:
        body = response.json()
    except ValueError:
        return None, ""
    if not isinstance(body, dict):
        return None, ""

    err = body.get("error")
    if isinstance(err, dict):
        code = err.get("code")
        msg = str(err.get("message") or "")
        return code, msg
    if isinstance(err, str):
        return None, err

    msg = str(body.get("message") or "")
    return None, msg


class OrsClient:
    """Thin, testable HTTP client for OpenRouteService & Pelias endpoints."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        timeout_seconds: float | None = None,
        session: requests.Session | None = None,
    ) -> None:
        self._api_key = (
            api_key
            if api_key is not None
            else getattr(settings, "ORS_API_KEY", "")
        ).strip()
        self._timeout_seconds = (
            timeout_seconds
            if timeout_seconds is not None
            else float(getattr(settings, "ORS_REQUEST_TIMEOUT_SECONDS", 15.0))
        )
        self._session = session

    def _require_api_key(self, request_id: str) -> str:
        if self._api_key.lower() in _PLACEHOLDER_KEYS:
            logger.error(
                "[request_id=%s] ORS_API_KEY is missing or unconfigured.",
                request_id,
            )
            raise OrsConfigurationError(
                "OpenRouteService API key (ORS_API_KEY) is not configured on the backend.",
                request_id=request_id,
            )
        return self._api_key

    def _request_json(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        req_id = request_id or uuid.uuid4().hex[:12]
        api_key = self._require_api_key(req_id)

        sanitized_url = url.split("?", 1)[0]
        headers = {
            "Authorization": api_key,
            "Accept": "application/json, application/geo+json",
        }
        if json_body is not None:
            headers["Content-Type"] = "application/json"

        logger.info("[request_id=%s] ORS %s %s", req_id, method, sanitized_url)

        requester = self._session if self._session is not None else requests
        try:
            if method == "GET":
                response = requester.get(
                    url,
                    params=params,
                    headers=headers,
                    timeout=self._timeout_seconds,
                )
            else:
                response = requester.post(
                    url,
                    json=json_body,
                    headers=headers,
                    timeout=self._timeout_seconds,
                )
        except requests.Timeout as exc:
            logger.warning(
                "[request_id=%s] ORS request timed out (%s) for %s",
                req_id,
                type(exc).__name__,
                sanitized_url,
            )
            raise OrsTimeoutError(
                "OpenRouteService request timed out. Please try again shortly.",
                request_id=req_id,
            ) from exc
        except requests.RequestException as exc:
            logger.error(
                "[request_id=%s] ORS connection failure (%s) for %s",
                req_id,
                type(exc).__name__,
                sanitized_url,
            )
            raise OrsConnectionError(
                "Unable to connect to OpenRouteService API.",
                request_id=req_id,
            ) from exc

        status_code = response.status_code

        if status_code in (401, 403):
            logger.error(
                "[request_id=%s] ORS authentication/authorization failed (HTTP %s) for %s",
                req_id,
                status_code,
                sanitized_url,
            )
            raise OrsAuthenticationError(
                "OpenRouteService API credentials were rejected by upstream provider.",
                request_id=req_id,
            )

        if status_code == 429:
            logger.warning(
                "[request_id=%s] ORS rate limit/quota exceeded (HTTP 429) for %s",
                req_id,
                sanitized_url,
            )
            raise OrsRateLimitError(
                "OpenRouteService rate limit or daily quota exceeded. Please try again later.",
                request_id=req_id,
            )

        if status_code == 404:
            provider_code, provider_msg = _extract_ors_error_info(response)
            lower_msg = provider_msg.lower()
            if provider_code in (2009, 2010) or "route could not be found" in lower_msg:
                raise OrsNoRoutesError(
                    "No drivable HGV truck routes could be found for the specified waypoints.",
                    request_id=req_id,
                )
            raise OrsValidationError(
                "Requested resource was not found by OpenRouteService.",
                status_code=404,
                error_code="ors_not_found",
                request_id=req_id,
                provider_code=provider_code,
            )

        if status_code == 400:
            provider_code, provider_msg = _extract_ors_error_info(response)
            lower_msg = provider_msg.lower()
            if (
                provider_code == 2004
                or "alternative" in lower_msg
                or "100 km" in lower_msg
                or "100000" in lower_msg
            ):
                logger.info(
                    "[request_id=%s] ORS rejected alternative_routes due to distance restriction (code=%s).",
                    req_id,
                    provider_code,
                )
                raise OrsAlternativeRouteLimitError(
                    "Route exceeds OpenRouteService alternative-route distance restriction.",
                    request_id=req_id,
                    provider_code=provider_code,
                )
            if provider_code in (2009, 2010) or "route could not be found" in lower_msg:
                raise OrsNoRoutesError(
                    "No drivable HGV truck routes could be found for the specified waypoints.",
                    request_id=req_id,
                )
            logger.warning(
                "[request_id=%s] ORS rejected request parameters (HTTP 400, code=%s) for %s",
                req_id,
                provider_code,
                sanitized_url,
            )
            raise OrsValidationError(
                "OpenRouteService rejected the request parameters.",
                status_code=400,
                error_code="ors_invalid_request",
                request_id=req_id,
                provider_code=provider_code,
            )

        if status_code < 200 or status_code >= 300:
            logger.error(
                "[request_id=%s] ORS upstream error HTTP %s for %s",
                req_id,
                status_code,
                sanitized_url,
            )
            raise OrsBadResponseError(
                f"OpenRouteService returned an unexpected upstream status ({status_code}).",
                request_id=req_id,
            )

        try:
            payload = response.json()
        except ValueError as exc:
            logger.error(
                "[request_id=%s] ORS returned invalid JSON from %s",
                req_id,
                sanitized_url,
            )
            raise OrsBadResponseError(
                "OpenRouteService returned malformed JSON data.",
                request_id=req_id,
            ) from exc

        if not isinstance(payload, dict):
            logger.error(
                "[request_id=%s] ORS returned non-object JSON (%s) from %s",
                req_id,
                type(payload).__name__,
                sanitized_url,
            )
            raise OrsBadResponseError(
                "OpenRouteService returned an unexpected response structure.",
                request_id=req_id,
            )

        return payload

    def get_json(
        self,
        url: str,
        *,
        params: dict[str, Any],
        request_id: str | None = None,
    ) -> dict[str, Any]:
        """Execute a GET request against OpenRouteService / Pelias."""
        return self._request_json("GET", url, params=params, request_id=request_id)

    def post_json(
        self,
        url: str,
        *,
        json_body: dict[str, Any],
        request_id: str | None = None,
    ) -> dict[str, Any]:
        """Execute a POST request against OpenRouteService."""
        return self._request_json("POST", url, json_body=json_body, request_id=request_id)
