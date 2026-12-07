# System Architecture

This document describes the implemented architecture of **Weather-Aware Truck Routing**, a full-stack decision-support application built with **React + TypeScript + Vite + MapLibre GL JS** on the frontend and **Python + Django + Django REST Framework** on the backend.

---

## 1. High-Level Architecture

The system follows a clean layered architecture where all external API calls, credential handling, route checkpoint generation, meteorological matching, risk classification, and route ranking live exclusively on the Django backend. The React frontend is a thin, strictly typed presentation and visualization client communicating only with Django REST endpoints.

```mermaid
flowchart TB
    User["Truck Driver / Dispatcher Browser"]

    subgraph Frontend["Frontend (React 19 + TypeScript + Vite + Tailwind CSS)"]
        UI["TripPlanner, RouteResults, CheckpointTable, ForecastSlider"]
        Map["LazyRouteMap (MapLibre GL JS + WebGL Heatmap)"]
        ApiClient["Typed API Client (services/api.ts, routeApi.ts)"]
    end

    subgraph Backend["Backend (Django + Django REST Framework)"]
        Views["API Views (api/views.py, serializers.py)"]
        Orch["Orchestration (route_analysis_service.py)"]
        Routing["Routing & Geometry (routing_service.py, route_geometry.py)"]
        Geo["Geocoding (geocoding_service.py)"]
        Checkpoints["Checkpoints & ETA (checkpoint_service.py)"]
        Weather["Weather Matching & Slider (weather_service.py)"]
        Risk["Pure Domain Engines (risk_engine.py, route_scoring.py)"]
        Clients["HTTP Clients (ors_client.py, open_meteo_client.py)"]
        Cache["Django LocMemCache (10-min TTL)"]
        DB["SQLite (db.sqlite3)"]
    end

    subgraph External["External Free Services"]
        ORS["OpenRouteService / HeiGIT (api.heigit.org)"]
        Pelias["HeiGIT Pelias Autocomplete"]
        OpenMeteo["Open-Meteo Forecast API (api.open-meteo.com)"]
        OpenFreeMap["OpenFreeMap Vector Tiles (tiles.openfreemap.org)"]
    end

    User --> UI
    User --> Map
    UI --> ApiClient
    Map -->|Vector tiles & style| OpenFreeMap
    ApiClient -->|REST JSON over HTTP| Views
    Views --> Geo
    Views --> Routing
    Views --> Weather
    Views --> Orch
    Views --> DB
    Geo --> Clients
    Routing --> Clients
    Routing --> Checkpoints
    Weather --> Clients
    Weather --> Cache
    Orch --> Risk
    Clients -->|Authorization header| ORS
    Clients -->|Authorization header| Pelias
    Clients -->|No API key| OpenMeteo
```

---

## 2. Frontend Architecture

- **State management (`frontend/src/hooks/useRoutePlanning.ts`):** Centralizes trip submission, `AbortController` request cancellation, duplicate-submission prevention, route display sorting (`recommended` -> `alternative` -> `ineligible`), selected route ID, selected checkpoint ID, and forecast slider offset (`0–48` hours).
- **API communication (`frontend/src/services/api.ts`, `routeApi.ts`, `healthService.ts`):** Typed HTTP wrappers enforcing `strict` TypeScript contracts (`frontend/src/types/api.ts`) and normalizing DRF `400`/`429`/`5xx` and network errors into `ApiClientError`.
- **Dashboard modules:**
  - `components/layout/`: `AppShell.tsx`, `Header.tsx`, `StatusBadge.tsx`.
  - `components/trip/`: `TripPlanner.tsx` and ARIA combobox `LocationAutocomplete.tsx` (300 ms debounce, sequence-number race protection).
  - `components/routes/`: `RecommendationBanner.tsx`, `RouteResults.tsx`, `RouteCard.tsx`, `RiskSummary.tsx`.
  - `components/checkpoints/`: `CheckpointTable.tsx` and `CheckpointDetails.tsx`.
  - `components/weather/`: `ForecastSlider.tsx` (49-frame explorer decoupled from route recommendations).
  - `components/map/`: Lazy-loaded `RouteMap.tsx`, `MapControls.tsx`, `MapLegend.tsx`, `MapCheckpointDetails.tsx`, `mapData.ts`, and `mapStyles.ts`.

