# Technical Decisions & Trade-Offs

This document records the key architectural and engineering decisions implemented in **Weather-Aware Truck Routing** and their trade-offs.

---

## 1. Why Django REST Framework Was Selected

- **Decision:** Use Python + Django + Django REST Framework (`backend/`) for API routing, input validation, caching, and orchestration.
- **Rationale:** Python cleanly hosts both numerical domain logic (Haversine/SLERP geometry, threshold engines, lexicographical sorting) and HTTP service integration. DRF serializers provide declarative request validation (`RouteRequestSerializer`, `LocationAutocompleteQuerySerializer`) and consistent JSON error structures, while Django's built-in `LocMemCache` and `APITestCase`/`SimpleTestCase` eliminate external test or cache dependencies.
- **Trade-off:** Synchronous WSGI views handle concurrent requests sequentially per worker; acceptable for an interview/prototype scope and easily upgradable to async/Gunicorn workers if needed.

---

## 2. Why React and TypeScript Were Selected

- **Decision:** Build the frontend with React 19, TypeScript (`strict: true`), Vite, and Tailwind CSS (`frontend/`).
- **Rationale:** Strict TypeScript interfaces (`frontend/src/types/api.ts`) catch payload and nullable-weather mismatches at compile time, while React's hook architecture (`useRoutePlanning.ts`) cleanly synchronizes route selection, checkpoint inspection, and the 49-hour forecast slider across cards, tables, and the MapLibre canvas.
- **Trade-off:** Requires a build/typecheck step (`tsc -b && vite build`), which is fast (~6s) and ensures type safety across the UI.

---

## 3. Why OpenRouteService (HeiGIT) Was Selected

- **Decision:** Use OpenRouteService (`https://api.heigit.org`) `driving-hgv` routing and Pelias autocomplete instead of paid commercial APIs (e.g., HERE or Google Maps).
- **Rationale:** Provides free-tier access, explicit HGV truck routing (`vehicle_type: "hgv"`), native GeoJSON `LineString` responses (eliminating polyline decoding libraries), and segment/step distance-duration metadata, while Pelias autocomplete returns ready-to-route coordinates directly.
- **Trade-off:** Free-tier daily quotas, a `100 km` restriction on `alternative_routes` (mitigated by querying `fastest`, `shortest`, and `recommended` preferences separately on long trips), and baseline non-traffic-aware durations.

---

## 4. Why Open-Meteo Was Selected

- **Decision:** Use the free non-commercial Open-Meteo Forecast API (`https://api.open-meteo.com/v1/forecast`).
- **Rationale:** Requires no API key, supports batched multi-location requests via comma-separated coordinates, provides explicit hourly `wind_speed_10m`, `rain`, `showers`, and `snowfall` variables with `hourly_units` metadata, and covers the 0–48-hour forecast window.
- **Trade-off:** Free non-commercial use requires visible attribution (`Weather data by Open-Meteo.com`) and is subject to provider rate limits and a ~16-day forecast horizon.

---

## 5. Why MapLibre GL JS and OpenFreeMap Were Selected

- **Decision:** Use `maplibre-gl` with OpenFreeMap (`https://tiles.openfreemap.org/styles/liberty`) instead of Mapbox GL JS, Google Maps, or raw OSM PNG tiles.
- **Rationale:** Open-source WebGL rendering with native `heatmap`, `line`, `circle`, and `symbol` layers; zero API keys or billing required; and crisp vector map tiles with built-in attribution.
- **Trade-off:** Depends on public OpenFreeMap tile/style availability and increases the map chunk size (`~1.11 MB` JS), which we mitigated via `React.lazy()`.

---

## 6. Why Checkpoint-Based Weather Sampling Was Used

- **Decision:** Sample routes at `10`, `25`, or `50`-mile intervals (`checkpoint_service.py`) rather than querying gridded weather polygons along every raw polyline vertex.
- **Rationale:** Real ORS routes contain hundreds to thousands of vertices (e.g., `521–1,150` points on a 45-mile Chicago–Joliet trip). Sampling at configurable mile intervals keeps Open-Meteo coordinate batches small (`<= 20` per request), avoids hitting rate limits, and ties each checkpoint cleanly to a `segment_distance_miles` value for route mileage aggregation.
- **Trade-off:** Localized micro-weather phenomena strictly between two checkpoints are not sampled; users can select the `10 mi` interval for higher resolution.

