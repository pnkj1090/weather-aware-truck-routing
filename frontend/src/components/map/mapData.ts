import type { Feature, FeatureCollection, LineString, Point } from 'geojson';
import type { AnalyzedRoute, ForecastSlider } from '../../types/api';
import {
  CHECKPOINT_RISK_COLORS,
  WEATHER_METRICS,
  type WeatherMetricKey,
} from './mapStyles';

export interface RouteFeatureProperties {
  route_id: string;
  route_name: string;
  routing_preference: string;
  recommendation_status: AnalyzedRoute['recommendation_status'];
  recommendation_rank: number | null;
  is_selected: boolean;
  is_eligible: boolean;
}

export interface EndpointFeatureProperties {
  endpoint_type: 'origin' | 'destination';
  marker_code: 'O' | 'D';
  label: string;
}

export interface CheckpointFeatureProperties {
  checkpoint_id: string;
  sequence_number: number;
  label: string;
  risk_level: string;
  risk_color: string;
  estimated_arrival_time: string;
  distance_from_origin_miles: number;
  segment_distance_miles: number;
  is_selected: boolean;
  is_weather_complete: boolean;
}

export interface HeatmapFeatureProperties {
  checkpoint_id: string;
  metric: Exclude<WeatherMetricKey, 'off'>;
  raw_value: number;
  weight: number;
}

export interface HeatmapBuildResult {
  featureCollection: FeatureCollection<Point, HeatmapFeatureProperties>;
  totalCheckpoints: number;
  availableCount: number;
  missingCount: number;
  frameTimestampUtc: string | null;
}

export function isValidLonLatPair(coord: unknown): coord is [number, number] {
  if (!Array.isArray(coord) || coord.length < 2) {
    return false;
  }
  const lon = coord[0];
  const lat = coord[1];
  return (
    typeof lon === 'number' &&
    typeof lat === 'number' &&
    Number.isFinite(lon) &&
    Number.isFinite(lat) &&
    lon >= -180 &&
    lon <= 180 &&
    lat >= -90 &&
    lat <= 90
  );
}

export function isValidLatLon(lat: number, lon: number): boolean {
  return (
    typeof lat === 'number' &&
    typeof lon === 'number' &&
    Number.isFinite(lat) &&
    Number.isFinite(lon) &&
    lat >= -90 &&
    lat <= 90 &&
    lon >= -180 &&
    lon <= 180
  );
}

export function buildRoutesFeatureCollection(
  routes: AnalyzedRoute[],
  selectedRouteId: string | null,
  showAlternatives: boolean,
): FeatureCollection<LineString, RouteFeatureProperties> {
  const visibleRoutes = showAlternatives
    ? routes
    : routes.filter((r) => r.route_id === selectedRouteId);

  const features: Array<Feature<LineString, RouteFeatureProperties>> = [];

  for (const route of visibleRoutes) {
    const rawCoords = route.geometry?.coordinates ?? route.coordinates;
    if (!Array.isArray(rawCoords)) {
      continue;
    }
    const validCoords: [number, number][] = rawCoords
      .filter(isValidLonLatPair)
      .map((pair) => [pair[0], pair[1]]);

    if (validCoords.length < 2) {
      continue;
    }

    features.push({
      type: 'Feature',
      geometry: {
        type: 'LineString',
        coordinates: validCoords,
      },
      properties: {
        route_id: route.route_id,
        route_name: route.route_name,
        routing_preference: route.routing_preference,
        recommendation_status: route.recommendation_status,
        recommendation_rank: route.recommendation_rank,
        is_selected: route.route_id === selectedRouteId,
        is_eligible: route.risk_summary.is_eligible,
      },
    });
  }

  return {
    type: 'FeatureCollection',
    features,
  };
}

export function buildEndpointsFeatureCollection(
  selectedRoute: AnalyzedRoute | null,
  fallbackRoutes: AnalyzedRoute[],
): FeatureCollection<Point, EndpointFeatureProperties> {
  const sourceRoute = selectedRoute ?? fallbackRoutes[0] ?? null;
  if (!sourceRoute) {
    return { type: 'FeatureCollection', features: [] };
  }

  const rawCoords = sourceRoute.geometry?.coordinates ?? sourceRoute.coordinates;
  if (!Array.isArray(rawCoords)) {
    return { type: 'FeatureCollection', features: [] };
  }
  const validCoords = rawCoords.filter(isValidLonLatPair);
  if (validCoords.length < 2) {
    return { type: 'FeatureCollection', features: [] };
  }

  const first = validCoords[0];
  const last = validCoords[validCoords.length - 1];
  if (!first || !last) {
    return { type: 'FeatureCollection', features: [] };
  }

  return {
    type: 'FeatureCollection',
    features: [
      {
        type: 'Feature',
        geometry: { type: 'Point', coordinates: [first[0], first[1]] },
        properties: {
          endpoint_type: 'origin',
          marker_code: 'O',
          label: 'Origin',
        },
      },
      {
        type: 'Feature',
        geometry: { type: 'Point', coordinates: [last[0], last[1]] },
        properties: {
          endpoint_type: 'destination',
          marker_code: 'D',
          label: 'Destination',
        },
      },
    ],
  };
}