---

## 3. Backend Architecture

The backend (`backend/`) separates HTTP serialization/routing (`api/`) from domain and provider services (`services/`):

- **`config/settings.py`:** Parses environment configuration (`DJANGO_DEBUG`, `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS`, `DATABASE_NAME`, `ORS_*`, `OPEN_METEO_*`, `WEATHER_CACHE_TTL_SECONDS`) via `python-dotenv`, allowing a local dev secret only when `DJANGO_DEBUG=True` and raising `ImproperlyConfigured` when `DJANGO_DEBUG=False` with a missing/insecure secret or wildcard `*` host.
- **`api/`:** DRF `APIView` endpoints (`HealthCheckView`, `LocationAutocompleteView`, `TruckRouteListView`) and input serializers (`LocationAutocompleteQuerySerializer`, `RouteRequestSerializer`, `WaypointSerializer`).
- **Pure domain layer (no Django view/model/API dependencies):**
  - `services/risk_engine.py`: Weather threshold classification, load-specific wind rules, missing-data semantics, and checkpoint risk scoring.
  - `services/route_scoring.py`: Segment-weighted route risk aggregation (`summarize_route_risk`) and lexicographical ranking (`recommend_route`).
- **Route & checkpoint layer:**
  - `services/route_geometry.py`: GeoJSON `Point`/`LineString` coordinate validation, geometry fingerprinting (`compute_geometry_signature`), and Haversine great-circle calculations.
  - `services/checkpoint_service.py`: Spherical linear interpolation (SLERP) along LineString geometries, authoritative distance reconciliation, and step-interpolated / proportional ETA calculation.
- **Provider & orchestration layer:**
  - `services/ors_client.py` & `services/open_meteo_client.py`: Isolated HTTP clients with timeouts, error translation, and secret-safe logging.
  - `services/geocoding_service.py`, `services/routing_service.py`, `services/weather_service.py`, `services/route_analysis_service.py`.

---

## 4. External Service Integrations

1. **HeiGIT Pelias Autocomplete (`GET https://api.heigit.org/pelias/v1/autocomplete`):** Resolves partial location text into up to 5 normalized suggestions with GeoJSON coordinates (`latitude`, `longitude`) so selected suggestions route directly without an extra geocoding call.
2. **OpenRouteService HGV Directions (`POST https://api.heigit.org/openrouteservice/v2/directions/driving-hgv/geojson`):** Generates heavy goods vehicle (`vehicle_type: "hgv"`) GeoJSON `LineString` routes, segment metrics, and turn-by-turn steps.
   - For trips `<= 100 km` straight-line distance: queries `preference="fastest"` with `alternative_routes` (`target_count=2`, `share_factor=0.6`, `weight_factor=1.4`), falling back to `"shortest"` and `"recommended"` if fewer than 3 distinct routes are returned or if road distance exceeds ORS's 100 km restriction (`code=2004`).
   - For trips `> 100 km`: queries `"fastest"`, `"shortest"`, and `"recommended"` preferences separately and deduplicates geometries.
3. **Open-Meteo Forecast API (`GET https://api.open-meteo.com/v1/forecast`):** Free non-commercial forecast service (no API key) returning hourly `wind_speed_10m`, `rain`, `showers`, and `snowfall` in UTC Unix time.
4. **OpenFreeMap (`https://tiles.openfreemap.org/styles/liberty`):** Free vector map style and tiles consumed client-side by MapLibre GL JS with Vite worker bundling.

---

## 5. End-to-End Data Flow

