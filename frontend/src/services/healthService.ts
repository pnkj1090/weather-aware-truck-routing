import { apiGet } from './apiClient';
import type { HealthCheckResponse } from '../types/health';

export async function fetchBackendHealth(signal?: AbortSignal): Promise<HealthCheckResponse> {
  return apiGet<HealthCheckResponse>('/api/health/', signal);
}
