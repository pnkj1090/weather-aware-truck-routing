# REST API Documentation

Base URL (local development): `http://localhost:8000`

All endpoints return JSON and never expose backend API keys (`ORS_API_KEY`, `DJANGO_SECRET_KEY`) or stack traces.

---

## 1. Health Check

### `GET /api/health/`

Verifies backend service availability and SQLite database connectivity (`SELECT 1`).

- **Query / Body Parameters:** None.
- **Success Response (`200 OK`):**

```json
{
  "status": "ok",
  "service": "weather-aware-truck-routing-api",
  "version": "0.1.0",
  "database": "connected",
  "timestamp": "2026-12-07T08:22:10.135150+00:00"
}
```

- **Degraded Response (`503 Service Unavailable`):** Returned when the database connection check fails (`"status": "degraded"`, `"database": "unavailable"`).

---

## 2. Location Autocomplete

### `GET /api/locations/autocomplete/`

Queries HeiGIT Pelias Autocomplete (`GET /pelias/v1/autocomplete`) from the backend and returns normalized location suggestions with ready-to-route coordinates.

#### Query Parameters

| Parameter | Type | Required | Constraints | Description |
| :--- | :--- | :--- | :--- | :--- |
| `q` | string | Yes | Trimmed length `2–200`, non-blank | Location search query (e.g., `Chicago`) |
| `limit` | integer | No | `1–5` (default `5`) | Maximum number of suggestions to return |

#### Success Response (`200 OK`)

*(Illustrative values)*

```json
{
  "status": "success",
  "count": 1,
  "suggestions": [
    {
      "location_id": "whosonfirst:locality:85940195",
      "label": "Chicago, IL, USA",
      "latitude": 41.87897,
      "longitude": -87.66063,
      "layer": "locality",
      "address": {
        "name": "Chicago",
        "country": "United States",
        "country_a": "USA",
        "region": "Illinois",
        "region_a": "IL",
        "county": "Cook County",
        "locality": "Chicago"
      }
    }
  ]
}
```

#### Error Responses

| HTTP Status | `error_code` | Cause |
| :--- | :--- | :--- |
| `400` | `validation_error` / `ors_invalid_request` | Missing/short `q` or out-of-range `limit` |
| `429` | `ors_rate_limited` | OpenRouteService/Pelias rate limit or daily quota exceeded |
| `502` | `ors_authentication_failed` / `ors_connection_error` / `ors_bad_response` | Upstream auth failure, connection issue, or malformed/missing coordinates |
| `503` | `ors_not_configured` | `ORS_API_KEY` missing or unconfigured on the backend |
| `504` | `ors_timeout` | Upstream request exceeded `ORS_REQUEST_TIMEOUT_SECONDS` |

---

## 3. Generate & Evaluate Safe Truck Routes

### `POST /api/routes/`

Executes the full routing, checkpoint/ETA, Open-Meteo weather matching, risk classification, route aggregation, and lexicographical recommendation pipeline.

#### Request Body (`application/json`)

| Field | Type | Required | Constraints / Notes |
| :--- | :--- | :--- | :--- |
| `origin` | object | Yes | `{"latitude": float [-90, 90], "longitude": float [-180, 180], "label": string?}` |
| `destination` | object | Yes | Same structure as `origin`; must not match `origin` within `1e-6` degrees |
| `departure_time` | string | Yes | Timezone-aware ISO-8601/RFC3339 timestamp (naive timestamps rejected) |
| `cargo_weight_lb` | number | Yes | Finite, non-boolean, `>= 0` (used only by risk engine; never sent to ORS) |
| `checkpoint_interval_miles` | integer | No | Must be `10`, `25`, or `50` (default `25`, non-boolean) |

#### Example Request Body *(illustrative values)*

```json
{
  "origin": {
    "latitude": 41.8781,
    "longitude": -87.6298,
    "label": "Chicago, IL"
  },
  "destination": {
    "latitude": 41.525,
    "longitude": -88.0817,
    "label": "Joliet, IL"
  },
  "departure_time": "2026-12-10T08:00:00-06:00",
  "checkpoint_interval_miles": 25,
  "cargo_weight_lb": 35000
}
```

#### Success Response (`200 OK`)

*(Illustrative structure matching `RouteGenerationResult`)*