```mermaid
flowchart LR
    Input["Trip Input (Origin, Dest, Cargo lb, Interval, Departure)"]
    Auto["GET /api/locations/autocomplete/ (Pelias)"]
    ORS["POST driving-hgv/geojson (Up to 3 Distinct Routes)"]
    CP["Checkpoint Generation (10/25/50 mi SLERP + Reconciled Chainage)"]
    ETA["ETA Calculation (Step-Interpolated or Proportional Fallback)"]
    OM["Batched Open-Meteo Fetch (Deduplicated Coords + 10m Cache)"]
    Match["ETA Weather Matching (Linear Wind + Preceding-Hour Precip)"]
    Risk["Checkpoint Risk Evaluation (Thresholds + Load Overrides)"]
    Agg["Route Risk Aggregation (Mileage Buckets + Weighted Score)"]
    Rec["Lexicographical Route Recommendation"]
    Dash["React Dashboard (Banner, Cards, Table, Lazy MapLibre)"]

    Input --> Auto --> ORS --> CP --> ETA --> OM --> Match --> Risk --> Agg --> Rec --> Dash
```

---

## 6. Weather Normalization

Implemented in `backend/services/weather_service.py`:
- Validates `hourly_units` for every returned variable and applies explicit unit conversions if Open-Meteo returns metric units (`km/h`, `m/s`, `kn` -> `mph`; `mm`, `cm`, `m` -> `inch`).
- Computes liquid rainfall strictly as `rain_in_hr = rain + showers`, intentionally excluding Open-Meteo's total `precipitation` variable (which mixes snow).
- Preserves `None` whenever any variable or array element is `null` or missing; if either `rain` or `showers` is `None`, `rain_in_hr` remains `None`.
- Rejects negative, boolean, `NaN`, or `Inf` measurements via `WeatherNormalizationError`.

---

## 7. Checkpoint Generation

Implemented in `backend/services/checkpoint_service.py`:
- Supports intervals of `10`, `25` (default), or `50` miles.
- Validates `[longitude, latitude]` coordinates, removes duplicate consecutive vertices, and builds cumulative Haversine distances (`_EARTH_RADIUS_METERS = 6,371,008.8`).
- Maps each target checkpoint distance proportionally (`distance / total_distance_miles`) onto the LineString geometry and locates coordinates via **spherical linear interpolation (SLERP)**.
- Uses the ORS summary distance as authoritative so `segment_distance_miles` values sum to `total_distance_miles`, and always includes the destination as the final checkpoint without duplicating it when route length is an exact multiple of the interval.

---

## 8. ETA Calculation

- **Timezone handling:** Rejects naive departure timestamps, converts the timezone-aware departure timestamp to UTC, adds elapsed seconds, and returns ISO-8601 UTC arrival timestamps (`...Z`) while retaining the original offset on `route.departure_time`.
- **Preferred (`step_interpolated`):** Flattens ORS `instructions` (`steps`), verifies step distance and duration sums are within `[0.85, 1.15]` of ORS route totals, interpolates elapsed seconds within the matching step, and scales to `total_duration_seconds`.
- **Fallback (`proportional_distance_fallback`):** Applied uniformly across the route when steps are missing or inconsistent (`total_duration_seconds * (distance / total_distance)`).
- **ETA Weather Matching (`match_weather_at_timestamp`):**
  - `wind_speed_10m` (instantaneous hourly value): exact value on exact hours; linear interpolation between bounding hours (`h0`, `h0 + 1h`) when ETA is between hours.
  - `rain_in_hr` & `snowfall_in_hr` (preceding-hour accumulation): selects the observation ending at `h1` (`h0` on exact hours, `h0 + 1h` between hours).
  - ETAs outside the returned forecast horizon resolve to `None` with `is_complete=False`.

---

## 9. Risk Classification

Implemented in `backend/services/risk_engine.py`:
- **Base thresholds (unrounded):**
  - Wind (mph): Low `< 25`, Moderate `25–34.99`, High `35–44.99`, Severe `45–54.99`, No Travel `>= 55`.
  - Rain (in/hr): Low `< 0.10`, Moderate `0.10–0.249`, High `0.25–0.499`, Severe `0.50–1.00`, No Travel `> 1.00`.
  - Snow (in/hr): Low `< 0.5`, Moderate `0.5–0.999`, High `1.0–1.999`, Severe `2.0–3.0`, No Travel `> 3.0`.
- **Load-specific wind overrides (applied before overall checkpoint scoring):**
  - `wind >= 55` -> `No Travel` for all loads.
  - `45 <= wind < 55` and `cargo_weight_lb > 30,000` -> escalates `Severe` to `No Travel`.
  - `35 <= wind < 45` and `cargo_weight_lb > 40,000` -> escalates `High` to `Severe`.
