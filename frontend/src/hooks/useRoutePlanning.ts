import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiClientError } from '../services/api';
import { generateSafeRoutes } from '../services/routeApi';
import type {
  AnalyzedRoute,
  RouteGenerationRequest,
  RouteGenerationResponse,
} from '../types/api';

function getSortedRoutesForDisplay(response: RouteGenerationResponse): AnalyzedRoute[] {
  const priorityWeight: Record<AnalyzedRoute['recommendation_status'], number> = {
    recommended: 0,
    alternative: 1,
    ineligible: 2,
  };
  return [...response.routes].sort((a, b) => {
    const statusDiff =
      priorityWeight[a.recommendation_status] - priorityWeight[b.recommendation_status];
    if (statusDiff !== 0) {
      return statusDiff;
    }
    const rankA = a.recommendation_rank ?? Number.MAX_SAFE_INTEGER;
    const rankB = b.recommendation_rank ?? Number.MAX_SAFE_INTEGER;
    if (rankA !== rankB) {
      return rankA - rankB;
    }
    return a.route_name.localeCompare(b.route_name);
  });
}

export interface UseRoutePlanningResult {
  isLoading: boolean;
  errorMessage: string | null;
  errorCode: string | null;
  response: RouteGenerationResponse | null;
  orderedRoutes: AnalyzedRoute[];
  selectedRoute: AnalyzedRoute | null;
  selectedCheckpointId: string | null;
  sliderOffsetHours: number;
  lastRequest: RouteGenerationRequest | null;
  submitTrip: (request: RouteGenerationRequest) => Promise<void>;
  retryLastTrip: () => Promise<void>;
  selectRoute: (routeId: string) => void;
  selectCheckpoint: (checkpointId: string | null) => void;
  setSliderOffsetHours: (offset: number) => void;
}

export function useRoutePlanning(): UseRoutePlanningResult {
  const [isLoading, setIsLoading] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [errorCode, setErrorCode] = useState<string | null>(null);
  const [response, setResponse] = useState<RouteGenerationResponse | null>(null);
  const [orderedRoutes, setOrderedRoutes] = useState<AnalyzedRoute[]>([]);
  const [selectedRouteId, setSelectedRouteId] = useState<string | null>(null);
  const [selectedCheckpointId, setSelectedCheckpointId] = useState<string | null>(null);
  const [sliderOffsetHours, setSliderOffsetHours] = useState<number>(0);
  const [lastRequest, setLastRequest] = useState<RouteGenerationRequest | null>(null);

  const abortRef = useRef<AbortController | null>(null);
  const inFlightRef = useRef(false);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  const submitTrip = useCallback(async (request: RouteGenerationRequest) => {
    if (inFlightRef.current) {
      return;
    }

    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    inFlightRef.current = true;

    setLastRequest(request);
    setIsLoading(true);
    setErrorMessage(null);
    setErrorCode(null);

    try {
      const result = await generateSafeRoutes(request, controller.signal);
      const sorted = getSortedRoutesForDisplay(result);
      const initialRoute =
        sorted.find((r) => r.route_id === result.recommendation.recommended_route_id) ??
        sorted[0] ??
        null;

      setResponse(result);
      setOrderedRoutes(sorted);
      setSelectedRouteId(initialRoute?.route_id ?? null);
      setSelectedCheckpointId(initialRoute?.checkpoints[0]?.checkpoint_id ?? null);
      setSliderOffsetHours(result.forecast_slider?.start_offset_hours ?? 0);
    } catch (error: unknown) {
      if (error instanceof DOMException && error.name === 'AbortError') {
        return;
      }
      if (error instanceof ApiClientError) {
        setErrorMessage(error.message);
        setErrorCode(error.errorCode);
      } else if (error instanceof Error) {
        setErrorMessage(error.message);
        setErrorCode(null);
      } else {
        setErrorMessage('An unexpected error occurred while evaluating truck routes.');
        setErrorCode(null);
      }
    } finally {
      inFlightRef.current = false;
      setIsLoading(false);
    }
  }, []);

  const retryLastTrip = useCallback(async () => {
    if (lastRequest) {
      await submitTrip(lastRequest);
    }
  }, [lastRequest, submitTrip]);

  const selectRoute = useCallback(
    (routeId: string) => {
      setSelectedRouteId(routeId);
      const target = orderedRoutes.find((r) => r.route_id === routeId) ?? null;
      setSelectedCheckpointId(target?.checkpoints[0]?.checkpoint_id ?? null);
    },
    [orderedRoutes],
  );

  const selectedRoute =
    orderedRoutes.find((r) => r.route_id === selectedRouteId) ?? orderedRoutes[0] ?? null;

  return {
    isLoading,
    errorMessage,
    errorCode,
    response,
    orderedRoutes,
    selectedRoute,
    selectedCheckpointId,
    sliderOffsetHours,
    lastRequest,
    submitTrip,
    retryLastTrip,
    selectRoute,
    selectCheckpoint: setSelectedCheckpointId,
    setSliderOffsetHours,
  };
}
