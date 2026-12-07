# Weather-Aware Truck Routing

A full-stack route safety and weather-risk decision-support dashboard for heavy goods vehicles (HGVs). It generates up to three distinct truck routes between an origin and destination, slices each route into configurable mileage checkpoints with estimated arrival times (ETAs), evaluates arrival-time wind, rain, and snowfall forecasts with cargo-weight overrides, recommends the safest eligible corridor, and visualizes routes and 48-hour weather heatmaps on an interactive MapLibre map.

---

## 1. Overview

Commercial trucking corridors face dynamic weather hazards—crosswinds, heavy rainfall, and snowfall—whose severity depends on **when** a truck arrives at each segment and **how heavy** its cargo is. **Weather-Aware Truck Routing** combines HGV-specific routing, checkpoint ETA interpolation, time-matched meteorological forecasts, deterministic safety scoring, and interactive geospatial visualization in a clean React + Django REST application built exclusively on free APIs and open map tiles.

---

## 2. Problem Statement

Standard turn-by-turn navigation optimizes for travel time or distance without accounting for weather conditions at arrival along the route or vehicle-specific wind risk thresholds (such as high-profile trucks carrying >30,000 lb or >40,000 lb loads). Dispatchers and drivers need an intuitive tool that compares alternative truck routes side by side, flags hazardous segments (`High`, `Severe`, `No Travel`) or missing weather telemetry, and enforces safety-first route selection.

---

## 3. Key Features

- **Location Autocomplete:** Backend-proxied HeiGIT Pelias autocomplete (`GET /api/locations/autocomplete/`) returning up to 5 suggestions with ready-to-route coordinates.
- **Multi-Route HGV Generation:** Up to 3 deduplicated `driving-hgv` GeoJSON routes via OpenRouteService (`fastest`, `shortest`, `recommended`, plus `alternative_routes` for shorter trips).
- **Configurable Checkpoints & ETAs:** Spherical linear interpolation (SLERP) along route geometry at `10`, `25`, or `50`-mile intervals, with step-interpolated ETAs (and proportional distance fallback).
- **ETA-Matched Weather Forecasts:** Batched Open-Meteo hourly `wind_speed_10m`, `rain`, `showers`, and `snowfall` cached for 10 minutes (`WEATHER_CACHE_TTL_SECONDS=600`), using linear wind interpolation and preceding-hour precipitation matching.
- **Cargo-Aware Risk Engine & Lexicographical Recommendation:** Evaluates every checkpoint (`Low`, `Moderate`, `High`, `Severe`, `No Travel`, `DATA_UNAVAILABLE`) with cargo-weight overrides (`> 30,000 lb` and `> 40,000 lb`) and ranks eligible routes strictly by fewest Severe miles, fewest High miles, lowest weighted average score, and shortest duration.
- **Interactive Map & Forecast Explorer:** Lazy-loaded MapLibre GL JS (`OpenFreeMap` liberty vector style) rendering route layers, `O`/`D` markers, numbered risk-colored checkpoint markers, and a client-side `0–48` hour Wind/Rain/Snow heatmap slider that triggers zero API requests.

---

## 4. Tech Stack

- **Frontend:** React 19, TypeScript (`strict: true`), Vite 6, Tailwind CSS 4, MapLibre GL JS, Vitest
- **Backend:** Python 3.14, Django, Django REST Framework, `django-cors-headers`, `python-dotenv`, `requests`, SQLite (`db.sqlite3`), Django `LocMemCache`
- **External Free Services:** OpenRouteService / HeiGIT (`driving-hgv` & Pelias), Open-Meteo Forecast API, OpenFreeMap vector tiles

---

## 5. Architecture Overview

The backend (`backend/`) cleanly separates HTTP views (`api/`), provider HTTP clients (`ors_client.py`, `open_meteo_client.py`), geometry/checkpoint services (`route_geometry.py`, `checkpoint_service.py`), meteorological matching (`weather_service.py`), and pure domain engines (`risk_engine.py`, `route_scoring.py`). The React frontend (`frontend/src/`) handles input validation, state synchronization (`useRoutePlanning.ts`), tabular comparisons, and WebGL map rendering (`RouteMap.tsx`) without ever receiving backend API keys.