export function buildCheckpointsFeatureCollection(
  route: AnalyzedRoute | null,
  selectedCheckpointId: string | null,
): FeatureCollection<Point, CheckpointFeatureProperties> {
  if (!route) {
    return { type: 'FeatureCollection', features: [] };
  }

  const features: Array<Feature<Point, CheckpointFeatureProperties>> = [];

  for (const cp of route.checkpoints) {
    if (!isValidLatLon(cp.latitude, cp.longitude)) {
      continue;
    }
    const riskLevel = cp.risk_assessment.risk_level;
    features.push({
      type: 'Feature',
      geometry: {
        type: 'Point',
        coordinates: [cp.longitude, cp.latitude],
      },
      properties: {
        checkpoint_id: cp.checkpoint_id,
        sequence_number: cp.sequence_number,
        label: String(cp.sequence_number),
        risk_level: riskLevel,
        risk_color: CHECKPOINT_RISK_COLORS[riskLevel] ?? CHECKPOINT_RISK_COLORS.DATA_UNAVAILABLE,
        estimated_arrival_time: cp.estimated_arrival_time,
        distance_from_origin_miles: cp.distance_from_origin_miles,
        segment_distance_miles: cp.segment_distance_miles,
        is_selected: cp.checkpoint_id === selectedCheckpointId,
        is_weather_complete: cp.risk_assessment.is_weather_complete,
      },
    });
  }

  return {
    type: 'FeatureCollection',
    features,
  };
}

export function buildWeatherHeatmapFeatureCollection(
  route: AnalyzedRoute | null,
  slider: ForecastSlider | null,
  offsetHours: number,
  metric: WeatherMetricKey,
): HeatmapBuildResult {
  const totalCheckpoints = route?.checkpoints.length ?? 0;

  if (metric === 'off' || !route || !slider) {
    return {
      featureCollection: { type: 'FeatureCollection', features: [] },
      totalCheckpoints,
      availableCount: 0,
      missingCount: 0,
      frameTimestampUtc: null,
    };
  }

  const frame =
    slider.frames.find((f) => f.offset_hours === offsetHours) ?? slider.frames[0] ?? null;

  if (!frame) {
    return {
      featureCollection: { type: 'FeatureCollection', features: [] },
      totalCheckpoints,
      availableCount: 0,
      missingCount: totalCheckpoints,
      frameTimestampUtc: null,
    };
  }

  const metricConfig = WEATHER_METRICS[metric];
  const observations = frame.observations.filter((obs) => obs.route_id === route.route_id);

  const features: Array<Feature<Point, HeatmapFeatureProperties>> = [];
  let missingCount = 0;

  for (const obs of observations) {
    if (!isValidLatLon(obs.latitude, obs.longitude)) {
      missingCount += 1;
      continue;
    }

    const rawValue =
      metric === 'wind'
        ? obs.wind_speed_mph
        : metric === 'rain'
          ? obs.rain_in_hr
          : obs.snowfall_in_hr;

    // Never coerce null/unavailable weather to 0 or invent interpolated values
    if (rawValue === null || !Number.isFinite(rawValue) || rawValue < 0) {
      missingCount += 1;
      continue;
    }

    const weight = Math.min(1, Math.max(0, rawValue / metricConfig.referenceMax));
    features.push({
      type: 'Feature',
      geometry: {
        type: 'Point',
        coordinates: [obs.longitude, obs.latitude],
      },
      properties: {
        checkpoint_id: obs.checkpoint_id,
        metric,
        raw_value: rawValue,
        weight,
      },
    });
  }

  return {
    featureCollection: {
      type: 'FeatureCollection',
      features,
    },
    totalCheckpoints: observations.length || totalCheckpoints,
    availableCount: features.length,
    missingCount,
    frameTimestampUtc: frame.timestamp_utc,
  };
}

export function computeRoutesBounds(
  routes: AnalyzedRoute[],
): [[number, number], [number, number]] | null {
  let minLon = Infinity;
  let minLat = Infinity;
  let maxLon = -Infinity;
  let maxLat = -Infinity;
  let foundAny = false;

  for (const route of routes) {
    const rawCoords = route.geometry?.coordinates ?? route.coordinates;
    if (!Array.isArray(rawCoords)) {
      continue;
    }
    for (const coord of rawCoords) {
      if (!isValidLonLatPair(coord)) {
        continue;
      }
      foundAny = true;
      if (coord[0] < minLon) minLon = coord[0];
      if (coord[1] < minLat) minLat = coord[1];
      if (coord[0] > maxLon) maxLon = coord[0];
      if (coord[1] > maxLat) maxLat = coord[1];
    }
  }

  if (!foundAny) {
    return null;
  }

  return [
    [minLon, minLat],
    [maxLon, maxLat],
  ];
}
