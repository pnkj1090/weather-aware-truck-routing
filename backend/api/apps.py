"""Django application configuration for the API app."""

from django.apps import AppConfig


class ApiConfig(AppConfig):
    """Configuration for the REST API app."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "api"