```json
{
  "status": "success",
  "route_count": 3,
  "checkpoint_interval_miles": 25,
  "cargo_weight_lb": 35000.0,
  "warnings": [],
  "recommendation": {
    "recommended_route_id": "hgv-fastest-1",
    "ordered_route_ids": ["hgv-fastest-1", "hgv-fastest-2", "hgv-shortest-1"],
    "ineligible_routes": [],
    "explanation": "Recommended 'Fastest HGV Route' (hgv-fastest-1) over 'Fastest HGV Route (Alternative 1)' (hgv-fastest-2) due to shortest travel duration..."
  },
  "routes": [
    {
      "route_id": "hgv-fastest-1",
      "route_name": "Fastest HGV Route",
      "routing_preference": "fastest",
      "total_distance_meters": 73559.2,
      "total_distance_miles": 45.7076,
      "total_duration_seconds": 3496.0,
      "total_duration_minutes": 58.2667,
      "geometry": {
        "type": "LineString",
        "coordinates": [[-87.6298, 41.8781], [-88.0817, 41.525]]
      },
      "coordinates": [[-87.6298, 41.8781], [-88.0817, 41.525]],
      "segments": [],
      "instructions": [],
      "departure_time": "2026-12-10T08:00:00-06:00",
      "is_traffic_aware": false,
      "recommendation_status": "recommended",
      "recommendation_rank": 1,
      "risk_summary": {
        "total_distance_miles": 45.7076,
        "low_risk_miles": 45.7076,
        "moderate_risk_miles": 0.0,
        "high_risk_miles": 0.0,
        "severe_risk_miles": 0.0,
        "no_travel_miles": 0.0,
        "data_unavailable_miles": 0.0,
        "incomplete_weather_miles": 0.0,
        "average_risk_score": 0.0,
        "total_duration_minutes": 58.2667,
        "has_incomplete_weather": false,
        "is_eligible": true,
        "ineligibility_reasons": []
      },
      "checkpoints": [
        {
          "checkpoint_id": "hgv-fastest-1_cp_1",
          "sequence_number": 1,
          "latitude": 41.701,
          "longitude": -87.855,
          "distance_from_origin_miles": 25.0,
          "segment_distance_miles": 25.0,
          "cumulative_duration_seconds": 1910.0,
          "estimated_arrival_time": "2026-12-10T14:31:50Z",
          "eta_method": "step_interpolated",
          "weather_at_eta": {
            "forecast_timestamp_utc": "2026-12-10T14:31:50Z",
            "wind_speed_mph": 12.4,
            "rain_in_hr": 0.0,
            "snowfall_in_hr": 0.0,
            "missing_fields": [],
            "is_complete": true
          },
          "risk_assessment": {
            "risk_level": "Low",
            "risk_score": 0,
            "wind_classification": "Low",
            "rain_classification": "Low",
            "snow_classification": "Low",
            "base_wind_classification": "Low",
            "applied_overrides": [],
            "explanations": [
              "Wind 12.4 mph classified as Low.",
              "Rain 0.0 in/hr classified as Low.",
              "Snow 0.0 in/hr classified as Low."
            ],
            "missing_fields": [],
            "is_weather_complete": true,
            "is_eligible": true
          }
        }
      ]
    }
  ],
  "forecast_slider": {
    "departure_time": "2026-12-10T08:00:00-06:00",
    "start_offset_hours": 0,
    "end_offset_hours": 48,
    "step_hours": 1,
    "frames": [
      {
        "offset_hours": 0,
        "timestamp_utc": "2026-12-10T14:00:00Z",
        "observations": [
          {
            "route_id": "hgv-fastest-1",
            "checkpoint_id": "hgv-fastest-1_cp_1",
            "latitude": 41.701,
            "longitude": -87.855,
            "wind_speed_mph": 11.8,
            "rain_in_hr": 0.0,
            "snowfall_in_hr": 0.0,
            "missing_fields": []
          }
        ]
      }
    ]
  },
  "weather_attribution": {
    "provider": "Open-Meteo",
    "attribution": "Weather data by Open-Meteo.com",
    "attribution_url": "https://open-meteo.com/"
  }
}
```

*(Note: When Open-Meteo is unavailable, `POST /api/routes/` still returns `200 OK` with routes and checkpoints intact, `DATA_UNAVAILABLE` checkpoint risk assessments, `"recommended_route_id": null`, and an explanatory warning in `warnings`.)*

#### Error Response Structure

```json
{
  "status": "error",
  "error_code": "validation_error",
  "detail": {
    "cargo_weight_lb": ["This field is required."]
  },
  "request_id": "a1b2c3d4e5f6"
}
```

| HTTP Status | `error_code` | Cause |
| :--- | :--- | :--- |
| `400` | `validation_error` / `ors_invalid_request` | Missing/invalid coordinates, identical origin & destination, naive timestamp, invalid interval, or missing/invalid `cargo_weight_lb` |
| `404` | `no_routes_found` | OpenRouteService found zero drivable HGV truck routes |
| `429` | `ors_rate_limited` | OpenRouteService rate limit or daily quota exceeded |
| `502` | `ors_authentication_failed` / `ors_connection_error` / `ors_bad_response` | Upstream ORS failure or invalid GeoJSON payload |
| `503` | `ors_not_configured` | `ORS_API_KEY` missing or unconfigured on the backend |
| `504` | `ors_timeout` | Upstream ORS request timed out |
| `500` | `route_analysis_failed` / `internal_server_error` | Unexpected internal failure during route analysis |
