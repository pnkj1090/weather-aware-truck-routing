"""DRF serializers for API endpoints."""

from __future__ import annotations

import math
from typing import Any

from rest_framework import serializers

from services.checkpoint_service import (
    ALLOWED_CHECKPOINT_INTERVALS,
    DEFAULT_CHECKPOINT_INTERVAL_MILES,
)
from services.geocoding_service import (
    MAX_AUTOCOMPLETE_LIMIT,
    MAX_AUTOCOMPLETE_QUERY_LENGTH,
    MIN_AUTOCOMPLETE_QUERY_LENGTH,
)
from services.ors_client import OrsValidationError
from services.routing_service import parse_rfc3339_departure_time


class HealthCheckSerializer(serializers.Serializer):
    """Serializer representing the service health check response."""

    status = serializers.ChoiceField(choices=["ok", "degraded"])
    service = serializers.CharField()
    version = serializers.CharField()
    database = serializers.ChoiceField(choices=["connected", "unavailable"])
    timestamp = serializers.CharField()


class LocationAutocompleteQuerySerializer(serializers.Serializer):
    """Validate GET /api/locations/autocomplete/ query parameters."""

    q = serializers.CharField(
        required=True,
        allow_blank=False,
        trim_whitespace=True,
        min_length=MIN_AUTOCOMPLETE_QUERY_LENGTH,
        max_length=MAX_AUTOCOMPLETE_QUERY_LENGTH,
    )
    limit = serializers.IntegerField(
        required=False,
        default=MAX_AUTOCOMPLETE_LIMIT,
        min_value=1,
        max_value=MAX_AUTOCOMPLETE_LIMIT,
    )


class WaypointSerializer(serializers.Serializer):
    """Validate a geographic waypoint with latitude, longitude, and optional label."""

    latitude = serializers.FloatField(required=True, min_value=-90.0, max_value=90.0)
    longitude = serializers.FloatField(required=True, min_value=-180.0, max_value=180.0)
    label = serializers.CharField(
        required=False,
        allow_blank=True,
        allow_null=True,
        max_length=255,
    )

    def validate_latitude(self, value: float) -> float:
        if not math.isfinite(value):
            raise serializers.ValidationError("Latitude must be a finite number.")
        return value

    def validate_longitude(self, value: float) -> float:
        if not math.isfinite(value):
            raise serializers.ValidationError("Longitude must be a finite number.")
        return value


class RouteRequestSerializer(serializers.Serializer):
    """Validate POST /api/routes/ payload."""

    origin = WaypointSerializer(required=True)
    destination = WaypointSerializer(required=True)
    departure_time = serializers.CharField(
        required=True,
        allow_blank=False,
        trim_whitespace=True,
    )
    checkpoint_interval_miles = serializers.IntegerField(
        required=False,
        default=DEFAULT_CHECKPOINT_INTERVAL_MILES,
    )
    cargo_weight_lb = serializers.FloatField(
        required=True,
        allow_null=False,
        min_value=0.0,
    )

    def validate_departure_time(self, value: str) -> str:
        try:
            return parse_rfc3339_departure_time(value)
        except OrsValidationError as exc:
            raise serializers.ValidationError(exc.message) from exc

    def validate_checkpoint_interval_miles(self, value: int) -> int:
        raw = self.initial_data.get("checkpoint_interval_miles")
        if isinstance(raw, bool):
            raise serializers.ValidationError(
                "checkpoint_interval_miles must be an integer (10, 25, or 50)."
            )
        if value not in ALLOWED_CHECKPOINT_INTERVALS:
            raise serializers.ValidationError(
                f"checkpoint_interval_miles must be one of {list(ALLOWED_CHECKPOINT_INTERVALS)}."
            )
        return value

    def validate_cargo_weight_lb(self, value: float) -> float:
        raw = self.initial_data.get("cargo_weight_lb")
        if isinstance(raw, bool):
            raise serializers.ValidationError(
                "cargo_weight_lb must be a finite non-negative number."
            )
        if not math.isfinite(value) or value < 0.0:
            raise serializers.ValidationError(
                "cargo_weight_lb must be a finite non-negative number."
            )
        return value

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        origin = attrs["origin"]
        destination = attrs["destination"]
        if (
            abs(origin["latitude"] - destination["latitude"]) < 1e-6
            and abs(origin["longitude"] - destination["longitude"]) < 1e-6
        ):
            raise serializers.ValidationError(
                "Origin and destination coordinates cannot be identical."
            )
        return attrs
