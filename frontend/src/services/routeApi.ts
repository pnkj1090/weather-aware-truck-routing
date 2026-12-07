import { apiRequest } from './api';
import type {
  LocationAutocompleteResponse,
  RouteGenerationRequest,
  RouteGenerationResponse,
} from '../types/api';

export async function searchLocations(
  query: string,
  limit = 5,
  signal?: AbortSignal,
): Promise<LocationAutocompleteResponse> {
  const params = new URLSearchParams({
    q: query.trim(),
    limit: String(limit),
  });
  return apiRequest<LocationAutocompleteResponse>(
    `/api/locations/autocomplete/?${params.toString()}`,
    {
      method: 'GET',
      signal,
    },
  );
}

export async function generateSafeRoutes(
  payload: RouteGenerationRequest,
  signal?: AbortSignal,
): Promise<RouteGenerationResponse> {
  return apiRequest<RouteGenerationResponse>('/api/routes/', {
    method: 'POST',
    body: payload,
    signal,
  });
}
