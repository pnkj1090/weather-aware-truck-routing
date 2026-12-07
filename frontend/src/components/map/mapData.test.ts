import { describe, expect, it, vi } from 'vitest';
import {
  buildCheckpointsFeatureCollection,
  buildEndpointsFeatureCollection,
  buildRoutesFeatureCollection,
  buildWeatherHeatmapFeatureCollection,
  computeRoutesBounds,
  isValidLatLon,
  isValidLonLatPair,
} from './mapData';
import { CHECKPOINT_RISK_COLORS } from './mapStyles';
import type { AnalyzedRoute, ForecastSlider, RiskLevel } from '../../types/api';

function makeRoute(overrides: Partial<AnalyzedRoute> = {}): AnalyzedRoute {
  return {
    route_id: 'route-1',
    route_name: 'Fastest HGV Route',
    routing_preference: 'fastest',
    total_distance_meters: 80467.2,
    total_distance_miles: 50,
    total_duration_seconds: 3600,
    total_duration_minutes: 60,
    geometry: {
      type: 'LineString',
      coordinates: [
        [-87.6298, 41.8781],
        [-87.3, 41.65],
        [-87.0, 41.5],
      ],
    },
    coordinates: [
      [-87.6298, 41.8781],
      [-87.3, 41.65],
      [-87.0, 41.5],
    ],
    segments: [],
    instructions: [],
    departure_time: '2026-12-10T08:00:00-06:00',
    is_traffic_aware: false,
    recommendation_status: 'recommended',
    recommendation_rank: 1,
    risk_summary: {
      total_distance_miles: 50,
      low_risk_miles: 50,
      moderate_risk_miles: 0,
      high_risk_miles: 0,
      severe_risk_miles: 0,
      no_travel_miles: 0,
      data_unavailable_miles: 0,
      incomplete_weather_miles: 0,
      average_risk_score: 0,
      total_duration_minutes: 60,
      has_incomplete_weather: false,
      is_eligible: true,
      ineligibility_reasons: [],
    },
    checkpoints: [
      {
        checkpoint_id: 'route-1_cp_1',
        sequence_number: 1,
        latitude: 41.65,
        longitude: -87.3,
        distance_from_origin_miles: 25,
        segment_distance_miles: 25,
        cumulative_duration_seconds: 1800,
        estimated_arrival_time: '2026-12-10T14:30:00Z',
        eta_method: 'step_interpolated',
        weather_at_eta: {
          forecast_timestamp_utc: '2026-12-10T14:30:00Z',
          wind_speed_mph: 15,
          rain_in_hr: 0,
          snowfall_in_hr: 0,
          missing_fields: [],
          is_complete: true,
        },
        risk_assessment: {
          risk_level: 'Low',
          risk_score: 0,
          wind_classification: 'Low',
          rain_classification: 'Low',
          snow_classification: 'Low',
          base_wind_classification: 'Low',
          applied_overrides: [],
          explanations: ['Low risk'],
          missing_fields: [],
          is_weather_complete: true,
          is_eligible: true,
        },
      },
      {
        checkpoint_id: 'route-1_cp_2',
        sequence_number: 2,
        latitude: 41.5,
        longitude: -87.0,
        distance_from_origin_miles: 50,
        segment_distance_miles: 25,
        cumulative_duration_seconds: 3600,
        estimated_arrival_time: '2026-12-10T15:00:00Z',
        eta_method: 'step_interpolated',
        weather_at_eta: {
          forecast_timestamp_utc: '2026-12-10T15:00:00Z',
          wind_speed_mph: null,
          rain_in_hr: 0.1,
          snowfall_in_hr: 0,
          missing_fields: ['wind_speed_mph'],
          is_complete: false,
        },
        risk_assessment: {
          risk_level: 'DATA_UNAVAILABLE',
          risk_score: null,
          wind_classification: 'DATA_UNAVAILABLE',
          rain_classification: 'Moderate',
          snow_classification: 'Low',
          base_wind_classification: 'DATA_UNAVAILABLE',
          applied_overrides: [],
          explanations: ['Missing wind'],
          missing_fields: ['wind_mph'],
          is_weather_complete: false,
          is_eligible: false,
        },
      },
    ],
    ...overrides,
  };
}

