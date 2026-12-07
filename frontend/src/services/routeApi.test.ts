import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiClientError } from './api';
import { generateSafeRoutes, searchLocations } from './routeApi';
import type { RouteGenerationRequest } from '../types/api';

const SAMPLE_REQUEST: RouteGenerationRequest = {
  origin: { latitude: 41.8781, longitude: -87.6298, label: 'Chicago, IL' },
  destination: { latitude: 41.525, longitude: -88.0817, label: 'Joliet, IL' },
  departure_time: '2026-12-10T08:00:00-06:00',
  checkpoint_interval_miles: 25,
  cargo_weight_lb: 35000,
};

describe('routeApi and error normalization', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('sends correct autocomplete and route generation payloads', async () => {
    const fetchMock = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ status: 'success', count: 0, suggestions: [] }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ status: 'success', route_count: 1, routes: [] }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }),
      );

    await searchLocations('Chicago', 5);
    expect(fetchMock).toHaveBeenNthCalledWith(
      1,
      'http://localhost:8000/api/locations/autocomplete/?q=Chicago&limit=5',
      expect.objectContaining({ method: 'GET' }),
    );

    await generateSafeRoutes(SAMPLE_REQUEST);
    expect(fetchMock).toHaveBeenNthCalledWith(
      2,
      'http://localhost:8000/api/routes/',
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify(SAMPLE_REQUEST),
      }),
    );
  });

  it('normalizes HTTP 400 validation errors, 429 rate limits, and 500 errors', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          status: 'error',
          error_code: 'validation_error',
          detail: { cargo_weight_lb: ['Ensure this value is greater than or equal to 0.'] },
          request_id: 'req-400',
        }),
        { status: 400, headers: { 'Content-Type': 'application/json' } },
      ),
    );

    await expect(generateSafeRoutes(SAMPLE_REQUEST)).rejects.toMatchObject({
      name: 'ApiClientError',
      statusCode: 400,
      errorCode: 'validation_error',
      requestId: 'req-400',
      message: 'cargo_weight_lb: Ensure this value is greater than or equal to 0.',
    });

    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          status: 'error',
          error_code: 'ors_rate_limited',
          detail: 'OpenRouteService rate limit exceeded.',
        }),
        { status: 429, headers: { 'Content-Type': 'application/json' } },
      ),
    );

    await expect(generateSafeRoutes(SAMPLE_REQUEST)).rejects.toMatchObject({
      statusCode: 429,
      errorCode: 'ors_rate_limited',
    });

    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          status: 'error',
          error_code: 'internal_server_error',
          detail: 'Unexpected failure.',
        }),
        { status: 500, headers: { 'Content-Type': 'application/json' } },
      ),
    );

    await expect(generateSafeRoutes(SAMPLE_REQUEST)).rejects.toMatchObject({
      statusCode: 500,
      errorCode: 'internal_server_error',
    });
  });

  it('handles network failures and preserves AbortController cancellation', async () => {
    vi.spyOn(globalThis, 'fetch').mockRejectedValueOnce(new TypeError('Failed to fetch'));

    await expect(generateSafeRoutes(SAMPLE_REQUEST)).rejects.toBeInstanceOf(ApiClientError);

    const controller = new AbortController();
    vi.spyOn(globalThis, 'fetch').mockRejectedValueOnce(
      new DOMException('The operation was aborted.', 'AbortError'),
    );
    controller.abort();

    await expect(generateSafeRoutes(SAMPLE_REQUEST, controller.signal)).rejects.toMatchObject({
      name: 'AbortError',
    });
  });
});
