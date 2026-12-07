"""DRF views for the REST API."""

from __future__ import annotations

import logging
import uuid
from dataclasses import asdict, replace

from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from api.serializers import (
    HealthCheckSerializer,
    LocationAutocompleteQuerySerializer,
    RouteRequestSerializer,
)
from services.geocoding_service import autocomplete_locations
from services.health_service import get_health_status
from services.ors_client import OrsServiceError
from services.route_analysis_service import RouteAnalysisError, analyze_routes_safety
from services.routing_service import Waypoint, generate_truck_routes
from services.weather_service import attach_weather_to_routes

logger = logging.getLogger(__name__)


def _ors_error_response(exc: OrsServiceError) -> Response:
    return Response(
        {
            "status": "error",
            "error_code": exc.error_code,
            "detail": exc.message,
            "request_id": exc.request_id,
        },
        status=exc.status_code,
    )


class HealthCheckView(APIView):
    """GET /api/health/ endpoint returning backend and database status."""

    authentication_classes = []
    permission_classes = []

    def get(self, request: Request) -> Response:
        """Return service health status with HTTP 200 when healthy, 503 when degraded."""
        health = get_health_status()
        serializer = HealthCheckSerializer(instance=asdict(health))
        http_status = (
            status.HTTP_200_OK
            if health.status == "ok"
            else status.HTTP_503_SERVICE_UNAVAILABLE
        )
        return Response(serializer.data, status=http_status)


class LocationAutocompleteView(APIView):
    """GET /api/locations/autocomplete/?q=...&limit=... endpoint."""

    authentication_classes = []
    permission_classes = []

    def get(self, request: Request) -> Response:
        request_id = uuid.uuid4().hex[:12]
        serializer = LocationAutocompleteQuerySerializer(data=request.query_params)
        if not serializer.is_valid():
            return Response(
                {
                    "status": "error",
                    "error_code": "validation_error",
                    "detail": serializer.errors,
                    "request_id": request_id,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        validated = serializer.validated_data
        try:
            suggestions = autocomplete_locations(
                query=validated["q"],
                limit=validated["limit"],
                request_id=request_id,
            )
        except OrsServiceError as exc:
            return _ors_error_response(exc)
        except Exception:
            logger.exception("[request_id=%s] Unexpected autocomplete error.", request_id)
            return Response(
                {
                    "status": "error",
                    "error_code": "internal_server_error",
                    "detail": "An unexpected error occurred while searching locations.",
                    "request_id": request_id,
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        return Response(
            {
                "status": "success",
                "count": len(suggestions),
                "suggestions": [asdict(item) for item in suggestions],
            },
            status=status.HTTP_200_OK,
        )


class TruckRouteListView(APIView):
    """POST /api/routes/ endpoint generating up to 3 distinct ORS HGV routes."""

    authentication_classes = []
    permission_classes = []

    def post(self, request: Request) -> Response:
        request_id = uuid.uuid4().hex[:12]
        serializer = RouteRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(
                {
                    "status": "error",
                    "error_code": "validation_error",
                    "detail": serializer.errors,
                    "request_id": request_id,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        data = serializer.validated_data
        origin = Waypoint(
            latitude=data["origin"]["latitude"],
            longitude=data["origin"]["longitude"],
            label=data["origin"].get("label"),
        )
        destination = Waypoint(
            latitude=data["destination"]["latitude"],
            longitude=data["destination"]["longitude"],
            label=data["destination"].get("label"),
        )

        try:
            result = generate_truck_routes(
                origin=origin,
                destination=destination,
                departure_time=data["departure_time"],
                checkpoint_interval_miles=data["checkpoint_interval_miles"],
                cargo_weight_lb=data["cargo_weight_lb"],
                request_id=request_id,
            )
        except OrsServiceError as exc:
            return _ors_error_response(exc)
        except Exception:
            logger.exception("[request_id=%s] Unexpected truck routing error.", request_id)
            return Response(
                {
                    "status": "error",
                    "error_code": "internal_server_error",
                    "detail": "An unexpected error occurred while generating truck routes.",
                    "request_id": request_id,
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        enriched_routes, forecast_slider, attribution, weather_warnings = (
            attach_weather_to_routes(
                result.routes,
                departure_time=data["departure_time"],
                request_id=request_id,
            )
        )

        try:
            analyzed_routes, recommendation = analyze_routes_safety(
                enriched_routes,
                cargo_weight_lb=data["cargo_weight_lb"],
                request_id=request_id,
            )
        except RouteAnalysisError as exc:
            return Response(
                {
                    "status": "error",
                    "error_code": "route_analysis_failed",
                    "detail": exc.message,
                    "request_id": request_id,
                },
                status=exc.status_code,
            )

        enriched_result = replace(
            result,
            routes=analyzed_routes,
            recommendation=recommendation,
            forecast_slider=forecast_slider,
            weather_attribution=attribution,
            warnings=[*result.warnings, *weather_warnings],
        )

        return Response(asdict(enriched_result), status=status.HTTP_200_OK)