- **Missing data rules:** Missing weather yields `DATA_UNAVAILABLE` (`risk_score=None`, `is_weather_complete=False`, `is_eligible=False`) unless a known condition independently triggers `No Travel` (in which case `No Travel` is retained with `is_weather_complete=False`).

---

## 10. Route Scoring and Recommendation

Implemented in `backend/services/route_scoring.py` and orchestrated in `route_analysis_service.py`:
- Each checkpoint's `segment_distance_miles` is paired with its `CheckpointRiskResult` inside `RouteSegment`.
- `summarize_route_risk` computes per-level mileage, `total_duration_minutes`, and `average_risk_score = Sum(distance * score) / total_distance` (`None` if any segment has `DATA_UNAVAILABLE`).
- `recommend_route` excludes routes with `no_travel_miles > 0` or `has_incomplete_weather=True`, keeps routes with `Severe` miles eligible, and sorts eligible routes lexicographically:
  1. Fewest Severe miles
  2. Fewest High miles
  3. Lowest distance-weighted average risk score
  4. Shortest travel duration

---

## 11. Map Visualization

Implemented in `frontend/src/components/map/`:
- `RouteMap.tsx` is lazy-loaded via `React.lazy()` + `Suspense` only after route results exist.
- Renders OpenFreeMap `liberty` vector tiles, `NavigationControl`, `ScaleControl`, and `AttributionControl`.
- Displays distinct GeoJSON `LineString` layers for Recommended (thick emerald), Eligible Alternatives (blue), and Ineligible (dashed muted red) routes, Origin (`O`) / Destination (`D`) markers, numbered risk-colored checkpoint circles, and a native MapLibre `heatmap` layer below routes and markers.
- Synchronizes route and checkpoint selection bidirectionally with `useRoutePlanning` and updates sources via `GeoJSONSource.setData()` without recreating the map instance.

---

## 12. Forecast Slider

```mermaid
flowchart LR
    API["POST /api/routes/ Response"]
    ETA["weather_at_eta & risk_assessment (Immutable)"]
    SliderData["forecast_slider (49 Frames: +0h to +48h)"]
    SliderUI["ForecastSliderPanel (<input type='range'> 0..48)"]
    Table["Slider Frame Observation Table"]
    Heatmap["MapLibre weather-heatmap-source.setData()"]

    API --> ETA
    API --> SliderData
    SliderData --> SliderUI
    SliderUI -->|offsetHours state change only| Table
    SliderUI -->|Wind / Rain / Snow normalized 0..1| Heatmap
```

Moving the slider updates only the displayed frame timestamp, `ForecastSliderPanel` table, and `weather-heatmap-source` on the map. It triggers zero network requests and never modifies `estimated_arrival_time`, `weather_at_eta`, `risk_assessment`, or `recommendation`.

---

## 13. Caching

- Django uses `LocMemCache` (`WEATHER_CACHE_TTL_SECONDS=600`, i.e., 10 minutes) in `backend/config/settings.py`.
- `weather_service.py` deduplicates checkpoint coordinates to 4 decimal places and caches normalized hourly forecasts per `(lat, lon, start_hour, end_hour, mph, inch)`. Only uncached coordinates are batched (`OPEN_METEO_BATCH_SIZE=20`) to Open-Meteo.

---

## 14. Error Handling

- **Upstream provider errors (`ors_client.py`, `open_meteo_client.py`):** Maps `401/403`, `429`, `400/404`, `5xx`, timeouts, connection errors, and malformed JSON into typed service errors with per-request `request_id` logging and zero credential/stack-trace leakage.
- **Graceful weather degradation:** If Open-Meteo fails or times out, routes and checkpoints are still returned with `DATA_UNAVAILABLE` risk status, `recommended_route_id: null`, and clear warnings.
- **Map resilience:** Map initialization or style/tile errors display a scoped alert inside `RouteMap` while keeping `RouteResults`, `CheckpointTable`, and `ForecastSliderPanel` fully functional.
