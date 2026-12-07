export type HealthStatusValue = 'ok' | 'degraded';
export type DatabaseStatusValue = 'connected' | 'unavailable';

export interface HealthCheckResponse {
  status: HealthStatusValue;
  service: string;
  version: string;
  database: DatabaseStatusValue;
  timestamp: string;
}

export type ConnectionState = 'loading' | 'connected' | 'degraded' | 'error';