Detailed documentation:
- [System Architecture & Mermaid Diagrams](docs/architecture.md)
- [Technical Decisions & Trade-Offs](docs/technical-decisions.md)
- [REST API Reference](docs/api.md)

---

## 6. Application Workflow

1. **Trip Input:** User selects origin and destination via autocomplete, enters cargo weight (`lb`), selects a checkpoint interval (`10`, `25`, or `50` miles), and chooses a departure timestamp (`TripPlanner.tsx`).
2. **Truck Routing:** Django validates input (`RouteRequestSerializer`) and fetches up to 3 deduplicated HGV routes from OpenRouteService (`routing_service.py`).
3. **Checkpoint & ETA Generation:** `checkpoint_service.py` reconciles cumulative Haversine distances against ORS totals, interpolates `10`/`25`/`50`-mile checkpoints using SLERP, and computes arrival timestamps (`estimated_arrival_time`).
4. **Weather Fetching & Matching:** `weather_service.py` deduplicates coordinates, checks `LocMemCache`, batches uncached coordinates (`OPEN_METEO_BATCH_SIZE=20`) to Open-Meteo, normalizes units, builds `weather_at_eta`, and builds 49 hourly `forecast_slider` frames (`+0h` to `+48h`).
5. **Risk Scoring & Recommendation:** `risk_engine.py` classifies each checkpoint (including cargo wind overrides and missing-data rules), `route_scoring.py` aggregates mileage buckets and ranks eligible routes, and `route_analysis_service.py` attaches `recommendation_status` and explanations.
6. **Interactive Visualization:** React displays the recommendation banner, comparison cards, checkpoint breakdown, lazy-loaded MapLibre map, and client-side `+0h` to `+48h` forecast heatmap slider.

---

## 7. External Services

| Service | Purpose | Endpoint / Style URL | API Key Required |
| :--- | :--- | :--- | :--- |
| **OpenRouteService (HeiGIT)** | HGV truck routing & Pelias autocomplete | `https://api.heigit.org` | Yes (`ORS_API_KEY`, free tier, backend-only) |
| **Open-Meteo** | Hourly wind, rain, showers, and snowfall forecasts | `https://api.open-meteo.com/v1/forecast` | No (free non-commercial tier) |
| **OpenFreeMap** | Client-side vector map style & tiles | `https://tiles.openfreemap.org/styles/liberty` | No |

---

## 8. Prerequisites

- **macOS** (tested on macOS with Zsh)
- **Python** `3.12+` (verified with `Python 3.14.5`)
- **Node.js** `20+` and **npm** `10+` (verified with `Node.js v24.14.1` and `npm 11.11.0`)
- **OpenRouteService API key** (free Standard plan from HeiGIT / OpenRouteService)

---

## 9. Environment Configuration

Copy `.env.example` to `.env` at the repository root and configure your secrets before running the backend:

```bash
cp .env.example .env
```

Review `.env` and configure the environment variables used by `backend/config/settings.py` and Vite:

| Variable | Default / Placeholder in `.env.example` | Scope & Purpose |
| :--- | :--- | :--- |
| `DJANGO_SECRET_KEY` | `replace-with-a-secure-random-secret-key` | Django cryptographic secret (dev fallback used only when `DJANGO_DEBUG=True`) |
| `DJANGO_DEBUG` | `True` | Boolean flag (`true`/`false`, `1`/`0`, `yes`/`no`, `on`/`off`) |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1` | Comma-separated allowed Host headers |
| `CORS_ALLOWED_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Comma-separated allowed frontend CORS origins |
| `DATABASE_NAME` | `db.sqlite3` | SQLite database filename under `backend/` |
| `ORS_API_KEY` | *(empty — required for routing)* | Backend-only OpenRouteService / HeiGIT API key |
| `ORS_BASE_URL` | `https://api.heigit.org` | OpenRouteService / Pelias host URL |
| `ORS_REQUEST_TIMEOUT_SECONDS` | `15` | HTTP timeout for ORS / Pelias requests |
| `OPEN_METEO_BASE_URL` | `https://api.open-meteo.com/v1` | Open-Meteo Forecast API base URL |
| `OPEN_METEO_TIMEOUT_SECONDS` | `15` | HTTP timeout for Open-Meteo requests |
| `OPEN_METEO_BATCH_SIZE` | `20` | Max deduplicated coordinates per Open-Meteo batch |
| `WEATHER_CACHE_TTL_SECONDS` | `600` | `LocMemCache` TTL in seconds for normalized forecasts |
| `VITE_API_BASE_URL` | `http://localhost:8000` | Public backend base URL read by the React client |
| `VITE_APP_NAME` | `Weather-Aware Truck Routing` | Typed public frontend metadata variable in `.env.example` |

