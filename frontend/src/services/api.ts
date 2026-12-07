import type { BackendErrorPayload } from '../types/api';

const DEFAULT_API_BASE_URL = 'http://localhost:8000';

export const API_BASE_URL: string = (
  import.meta.env.VITE_API_BASE_URL?.trim() || DEFAULT_API_BASE_URL
).replace(/\/+$/, '');

export class ApiClientError extends Error {
  public readonly statusCode: number | null;
  public readonly errorCode: string | null;
  public readonly requestId: string | null;
  public readonly details?: unknown;

  constructor(
    message: string,
    options?: {
      statusCode?: number | null;
      errorCode?: string | null;
      requestId?: string | null;
      details?: unknown;
    },
  ) {
    super(message);
    this.name = 'ApiClientError';
    this.statusCode = options?.statusCode ?? null;
    this.errorCode = options?.errorCode ?? null;
    this.requestId = options?.requestId ?? null;
    this.details = options?.details;
  }
}

function formatValidationDetail(detail: Record<string, unknown>): string {
  const parts: string[] = [];
  for (const [field, value] of Object.entries(detail)) {
    if (Array.isArray(value)) {
      parts.push(`${field}: ${value.map(String).join(', ')}`);
    } else if (value && typeof value === 'object') {
      parts.push(`${field}: ${formatValidationDetail(value as Record<string, unknown>)}`);
    } else if (value !== undefined && value !== null) {
      parts.push(`${field}: ${String(value)}`);
    }
  }
  return parts.join(' | ');
}

function extractErrorMessage(
  status: number,
  statusText: string,
  parsedBody: unknown,
): { message: string; errorCode: string | null; requestId: string | null } {
  if (parsedBody && typeof parsedBody === 'object') {
    const payload = parsedBody as BackendErrorPayload;
    const errorCode = typeof payload.error_code === 'string' ? payload.error_code : null;
    const requestId = typeof payload.request_id === 'string' ? payload.request_id : null;

    if (typeof payload.detail === 'string' && payload.detail.trim()) {
      return { message: payload.detail.trim(), errorCode, requestId };
    }
    if (payload.detail && typeof payload.detail === 'object') {
      const formatted = formatValidationDetail(payload.detail);
      if (formatted) {
        return { message: formatted, errorCode, requestId };
      }
    }
  }

  if (status === 429) {
    return {
      message: 'API rate limit reached. Please wait a moment and try again.',
      errorCode: 'rate_limited',
      requestId: null,
    };
  }

  return {
    message: `Request failed with HTTP ${status}${statusText ? ` (${statusText})` : ''}.`,
    errorCode: null,
    requestId: null,
  };
}

export async function apiRequest<TResponse>(
  path: string,
  init: {
    method: 'GET' | 'POST';
    body?: unknown;
    signal?: AbortSignal;
  },
): Promise<TResponse> {
  const normalizedPath = path.startsWith('/') ? path : `/${path}`;
  const url = `${API_BASE_URL}${normalizedPath}`;

  const headers: Record<string, string> = {
    Accept: 'application/json',
  };
  if (init.body !== undefined) {
    headers['Content-Type'] = 'application/json';
  }

  let response: Response;
  try {
    response = await fetch(url, {
      method: init.method,
      headers,
      body: init.body !== undefined ? JSON.stringify(init.body) : undefined,
      signal: init.signal,
    });
  } catch (error: unknown) {
    if (error instanceof DOMException && error.name === 'AbortError') {
      throw error;
    }
    throw new ApiClientError(
      'Unable to reach the backend API. Confirm the Django server is running and CORS is enabled.',
      { errorCode: 'network_error' },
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
    const { message, errorCode, requestId } = extractErrorMessage(
      response.status,
      response.statusText,
      parsedBody,
    );
    throw new ApiClientError(message, {
      statusCode: response.status,
      errorCode,
      requestId,
      details: parsedBody,
    });
  }

  if (parsedBody === null) {
    throw new ApiClientError('Backend returned an empty or non-JSON response.', {
      statusCode: response.status,
      errorCode: 'invalid_response',
    });
  }

  return parsedBody as TResponse;
}
