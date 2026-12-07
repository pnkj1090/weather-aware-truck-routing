"""Tests for GeoJSON geometry validation, coordinate ordering, and signatures."""

from __future__ import annotations

import math

from django.test import SimpleTestCase

from services.route_geometry import (
    RouteGeometryError,
    compute_geometry_signature,
    haversine_distance_km,
    validate_coordinate,
    validate_geojson_linestring,
    validate_geojson_point_coordinates,
)


class RouteGeometryTests(SimpleTestCase):
    """Verify GeoJSON LineString/Point validation and coordinate ordering."""

    def test_valid_geojson_linestring_preserves_lon_lat_ordering(self) -> None:
        raw_geom = {
            "type": "LineString",
            "coordinates": [[-87.6298, 41.8781], [-87.5000, 41.7000], [-87.3000, 41.5000]],
        }
        geometry, coords = validate_geojson_linestring(raw_geom)

        self.assertEqual(geometry["type"], "LineString")
        self.assertEqual(len(coords), 3)
        self.assertEqual(coords[0], [-87.6298, 41.8781])
        self.assertEqual(coords[2], [-87.3000, 41.5000])

    def test_valid_geojson_point_returns_lat_lon_tuple(self) -> None:
        lat, lon = validate_geojson_point_coordinates([-87.6298, 41.8781])
        self.assertAlmostEqual(lat, 41.8781)
        self.assertAlmostEqual(lon, -87.6298)

    def test_invalid_coordinates_and_missing_geometry_raise_error(self) -> None:
        for bad_geom in (
            None,
            {},
            {"type": "Polygon", "coordinates": []},
            {"type": "LineString", "coordinates": [[-87.6298, 41.8781]]},
            {"type": "LineString", "coordinates": [[-181.0, 41.8781], [-87.0, 41.0]]},
            {"type": "LineString", "coordinates": [[-87.0, 91.0], [-87.0, 41.0]]},
            {"type": "LineString", "coordinates": [[math.nan, 41.0], [-87.0, 41.0]]},
        ):
            with self.subTest(bad_geom=bad_geom):
                with self.assertRaises(RouteGeometryError):
                    validate_geojson_linestring(bad_geom)

        for lat, lon in (
            (90.1, 0.0),
            (-90.1, 0.0),
            (0.0, 180.1),
            (0.0, -180.1),
            (math.inf, 0.0),
            (True, 0.0),
        ):
            with self.subTest(lat=lat, lon=lon):
                with self.assertRaises(RouteGeometryError):
                    validate_coordinate(lat, lon)  # type: ignore[arg-type]

    def test_geometry_signature_and_haversine_distance(self) -> None:
        sig_a = compute_geometry_signature([[-87.6298, 41.8781], [-86.1581, 39.7684]])
        sig_a_dup = compute_geometry_signature([[-87.629801, 41.878101], [-86.158101, 39.768401]])
        sig_b = compute_geometry_signature([[-87.6298, 41.8781], [-85.0, 40.5], [-86.1581, 39.7684]])

        self.assertEqual(sig_a, sig_a_dup)
        self.assertNotEqual(sig_a, sig_b)

        # Chicago to New York is well over 100 km (~1145 km)
        dist_km = haversine_distance_km(41.8781, -87.6298, 40.7128, -74.0060)
        self.assertGreater(dist_km, 1000.0)