**Production Mode (`DJANGO_DEBUG=False`):**
- Set `DJANGO_DEBUG=False` (unrecognized non-boolean values raise `ImproperlyConfigured`).
- Provide a real, non-insecure `DJANGO_SECRET_KEY`. When `DJANGO_DEBUG=False`, Django raises `ImproperlyConfigured` if `DJANGO_SECRET_KEY` is missing, blank, uses a `django-insecure-*` key, or leaves the `.env.example` placeholder unchanged.
- Set explicit non-wildcard hosts in `DJANGO_ALLOWED_HOSTS` (for example `api.example.com`). Unset values default to `localhost,127.0.0.1`, and `*` is rejected with `ImproperlyConfigured` when `DJANGO_DEBUG=False`.
- Set `CORS_ALLOWED_ORIGINS` to your production frontend origin(s), separated by commas.

> **Security Note:** Never commit `.env` to version control or put `ORS_API_KEY` or `DJANGO_SECRET_KEY` into `VITE_*` variables. Only non-sensitive public variables prefixed with `VITE_` (`VITE_API_BASE_URL`; `VITE_APP_NAME` is also typed in `frontend/src/vite-env.d.ts`) are exposed to Vite.

---

## 10. Backend Installation (macOS)

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
```

---

## 11. Frontend Installation (macOS)

```bash
cd frontend
npm install
```

---

## 12. Running Both Servers Simultaneously

Open two terminal windows from the repository root:

**Terminal 1 — Django Backend (`http://localhost:8000`):**
```bash
cd backend
source .venv/bin/activate
python manage.py runserver
```

**Terminal 2 — React / Vite Frontend (`http://localhost:5173`):**
```bash
cd frontend
npm run dev
```

