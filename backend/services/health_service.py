"""Health check service for verifying application and database readiness."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal

from django.conf import settings
from django.db import DatabaseError, connections

HealthState = Literal["ok", "degraded"]
DatabaseState = Literal["connected", "unavailable"]


@dataclass(frozen=True, slots=True)
class HealthStatus:
    """Structured health status returned by the health check service."""

    status: HealthState
    service: str
    version: str
    database: DatabaseState
    timestamp: str


def check_database_connection() -> DatabaseState:
    """Verify default SQLite/Django database connectivity."""
    try:
        connection = connections["default"]
        connection.ensure_connection()
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        return "connected"
    except DatabaseError:
        return "unavailable"


def get_health_status() -> HealthStatus:
    """Build the current application health payload without exposing secrets."""
    db_status = check_database_connection()
    overall_status: HealthState = "ok" if db_status == "connected" else "degraded"
    return HealthStatus(
        status=overall_status,
        service="weather-aware-truck-routing-api",
        version=getattr(settings, "APP_VERSION", "0.1.0"),
        database=db_status,
        timestamp=datetime.now(timezone.utc).isoformat(),
    )