---

## 7. Why Weather at ETA Is Used for Risk Evaluation

- **Decision:** Match weather forecasts to each checkpoint's `estimated_arrival_time` (plus linear wind interpolation and preceding-hour precipitation selection) rather than using the trip departure time for the whole route.
- **Rationale:** On multi-hour truck trips, weather conditions change significantly between departure and arrival at downstream checkpoints. Evaluating conditions at the truck's arrival window reflects actual exposure along the corridor.
- **Trade-off:** Because ORS durations are baseline (non-traffic-aware), significant unmodeled traffic delays could shift actual arrival times relative to the forecast window.

---

## 8. Why Missing Weather Is Not Treated as Zero

- **Decision:** Represent missing or `null` weather variables explicitly as `None` / `DATA_UNAVAILABLE`, and disqualify routes with incomplete weather from recommendation (`risk_engine.py`, `route_scoring.py`).
- **Rationale:** Coercing missing wind, rain, or snow to `0` would silently classify an unverified storm corridor as `Low` risk, creating a dangerous safety false negative for a truck driver. Retaining `No Travel` when a known variable independently exceeds threshold still surfaces critical hazards while keeping the route ineligible.
- **Trade-off:** Temporary Open-Meteo outages or forecast horizon limits (`> 16` days) prevent recommending a route (`recommended_route_id: null`) rather than guessing.

---

## 9. Why Route Recommendations Use Lexicographical Ranking

- **Decision:** Rank eligible routes lexicographically in strict priority order: `(1) Fewest Severe miles -> (2) Fewest High miles -> (3) Lowest distance-weighted average risk score -> (4) Shortest travel duration`.
- **Rationale:** A single combined weighted score could let a fast route with dangerous `Severe` exposure outrank a slightly longer route with zero `Severe` miles. Lexicographical sorting enforces safety hierarchy deterministically and produces transparent explanations (`route_scoring.py`).
- **Trade-off:** Two routes differing by a tiny fraction of a Severe mile prioritize that difference over larger travel-time savings, which directly reflects safety-first dispatch policy.

---

## 10. Why Forecast Slider Data Is Isolated From the Recommendation

- **Decision:** Keep the 49-frame `forecast_slider` strictly for interactive exploration (`ForecastSlider.tsx` and the map `heatmap` layer) and compute `risk_assessment`, `risk_summary`, and `recommendation` exclusively from `weather_at_eta`.
- **Rationale:** Moving a time slider to preview tomorrow's weather across the map must not invalidate or silently alter the safety assessment computed for the driver's planned departure and checkpoint ETAs.
- **Trade-off:** To evaluate safety for a different departure time, the driver updates the departure input and re-submits the trip.

---

## 11. Why MapLibre Is Lazy-Loaded

- **Decision:** Load `RouteMap.tsx` via `React.lazy()` and `Suspense` only after route results exist (`App.tsx`).
- **Rationale:** `maplibre-gl` adds `1,111.00 kB` (`308.66 kB` gzip) of JS and `71.53 kB` of CSS plus a `523.96 kB` Web Worker. Deferring it reduced the initial JS bundle from `1,385.90 kB` (`392.08 kB` gzip) to `275.92 kB` (`83.08 kB` gzip), speeding up initial dashboard load while keeping the map chunk cached once loaded.
- **Trade-off:** Total combined bytes downloaded across all chunks remain the same once a user submits a trip, and a brief loading placeholder appears the first time `RouteMap` mounts.

---

## 12. Why API Caching Is Used

- **Decision:** Cache normalized Open-Meteo coordinate forecasts for 10 minutes (`WEATHER_CACHE_TTL_SECONDS=600`) in Django's `LocMemCache` keyed by normalized coordinate, UTC window, and units (`weather_service.py`).
- **Rationale:** Repeated trip submissions, overlapping route segments, or cargo-weight/interval sensitivity checks re-use cached weather forecasts without burning Open-Meteo's free rate limit.
- **Trade-off:** `LocMemCache` is per-process and resets on server restart; multi-worker production deployments would need a shared cache backend (e.g., Redis/Memcached).