Then open [http://localhost:5173](http://localhost:5173) in your browser.

---

## 13. Running Backend Tests

From `backend/` with `.venv` activated:

```bash
cd backend
source .venv/bin/activate
python manage.py check
python manage.py test
```

The backend suite uses mocked external HTTP calls and isolated `LocMemCache` contexts, so tests run deterministically without hitting live OpenRouteService or Open-Meteo quotas.

---

## 14. Running Frontend Checks and Tests

From `frontend/`:

```bash
cd frontend
npm run typecheck
npm run test
npm run build
```

---

## 15. API Summary

| Method & Path | Purpose |
| :--- | :--- |
| `GET /api/health/` | Service liveness and SQLite database connectivity check |
| `GET /api/locations/autocomplete/?q=...&limit=5` | Backend-proxied HeiGIT Pelias autocomplete returning coordinates |
| `POST /api/routes/` | Full HGV routing, SLERP checkpoints, ETAs, Open-Meteo forecasts, risk classification, recommendation, and 49-hour slider payload |

See [docs/api.md](docs/api.md) for complete request schemas, response fields, and error codes.

---

## 16. Attribution

- **Weather Forecasts:** Weather data by [Open-Meteo.com](https://open-meteo.com/), also returned in the `/api/routes/` `weather_attribution` payload and displayed in the dashboard footer and weather views.
- **Map Tiles & Data:** Vector styling and tiles rendered via MapLibre GL JS from OpenFreeMap (`OpenFreeMap © OpenMapTiles Data from OpenStreetMap`) with attribution controls visible on the map canvas.

---

## 17. Honest Limitations

- **Non-traffic-aware baseline ETAs:** OpenRouteService `driving-hgv` durations reflect baseline road speeds (`is_traffic_aware: false`) and do not incorporate live traffic congestion.
- **OpenRouteService quota & distance rules:** Free Standard keys enforce daily and per-minute rate limits; trips whose road distance exceeds ORS's 100 km `alternative_routes` limit rely on querying `fastest`, `shortest`, and `recommended` preferences separately.
- **Checkpoint spatial resolution:** Weather is sampled at `10`, `25`, or `50`-mile checkpoints rather than every raw polyline vertex; micro-weather between checkpoints is not separately queried.
- **Open-Meteo forecast horizon:** Departure dates beyond Open-Meteo's forecast horizon (~16 days) or during upstream outages yield `DATA_UNAVAILABLE` and make routes ineligible for recommendation (`recommended_route_id: null`).
- **Process-local cache:** `LocMemCache` lives inside each Django process and is not shared across multiple server workers.

---

## 18. Troubleshooting

- **`503 ors_not_configured` on autocomplete or route generation:** Verify `ORS_API_KEY` is set in root `.env` and restart the Django server so `python-dotenv` reloads it.
- **`429 ors_rate_limited`:** Wait briefly or verify your OpenRouteService daily/minute quota has not been exhausted.
- **Frontend cannot reach backend (`Network error` / CORS error):** Ensure Django is running on port `8000`, `CORS_ALLOWED_ORIGINS` in `.env` includes `http://localhost:5173`, and `VITE_API_BASE_URL=http://localhost:8000` is configured.
- **Map tiles blank or slow:** Check internet connectivity to `https://tiles.openfreemap.org/styles/liberty`. Table views, cards, and checkpoint details remain functional even if map tiles fail to load.

---

## 19. Security Considerations

- **Secret & production configuration hardening:** `ORS_API_KEY` and `DJANGO_SECRET_KEY` are read solely in `backend/config/settings.py` and never serialized into API responses, React components, `VITE_*` variables, or `frontend/dist` bundles. When `DJANGO_DEBUG=False`, Django fails fast (`ImproperlyConfigured`) if `DJANGO_SECRET_KEY` is missing, insecure, or a placeholder, or if `DJANGO_ALLOWED_HOSTS` contains `*`.
- **Safe logging:** `ors_client.py` and `open_meteo_client.py` log structured request IDs, statuses, and timing without logging `Authorization` headers or secret values.
- **Input validation & error hygiene:** DRF serializers reject malformed coordinates, identical origin/destination pairs, naive departure timestamps, invalid checkpoint intervals (`10`/`25`/`50`), and negative/boolean cargo weights without leaking stack traces in JSON errors.
- **VCS hygiene:** `.gitignore` ignores `.env`, `.env.*`, `.venv/`, `node_modules/`, `dist/`, `infra/.build/`, `*.zip`, and `*.sqlite3` while preserving `.env.example`.

---

## 20. AWS Serverless Deployment (`ap-south-1`)

A low-cost AWS serverless deployment configuration is prepared under `infra/`:

- **Backend:** Django ASGI adapted via `Mangum` (`config.asgi.handler`) on **AWS Lambda** (`python3.13`, `arm64`, `512 MB`, `90s` timeout, SQLite health check at `/tmp/db.sqlite3`) exposed over a public **Lambda Function URL** (`AuthType: NONE`) with 7-day CloudWatch log retention.
- **Frontend:** Private **Amazon S3** bucket (`infra/template.yaml`) fronted by **Amazon CloudFront** HTTPS delivery via Origin Access Control (OAC), configured at build time via `VITE_API_BASE_URL=<Lambda Function URL>`.
- **Packaging & Scripts:** `infra/scripts/build-lambda.sh` cross-installs Linux ARM64 wheels on macOS without Docker or SAM CLI, while `prepare-artifact-bucket.sh`, `deploy-backend.sh`, `configure-lambda-env.sh`, and `deploy-frontend.sh` enforce non-root IAM usage, interactive confirmation, zero-secret CloudFormation templates, and region checks (`ap-south-1`).

See [AWS Serverless Deployment Guide](docs/aws-deployment.md) for architecture details, post-deploy `DJANGO_ALLOWED_HOSTS` / `CORS_ALLOWED_ORIGINS` / secret setup, cost assumptions, and cleanup commands.
