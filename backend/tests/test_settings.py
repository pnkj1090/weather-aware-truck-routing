"""Tests for Django environment parsing and production secret hardening."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
from types import ModuleType
from unittest.mock import patch

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase

from config import settings as app_settings

_SETTINGS_PATH = Path(app_settings.__file__).resolve()


def _load_isolated_settings(env: dict[str, str]) -> ModuleType:
    """Load settings.py in an isolated module namespace without reading real .env files."""
    spec = importlib.util.spec_from_file_location(
        "_isolated_test_config_settings",
        _SETTINGS_PATH,
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("Unable to create module spec for config.settings.")

    module = importlib.util.module_from_spec(spec)
    with patch("dotenv.load_dotenv"), patch.dict(os.environ, env, clear=True):
        spec.loader.exec_module(module)
    return module


class ProductionSettingsHardeningTests(SimpleTestCase):
    """Verify DEBUG, SECRET_KEY, ALLOWED_HOSTS, and CORS parsing safeguards."""

    def test_parse_bool_handles_standard_truthy_and_falsy_values(self) -> None:
        for raw in ("1", "true", "True", "YES", "on"):
            self.assertTrue(app_settings._parse_bool(raw, default=False))
        for raw in ("0", "false", "False", "NO", "off"):
            self.assertFalse(app_settings._parse_bool(raw, default=True))

        self.assertTrue(app_settings._parse_bool(None, default=True))
        self.assertTrue(app_settings._parse_bool("   ", default=True))
        self.assertFalse(app_settings._parse_bool(None, default=False))

    def test_parse_bool_rejects_unrecognized_values(self) -> None:
        with self.assertRaises(ImproperlyConfigured):
            app_settings._parse_bool("flase", default=True)

    def test_resolve_secret_key_uses_dev_fallback_only_when_debug_true(self) -> None:
        self.assertEqual(
            app_settings._resolve_secret_key(None, debug=True),
            app_settings._DEV_SECRET_KEY,
        )
        self.assertEqual(
            app_settings._resolve_secret_key("   ", debug=True),
            app_settings._DEV_SECRET_KEY,
        )
        self.assertEqual(
            app_settings._resolve_secret_key("custom-local-key", debug=True),
            "custom-local-key",
        )

    def test_resolve_secret_key_rejects_missing_empty_or_insecure_in_production(self) -> None:
        bad_values = (
            None,
            "",
            "   ",
            app_settings._DEV_SECRET_KEY,
            "django-insecure-custom-key",
            "replace-with-a-secure-random-secret-key",
        )
        for bad_value in bad_values:
            with self.subTest(bad_value=bad_value):
                with self.assertRaises(ImproperlyConfigured):
                    app_settings._resolve_secret_key(bad_value, debug=False)

    def test_resolve_allowed_hosts_blocks_wildcard_in_production(self) -> None:
        self.assertEqual(
            app_settings._resolve_allowed_hosts(None, debug=False),
            ["localhost", "127.0.0.1"],
        )
        self.assertNotIn("*", app_settings._resolve_allowed_hosts(None, debug=False))

        with self.assertRaises(ImproperlyConfigured):
            app_settings._resolve_allowed_hosts("*", debug=False)
        with self.assertRaises(ImproperlyConfigured):
            app_settings._resolve_allowed_hosts("api.example.com, *", debug=False)

        self.assertEqual(
            app_settings._resolve_allowed_hosts("api.example.com, dispatch.example.com", debug=False),
            ["api.example.com", "dispatch.example.com"],
        )

    def test_resolve_cors_allowed_origins_preserves_local_default_and_production_csv(self) -> None:
        self.assertEqual(
            app_settings._resolve_cors_allowed_origins(None),
            ["http://localhost:5173", "http://127.0.0.1:5173"],
        )
        self.assertEqual(
            app_settings._resolve_cors_allowed_origins(
                "https://app.example.com, https://admin.example.com"
            ),
            ["https://app.example.com", "https://admin.example.com"],
        )

    def test_isolated_settings_import_raises_when_production_secret_missing(self) -> None:
        with self.assertRaises(ImproperlyConfigured):
            _load_isolated_settings({"DJANGO_DEBUG": "False"})

    def test_isolated_settings_import_rejects_dev_fallback_in_production(self) -> None:
        with self.assertRaises(ImproperlyConfigured):
            _load_isolated_settings(
                {
                    "DJANGO_DEBUG": "false",
                    "DJANGO_SECRET_KEY": app_settings._DEV_SECRET_KEY,
                }
            )

    def test_isolated_settings_import_accepts_valid_production_configuration(self) -> None:
        prod_settings = _load_isolated_settings(
            {
                "DJANGO_DEBUG": "False",
                "DJANGO_SECRET_KEY": "valid-test-production-secret-value-not-insecure",
                "DJANGO_ALLOWED_HOSTS": "routing.example.com,api.example.com",
                "CORS_ALLOWED_ORIGINS": "https://routing.example.com",
            }
        )

        self.assertFalse(prod_settings.DEBUG)
        self.assertEqual(
            prod_settings.SECRET_KEY,
            "valid-test-production-secret-value-not-insecure",
        )
        self.assertEqual(
            prod_settings.ALLOWED_HOSTS,
            ["routing.example.com", "api.example.com"],
        )
        self.assertEqual(
            prod_settings.CORS_ALLOWED_ORIGINS,
            ["https://routing.example.com"],
        )
