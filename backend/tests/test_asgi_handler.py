"""Tests verifying Django ASGI export and AWS Lambda Mangum handler integration."""

from __future__ import annotations

import json

from django.core.handlers.asgi import ASGIHandler
from django.test import TestCase
from mangum import Mangum

from config.asgi import application, handler


class LambdaAsgiHandlerTests(TestCase):
    """Ensure the Django ASGI application and Mangum Lambda handler load cleanly."""

    def test_asgi_application_and_mangum_handler_are_exported(self) -> None:
        self.assertIsInstance(application, ASGIHandler)
        self.assertIsInstance(handler, Mangum)
        self.assertEqual(handler.lifespan, "off")

    def test_mangum_handler_serves_health_endpoint_via_function_url_event(self) -> None:
        event = {
            "version": "2.0",
            "routeKey": "$default",
            "rawPath": "/api/health/",
            "rawQueryString": "",
            "headers": {
                "host": "localhost",
                "accept": "application/json",
            },
            "requestContext": {
                "accountId": "anonymous",
                "apiId": "lambda-url",
                "domainName": "localhost",
                "domainPrefix": "lambda-url",
                "http": {
                    "method": "GET",
                    "path": "/api/health/",
                    "protocol": "HTTP/1.1",
                    "sourceIp": "127.0.0.1",
                    "userAgent": "test-client",
                },
                "requestId": "test-req-1",
                "routeKey": "$default",
                "stage": "$default",
                "time": "08/Dec/2026:00:00:00 +0000",
                "timeEpoch": 1796688000000,
            },
            "isBase64Encoded": False,
        }

        response = handler(event, None)
        self.assertEqual(response["statusCode"], 200)
        body = json.loads(response["body"])
        self.assertEqual(body["status"], "ok")
        self.assertEqual(body["service"], "weather-aware-truck-routing-api")

    def test_mangum_handler_handles_path_without_trailing_slash_without_redirect(self) -> None:
        event = {
            "version": "2.0",
            "routeKey": "$default",
            "rawPath": "/api/health",
            "rawQueryString": "",
            "headers": {
                "host": "localhost",
                "accept": "application/json",
            },
            "requestContext": {
                "accountId": "anonymous",
                "apiId": "lambda-url",
                "domainName": "localhost",
                "domainPrefix": "lambda-url",
                "http": {
                    "method": "GET",
                    "path": "/api/health",
                    "protocol": "HTTP/1.1",
                    "sourceIp": "127.0.0.1",
                    "userAgent": "test-client",
                },
                "requestId": "test-req-2",
                "routeKey": "$default",
                "stage": "$default",
                "time": "08/Dec/2026:00:00:00 +0000",
                "timeEpoch": 1796688000000,
            },
            "isBase64Encoded": False,
        }

        response = handler(event, None)
        self.assertEqual(response["statusCode"], 200)
        body = json.loads(response["body"])
        self.assertEqual(body["status"], "ok")
