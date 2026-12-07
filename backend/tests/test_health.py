"""Tests for the health-check endpoint, service layer, and CORS headers."""

from __future__ import annotations

from unittest.mock import patch

from django.test import override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase


class HealthCheckEndpointTests(APITestCase):
    """Verify /api/health/ behavior under healthy and degraded conditions."""

    def test_health_check_returns_ok_and_expected_fields(self) -> None:
        """GET /api/health/ should return 200 OK with structured status metadata."""
        url = reverse("api:health-check")
        response = self.client.get(url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        payload = response.json()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["service"], "weather-aware-truck-routing-api")
        self.assertEqual(payload["database"], "connected")
        self.assertIn("version", payload)
        self.assertIn("timestamp", payload)

    @patch("services.health_service.check_database_connection", return_value="unavailable")
    def test_health_check_returns_503_when_database_unavailable(
        self, _mock_db_check: object
    ) -> None:
        """GET /api/health/ should return 503 Service Unavailable if database check fails."""
        url = reverse("api:health-check")
        response = self.client.get(url)

        self.assertEqual(response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        payload = response.json()
        self.assertEqual(payload["status"], "degraded")
        self.assertEqual(payload["database"], "unavailable")

    @override_settings(CORS_ALLOWED_ORIGINS=["http://localhost:5173"])
    def test_cors_allows_configured_frontend_origin(self) -> None:
        """CORS middleware should include Access-Control-Allow-Origin for allowed origins."""
        url = reverse("api:health-check")
        response = self.client.get(url, HTTP_ORIGIN="http://localhost:5173")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.headers.get("Access-Control-Allow-Origin"),
            "http://localhost:5173",
        )

    @override_settings(CORS_ALLOWED_ORIGINS=["http://localhost:5173"])
    def test_cors_blocks_unconfigured_origin(self) -> None:
        """CORS middleware should omit Access-Control-Allow-Origin for disallowed origins."""
        url = reverse("api:health-check")
        response = self.client.get(url, HTTP_ORIGIN="http://evil.example.com")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIsNone(response.headers.get("Access-Control-Allow-Origin"))
