const DEFAULT_API_BASE_URL = 'http://localhost:8000';

export const API_BASE_URL: string = (
  import.meta.env.VITE_API_BASE_URL?.trim() || DEFAULT_API_BASE_URL
).replace(/\/+$/, '');

export class ApiError extends Error {
  public readonly statusCode: number | null;
  public readonly details?: unknown;

  constructor(message: string, statusCode: number | null = null, details?: unknown) {
    super(message);
    this.name = 'ApiError';
    this.statusCode = statusCode;
    this.details = details;
  }
}

export async function apiGet<T>(path: string, signal?: AbortSignal): Promise<T> {
  const normalizedPath = path.startsWith('/') ? path : `/${path}`;
  const url = `${API_BASE_URL}${normalizedPath}`;

  let response: Response;
  try {
    response = await fetch(url, {
      method: 'GET',
      headers: {
        Accept: 'application/json',
      },
      signal,
    });
  } catch (error: unknown) {
    if (error instanceof DOMException && error.name === 'AbortError') {
      throw error;
    }
    throw new ApiError(
      'Unable to reach the backend API. Ensure the Django server is running and CORS is configured.',
    );
  }

  let parsedBody: unknown = null;
  const contentType = response.headers.get('content-type') ?? '';
  if (contentType.includes('application/json')) {
    try {
      parsedBody = await response.json();
    } catch {
      parsedBody = null;
    }
  }

  if (!response.ok) {
    throw new ApiError(
      `Backend returned HTTP ${response.status} (${response.statusText || 'Error'})`,
      response.status,
      parsedBody,
    );
  }

  if (parsedBody === null) {
    throw new ApiError('Backend returned an empty or non-JSON response.', response.status);
  }

  return parsedBody as T;
}
