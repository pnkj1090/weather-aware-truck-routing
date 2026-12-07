import type { RiskLevel } from '../../types/api';

export const OPENFREEMAP_LIBERTY_STYLE_URL = 'https://tiles.openfreemap.org/styles/liberty';

export type WeatherMetricKey = 'wind' | 'rain' | 'snow' | 'off';

export interface WeatherMetricConfig {
  key: WeatherMetricKey;
  label: string;
  unit: string;
  referenceMax: number;
  description: string;
}

export const WEATHER_METRICS: Record<Exclude<WeatherMetricKey, 'off'>, WeatherMetricConfig> = {
  wind: {
    key: 'wind',
    label: 'Wind Speed',
    unit: 'mph',
    referenceMax: 55.0,
    description: 'Normalized against 55 mph No-Travel wind threshold',
  },
  rain: {
    key: 'rain',
    label: 'Rainfall Rate',
    unit: 'in/hr',
    referenceMax: 1.0,
    description: 'Normalized against 1.0 in/hr Severe/No-Travel rain threshold',
  },
  snow: {
    key: 'snow',
    label: 'Snowfall Rate',
    unit: 'in/hr',
    referenceMax: 3.0,
    description: 'Normalized against 3.0 in/hr Severe/No-Travel snow threshold',
  },
};

export const CHECKPOINT_RISK_COLORS: Record<RiskLevel, string> = {
  Low: '#16a34a',
  Moderate: '#d97706',
  High: '#ea580c',
  Severe: '#dc2626',
  'No Travel': '#7f1d1d',
  DATA_UNAVAILABLE: '#64748b',
};

export const ROUTE_COLORS = {
  recommended: '#059669',
  alternative: '#2563eb',
  ineligible: '#b91c1c',
  selectedCasing: '#0f172a',
  origin: '#0f172a',
  destination: '#1d4ed8',
} as const;
