import { useCallback, useEffect, useState } from 'react';
import { ApiError } from '../services/apiClient';
import { fetchBackendHealth } from '../services/healthService';
import type { ConnectionState, HealthCheckResponse } from '../types/health';

interface UseBackendHealthResult {
  connectionState: ConnectionState;
  health: HealthCheckResponse | null;
  errorMessage: string | null;
  refetch: () => void;
}

export function useBackendHealth(): UseBackendHealthResult {
  const [connectionState, setConnectionState] = useState<ConnectionState>('loading');
  const [health, setHealth] = useState<HealthCheckResponse | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [refreshToken, setRefreshToken] = useState<number>(0);

  const refetch = useCallback(() => {
    setRefreshToken((prev) => prev + 1);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    setConnectionState('loading');
    setErrorMessage(null);

    fetchBackendHealth(controller.signal)
      .then((data) => {
        setHealth(data);
        setConnectionState(data.status === 'ok' ? 'connected' : 'degraded');
      })
      .catch((error: unknown) => {
        if (error instanceof DOMException && error.name === 'AbortError') {
          return;
        }
        setHealth(null);
        setConnectionState('error');
        if (error instanceof ApiError) {
          setErrorMessage(error.message);
        } else if (error instanceof Error) {
          setErrorMessage(error.message);
        } else {
          setErrorMessage('An unexpected error occurred while checking backend health.');
        }
      });

    return () => {
      controller.abort();
    };
  }, [refreshToken]);

  return {
    connectionState,
    health,
    errorMessage,
    refetch,
  };
}