describe('mapData GeoJSON builders', () => {
  it('validates coordinates and rejects out-of-range or non-finite values', () => {
    expect(isValidLonLatPair([-87.6298, 41.8781])).toBe(true);
    expect(isValidLonLatPair([181, 41])).toBe(false);
    expect(isValidLonLatPair([-87, 91])).toBe(false);
    expect(isValidLonLatPair([Number.NaN, 41])).toBe(false);
    expect(isValidLatLon(41.8781, -87.6298)).toBe(true);
    expect(isValidLatLon(-91, -87)).toBe(false);
  });

  it('builds route GeoJSON preserving [longitude, latitude] order and selection flags', () => {
    const r1 = makeRoute();
    const r2 = makeRoute({
      route_id: 'route-2',
      route_name: 'Unsafe Short',
      recommendation_status: 'ineligible',
      recommendation_rank: null,
      risk_summary: { ...r1.risk_summary, is_eligible: false },
    });
    const invalidRoute = makeRoute({
      route_id: 'bad-route',
      geometry: { type: 'LineString', coordinates: [[-87.6, 41.8]] },
      coordinates: [[-87.6, 41.8]],
    });

    const fcAll = buildRoutesFeatureCollection([r1, r2, invalidRoute], 'route-1', true);
    expect(fcAll.features).toHaveLength(2);
    expect(fcAll.features[0]?.geometry.coordinates[0]).toEqual([-87.6298, 41.8781]);
    expect(fcAll.features[0]?.properties.is_selected).toBe(true);
    expect(fcAll.features[1]?.properties.recommendation_status).toBe('ineligible');

    const fcSelectedOnly = buildRoutesFeatureCollection([r1, r2], 'route-2', false);
    expect(fcSelectedOnly.features).toHaveLength(1);
    expect(fcSelectedOnly.features[0]?.properties.route_id).toBe('route-2');
  });

  it('computes accurate bounds and origin/destination endpoints', () => {
    const r1 = makeRoute();
    const bounds = computeRoutesBounds([r1]);
    expect(bounds).toEqual([
      [-87.6298, 41.5],
      [-87.0, 41.8781],
    ]);

    const endpoints = buildEndpointsFeatureCollection(r1, [r1]);
    expect(endpoints.features).toHaveLength(2);
    expect(endpoints.features[0]?.geometry.coordinates).toEqual([-87.6298, 41.8781]);
    expect(endpoints.features[0]?.properties.marker_code).toBe('O');
    expect(endpoints.features[1]?.geometry.coordinates).toEqual([-87.0, 41.5]);
    expect(endpoints.features[1]?.properties.marker_code).toBe('D');
  });

  it('builds checkpoint features with risk-based colors and selection state', () => {
    const levels: RiskLevel[] = ['Low', 'Moderate', 'High', 'Severe', 'No Travel', 'DATA_UNAVAILABLE'];
    const base = makeRoute();
    const multiRiskRoute = makeRoute({
      checkpoints: levels.map((lvl, i) => ({
        ...base.checkpoints[0]!,
        checkpoint_id: `cp-${i + 1}`,
        sequence_number: i + 1,
        risk_assessment: {
          ...base.checkpoints[0]!.risk_assessment,
          risk_level: lvl,
        },
      })),
    });

    const cpFc = buildCheckpointsFeatureCollection(multiRiskRoute, 'cp-4');
    expect(cpFc.features).toHaveLength(6);
    expect(cpFc.features.map((f) => f.properties.risk_color)).toEqual([
      CHECKPOINT_RISK_COLORS.Low,
      CHECKPOINT_RISK_COLORS.Moderate,
      CHECKPOINT_RISK_COLORS.High,
      CHECKPOINT_RISK_COLORS.Severe,
      CHECKPOINT_RISK_COLORS['No Travel'],
      CHECKPOINT_RISK_COLORS.DATA_UNAVAILABLE,
    ]);
    expect(cpFc.features[3]?.properties.is_selected).toBe(true);
    expect(cpFc.features[0]?.geometry.coordinates).toEqual([-87.3, 41.65]);
  });

  it('normalizes wind/rain/snow weights, clamps to 0-1, excludes nulls, and ignores API on slider changes', () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch');
    const route = makeRoute();
    const slider: ForecastSlider = {
      departure_time: '2026-12-10T14:00:00Z',
      start_offset_hours: 0,
      end_offset_hours: 48,
      step_hours: 1,
      frames: [
        {
          offset_hours: 0,
          timestamp_utc: '2026-12-10T14:00:00Z',
          observations: [
            {
              route_id: 'route-1',
              checkpoint_id: 'route-1_cp_1',
              latitude: 41.65,
              longitude: -87.3,
              wind_speed_mph: 27.5, // 27.5 / 55 = 0.5
              rain_in_hr: 0.25, // 0.25 / 1.0 = 0.25
              snowfall_in_hr: 4.5, // 4.5 / 3.0 = 1.5 -> clamped to 1
              missing_fields: [],
            },
            {
              route_id: 'route-1',
              checkpoint_id: 'route-1_cp_2',
              latitude: 41.5,
              longitude: -87.0,
              wind_speed_mph: null,
              rain_in_hr: null,
              snowfall_in_hr: null,
              missing_fields: ['wind_speed_mph', 'rain_in_hr', 'snowfall_in_hr'],
            },
          ],
        },
        {
          offset_hours: 12,
          timestamp_utc: '2026-12-11T02:00:00Z',
          observations: [
            {
              route_id: 'route-1',
              checkpoint_id: 'route-1_cp_1',
              latitude: 41.65,
              longitude: -87.3,
              wind_speed_mph: 80, // clamped to 1
              rain_in_hr: 1.8, // clamped to 1
              snowfall_in_hr: 1.5, // 0.5
              missing_fields: [],
            },
          ],
        },
      ],
    };

    const wind0 = buildWeatherHeatmapFeatureCollection(route, slider, 0, 'wind');
    expect(wind0.featureCollection.features).toHaveLength(1);
    expect(wind0.featureCollection.features[0]?.properties.weight).toBeCloseTo(0.5);
    expect(wind0.missingCount).toBe(1);

    const rain0 = buildWeatherHeatmapFeatureCollection(route, slider, 0, 'rain');
    expect(rain0.featureCollection.features[0]?.properties.weight).toBeCloseTo(0.25);

    const snow0 = buildWeatherHeatmapFeatureCollection(route, slider, 0, 'snow');
    expect(snow0.featureCollection.features[0]?.properties.weight).toBe(1);

    const wind12 = buildWeatherHeatmapFeatureCollection(route, slider, 12, 'wind');
    expect(wind12.featureCollection.features[0]?.properties.weight).toBe(1);
    expect(wind12.frameTimestampUtc).toBe('2026-12-11T02:00:00Z');

    const off = buildWeatherHeatmapFeatureCollection(route, slider, 0, 'off');
    expect(off.featureCollection.features).toHaveLength(0);

    expect(fetchSpy).not.toHaveBeenCalled();
    fetchSpy.mockRestore();
  });
});
