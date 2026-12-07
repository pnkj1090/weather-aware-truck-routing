import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Map as MapLibreMap,
  NavigationControl,
  ScaleControl,
  setWorkerUrl,
  type GeoJSONSource,
  type MapLayerMouseEvent,
} from 'maplibre-gl';
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url';
import 'maplibre-gl/dist/maplibre-gl.css';

import { MapCheckpointDetails } from './MapCheckpointDetails';
import { MapControls } from './MapControls';
import { MapLegend } from './MapLegend';
import {
  buildCheckpointsFeatureCollection,
  buildEndpointsFeatureCollection,
  buildRoutesFeatureCollection,
  buildWeatherHeatmapFeatureCollection,
  computeRoutesBounds,
} from './mapData';
import {
  OPENFREEMAP_LIBERTY_STYLE_URL,
  ROUTE_COLORS,
  type WeatherMetricKey,
} from './mapStyles';
import type { AnalyzedRoute, ForecastSlider } from '../../types/api';

setWorkerUrl(workerUrl);

interface RouteMapProps {
  routes: AnalyzedRoute[];
  selectedRoute: AnalyzedRoute | null;
  selectedCheckpointId: string | null;
  forecastSlider: ForecastSlider | null;
  sliderOffsetHours: number;
  onSelectRoute: (routeId: string) => void;
  onSelectCheckpoint: (checkpointId: string) => void;
}

const ROUTES_SOURCE_ID = 'routes-source';
const ENDPOINTS_SOURCE_ID = 'endpoints-source';
const CHECKPOINTS_SOURCE_ID = 'checkpoints-source';
const HEATMAP_SOURCE_ID = 'weather-heatmap-source';

const ROUTE_CLICK_LAYERS = [
  'routes-recommended-layer',
  'routes-alternative-layer',
  'routes-ineligible-layer',
] as const;

export function RouteMap({
  routes,
  selectedRoute,
  selectedCheckpointId,
  forecastSlider,
  sliderOffsetHours,
  onSelectRoute,
  onSelectCheckpoint,
}: RouteMapProps) {
  const [showAlternatives, setShowAlternatives] = useState<boolean>(true);
  const [showCheckpoints, setShowCheckpoints] = useState<boolean>(true);
  const [weatherMetric, setWeatherMetric] = useState<WeatherMetricKey>('wind');
  const [mapError, setMapError] = useState<string | null>(null);
  const [isMapReady, setIsMapReady] = useState<boolean>(false);

  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<MapLibreMap | null>(null);
  const styleReadyRef = useRef<boolean>(false);
  const prevRoutesIdentityRef = useRef<AnalyzedRoute[] | null>(null);
  const prevSelectedRouteIdRef = useRef<string | null>(null);

  const selectedRouteId = selectedRoute?.route_id ?? null;

  const routesFc = useMemo(
    () => buildRoutesFeatureCollection(routes, selectedRouteId, showAlternatives),
    [routes, selectedRouteId, showAlternatives],
  );

  const endpointsFc = useMemo(
    () => buildEndpointsFeatureCollection(selectedRoute, routes),
    [selectedRoute, routes],
  );

  const checkpointsFc = useMemo(
    () => buildCheckpointsFeatureCollection(selectedRoute, selectedCheckpointId),
    [selectedRoute, selectedCheckpointId],
  );

  const heatmapResult = useMemo(
    () =>
      buildWeatherHeatmapFeatureCollection(
        selectedRoute,
        forecastSlider,
        sliderOffsetHours,
        weatherMetric,
      ),
    [selectedRoute, forecastSlider, sliderOffsetHours, weatherMetric],
  );

  const selectedCheckpoint = useMemo(() => {
    if (!selectedRoute) return null;
    return (
      selectedRoute.checkpoints.find((cp) => cp.checkpoint_id === selectedCheckpointId) ??
      selectedRoute.checkpoints[0] ??
      null
    );
  }, [selectedRoute, selectedCheckpointId]);

  const callbacksRef = useRef({ onSelectRoute, onSelectCheckpoint });
  callbacksRef.current = { onSelectRoute, onSelectCheckpoint };

  const latestRenderStateRef = useRef({
    routesFc,
    endpointsFc,
    checkpointsFc,
    heatmapFc: heatmapResult.featureCollection,
    showCheckpoints,
    weatherMetric,
    routes,
  });
  latestRenderStateRef.current = {
    routesFc,
    endpointsFc,
    checkpointsFc,
    heatmapFc: heatmapResult.featureCollection,
    showCheckpoints,
    weatherMetric,
    routes,
  };

  const fitBoundsToRoutes = useCallback((targetRoutes: AnalyzedRoute[]) => {
    const map = mapRef.current;
    if (!map || !styleReadyRef.current) {
      return;
    }
    const bounds = computeRoutesBounds(targetRoutes);
    if (!bounds) {
      return;
    }
    map.fitBounds(bounds, {
      padding: { top: 48, right: 48, bottom: 48, left: 48 },
      maxZoom: 12,
      duration: 600,
    });
  }, []);

  // Initialize MapLibre once on mount and clean up strictly on unmount
  useEffect(() => {
    const container = containerRef.current;
    if (!container) {
      return;
    }

    let isDisposed = false;
    let map: MapLibreMap;

    try {
      map = new MapLibreMap({
        container,
        style: OPENFREEMAP_LIBERTY_STYLE_URL,
        center: [0, 20],
        zoom: 1.4,
        attributionControl: {},
      });
    } catch (error: unknown) {
      const msg =
        error instanceof Error ? error.message : 'WebGL or MapLibre initialization failed.';
      setMapError(`Interactive map unavailable: ${msg}`);
      return;
    }

    mapRef.current = map;
    map.addControl(new NavigationControl({ showCompass: true }), 'top-right');
    map.addControl(new ScaleControl({ unit: 'imperial' }), 'bottom-left');

    const handleLoad = () => {
      if (isDisposed) {
        return;
      }
      styleReadyRef.current = true;
      setIsMapReady(true);
      setMapError(null);

      const state = latestRenderStateRef.current;

      map.addSource(HEATMAP_SOURCE_ID, {
        type: 'geojson',
        data: state.heatmapFc,
      });

      map.addSource(ROUTES_SOURCE_ID, {
        type: 'geojson',
        data: state.routesFc,
      });

      map.addSource(ENDPOINTS_SOURCE_ID, {
        type: 'geojson',
        data: state.endpointsFc,
      });

      map.addSource(CHECKPOINTS_SOURCE_ID, {
        type: 'geojson',
        data: state.checkpointsFc,
      });

      // 1. Weather heatmap (rendered underneath routes and markers)
      map.addLayer({
        id: 'weather-heatmap-layer',
        type: 'heatmap',
        source: HEATMAP_SOURCE_ID,
        layout: {
          visibility: state.weatherMetric === 'off' ? 'none' : 'visible',
        },
        paint: {
          'heatmap-weight': ['coalesce', ['get', 'weight'], 0],
          'heatmap-intensity': ['interpolate', ['linear'], ['zoom'], 2, 0.8, 8, 1.2, 12, 1.5],
          'heatmap-radius': ['interpolate', ['linear'], ['zoom'], 2, 18, 7, 32, 12, 46],
          'heatmap-opacity': 0.58,
          'heatmap-color': [
            'interpolate',
            ['linear'],
            ['heatmap-density'],
            0,
            'rgba(37, 99, 235, 0)',
            0.15,
            'rgba(37, 99, 235, 0.35)',
            0.4,
            '#22c55e',
            0.65,
            '#eab308',
            0.85,
            '#f97316',
            1,
            '#dc2626',
          ],
        },
      });

      // 2. Selected route casing
      map.addLayer({
        id: 'routes-selected-casing',
        type: 'line',
        source: ROUTES_SOURCE_ID,
        filter: ['==', ['get', 'is_selected'], true],
        layout: {
          'line-cap': 'round',
          'line-join': 'round',
        },
        paint: {
          'line-color': ROUTE_COLORS.selectedCasing,
          'line-width': 10,
          'line-opacity': 0.35,
        },
      });

      // 3. Ineligible routes (muted dashed red)
      map.addLayer({
        id: 'routes-ineligible-layer',
        type: 'line',
        source: ROUTES_SOURCE_ID,
        filter: ['==', ['get', 'recommendation_status'], 'ineligible'],
        layout: {
          'line-cap': 'round',
          'line-join': 'round',
        },
        paint: {
          'line-color': ROUTE_COLORS.ineligible,
          'line-dasharray': [2, 2],
          'line-width': ['case', ['==', ['get', 'is_selected'], true], 5, 3.5],
          'line-opacity': ['case', ['==', ['get', 'is_selected'], true], 0.85, 0.55],
        },
      });

      // 4. Eligible alternative routes
      map.addLayer({
        id: 'routes-alternative-layer',
        type: 'line',
        source: ROUTES_SOURCE_ID,
        filter: ['==', ['get', 'recommendation_status'], 'alternative'],
        layout: {
          'line-cap': 'round',
          'line-join': 'round',
        },
        paint: {
          'line-color': ROUTE_COLORS.alternative,
          'line-width': ['case', ['==', ['get', 'is_selected'], true], 6, 4],
          'line-opacity': ['case', ['==', ['get', 'is_selected'], true], 0.92, 0.65],
        },
      });

      // 5. Recommended route (most prominent)
      map.addLayer({
        id: 'routes-recommended-layer',
        type: 'line',
        source: ROUTES_SOURCE_ID,
        filter: ['==', ['get', 'recommendation_status'], 'recommended'],
        layout: {
          'line-cap': 'round',
          'line-join': 'round',
        },
        paint: {
          'line-color': ROUTE_COLORS.recommended,
          'line-width': ['case', ['==', ['get', 'is_selected'], true], 7.5, 5.5],
          'line-opacity': 0.95,
        },
      });

      // 6. Origin & destination markers
      map.addLayer({
        id: 'endpoints-circle-layer',
        type: 'circle',
        source: ENDPOINTS_SOURCE_ID,
        paint: {
          'circle-radius': 10,
          'circle-color': [
            'match',
            ['get', 'endpoint_type'],
            'origin',
            ROUTE_COLORS.origin,
            ROUTE_COLORS.destination,
          ],
          'circle-stroke-width': 2.5,
          'circle-stroke-color': '#ffffff',
        },
      });

      map.addLayer({
        id: 'endpoints-label-layer',
        type: 'symbol',
        source: ENDPOINTS_SOURCE_ID,
        layout: {
          'text-field': ['get', 'marker_code'],
          'text-font': ['Noto Sans Bold'],
          'text-size': 11,
          'text-allow-overlap': true,
        },
        paint: {
          'text-color': '#ffffff',
        },
      });

      // 7. Numbered checkpoint markers (above routes & endpoints)
      map.addLayer({
        id: 'checkpoints-halo-layer',
        type: 'circle',
        source: CHECKPOINTS_SOURCE_ID,
        filter: ['==', ['get', 'is_selected'], true],
        layout: {
          visibility: state.showCheckpoints ? 'visible' : 'none',
        },
        paint: {
          'circle-radius': 15,
          'circle-color': 'rgba(37, 99, 235, 0.22)',
          'circle-stroke-width': 2,
          'circle-stroke-color': '#1d4ed8',
        },
      });

      map.addLayer({
        id: 'checkpoints-circle-layer',
        type: 'circle',
        source: CHECKPOINTS_SOURCE_ID,
        layout: {
          visibility: state.showCheckpoints ? 'visible' : 'none',
        },
        paint: {
          'circle-radius': ['case', ['==', ['get', 'is_selected'], true], 11, 9],
          'circle-color': ['get', 'risk_color'],
          'circle-stroke-width': ['case', ['==', ['get', 'is_selected'], true], 2.5, 1.5],
          'circle-stroke-color': '#ffffff',
        },
      });

      map.addLayer({
        id: 'checkpoints-label-layer',
        type: 'symbol',
        source: CHECKPOINTS_SOURCE_ID,
        layout: {
          visibility: state.showCheckpoints ? 'visible' : 'none',
          'text-field': ['get', 'label'],
          'text-font': ['Noto Sans Bold'],
          'text-size': 10,
          'text-allow-overlap': true,
        },
        paint: {
          'text-color': '#ffffff',
        },
      });

      const bounds = computeRoutesBounds(state.routes);
      if (bounds) {
        prevRoutesIdentityRef.current = state.routes;
        prevSelectedRouteIdRef.current = selectedRouteId;
        map.fitBounds(bounds, {
          padding: { top: 48, right: 48, bottom: 48, left: 48 },
          maxZoom: 12,
          duration: 0,
        });
      }
    };

    const handleMapClick = (event: MapLayerMouseEvent) => {
      // Prioritize checkpoint markers over underlying route lines
      const checkpointHits = map.queryRenderedFeatures(event.point, {
        layers: ['checkpoints-circle-layer', 'checkpoints-label-layer'].filter((id) =>
          Boolean(map.getLayer(id)),
        ),
      });
      const hitCheckpointId = checkpointHits[0]?.properties?.checkpoint_id;
      if (typeof hitCheckpointId === 'string' && hitCheckpointId) {
        callbacksRef.current.onSelectCheckpoint(hitCheckpointId);
        return;
      }

      const activeRouteLayers = ROUTE_CLICK_LAYERS.filter((id) => Boolean(map.getLayer(id)));
      if (activeRouteLayers.length === 0) {
        return;
      }
      const routeHits = map.queryRenderedFeatures(event.point, {
        layers: activeRouteLayers,
      });
      const hitRouteId = routeHits[0]?.properties?.route_id;
      if (typeof hitRouteId === 'string' && hitRouteId) {
        callbacksRef.current.onSelectRoute(hitRouteId);
      }
    };

    const handlePointerEnter = () => {
      map.getCanvas().style.cursor = 'pointer';
    };

    const handlePointerLeave = () => {
      map.getCanvas().style.cursor = '';
    };

    const handleMapError = (event: { error?: { message?: string } }) => {
      if (isDisposed) {
        return;
      }
      const message = event?.error?.message || '';
      if (
        !styleReadyRef.current ||
        message.toLowerCase().includes('style') ||
        message.toLowerCase().includes('tile')
      ) {
        setMapError(
          'Unable to load OpenFreeMap vector tiles or style. Route comparison and checkpoint tables remain fully usable.',
        );
      }
    };

    map.on('load', handleLoad);
    map.on('error', handleMapError);
    map.on('click', handleMapClick);

    for (const layerId of ROUTE_CLICK_LAYERS) {
      map.on('mouseenter', layerId, handlePointerEnter);
      map.on('mouseleave', layerId, handlePointerLeave);
    }

    map.on('mouseenter', 'checkpoints-circle-layer', handlePointerEnter);
    map.on('mouseleave', 'checkpoints-circle-layer', handlePointerLeave);

    const resizeObserver = new ResizeObserver(() => {
      if (!isDisposed) {
        map.resize();
      }
    });
    resizeObserver.observe(container);

    return () => {
      isDisposed = true;
      styleReadyRef.current = false;
      setIsMapReady(false);
      resizeObserver.disconnect();

      map.off('load', handleLoad);
      map.off('error', handleMapError);
      map.off('click', handleMapClick);

      for (const layerId of ROUTE_CLICK_LAYERS) {
        map.off('mouseenter', layerId, handlePointerEnter);
        map.off('mouseleave', layerId, handlePointerLeave);
      }

      map.off('mouseenter', 'checkpoints-circle-layer', handlePointerEnter);
      map.off('mouseleave', 'checkpoints-circle-layer', handlePointerLeave);

      map.remove();
      mapRef.current = null;
    };
  }, []);

  // Sync GeoJSON sources via setData() without recreating the map
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !styleReadyRef.current || !isMapReady) {
      return;
    }

    const routesSource = map.getSource(ROUTES_SOURCE_ID) as GeoJSONSource | undefined;
    routesSource?.setData(routesFc);

    const endpointsSource = map.getSource(ENDPOINTS_SOURCE_ID) as GeoJSONSource | undefined;
    endpointsSource?.setData(endpointsFc);

    const checkpointsSource = map.getSource(CHECKPOINTS_SOURCE_ID) as GeoJSONSource | undefined;
    checkpointsSource?.setData(checkpointsFc);

    const heatmapSource = map.getSource(HEATMAP_SOURCE_ID) as GeoJSONSource | undefined;
    heatmapSource?.setData(heatmapResult.featureCollection);

    const checkpointVisibility = showCheckpoints ? 'visible' : 'none';
    for (const layerId of [
      'checkpoints-halo-layer',
      'checkpoints-circle-layer',
      'checkpoints-label-layer',
    ]) {
      if (map.getLayer(layerId)) {
        map.setLayoutProperty(layerId, 'visibility', checkpointVisibility);
      }
    }

    if (map.getLayer('weather-heatmap-layer')) {
      map.setLayoutProperty(
        'weather-heatmap-layer',
        'visibility',
        weatherMetric === 'off' ? 'none' : 'visible',
      );
    }
  }, [
    isMapReady,
    routesFc,
    endpointsFc,
    checkpointsFc,
    heatmapResult.featureCollection,
    showCheckpoints,
    weatherMetric,
  ]);

  // Fit bounds when route collection changes or user switches selected route
  useEffect(() => {
    if (!isMapReady) {
      return;
    }
    if (routes.length === 0) {
      prevRoutesIdentityRef.current = routes;
      prevSelectedRouteIdRef.current = selectedRouteId;
      return;
    }

    if (prevRoutesIdentityRef.current !== routes) {
      prevRoutesIdentityRef.current = routes;
      prevSelectedRouteIdRef.current = selectedRouteId;
      fitBoundsToRoutes(routes);
      return;
    }

    if (prevSelectedRouteIdRef.current !== selectedRouteId && selectedRoute) {
      prevSelectedRouteIdRef.current = selectedRouteId;
      fitBoundsToRoutes([selectedRoute]);
    }
  }, [isMapReady, routes, selectedRoute, selectedRouteId, fitBoundsToRoutes]);

  return (
    <section
      id="route-map"
      aria-labelledby="route-map-heading"
      className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-4 py-3 sm:px-5">
        <div>
          <h2 id="route-map-heading" className="text-lg font-bold text-slate-900">
            Interactive Route &amp; Weather Map
          </h2>
          <p className="text-xs text-slate-600">
            Click any route line or numbered checkpoint marker to inspect its safety details.
          </p>
        </div>
        {selectedRoute && (
          <span className="rounded-md bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-700">
            Active: {selectedRoute.route_name}
          </span>
        )}
      </div>

      <MapControls
        hasRoutes={routes.length > 0}
        hasSelectedRoute={Boolean(selectedRoute)}
        showAlternatives={showAlternatives}
        showCheckpoints={showCheckpoints}
        weatherMetric={weatherMetric}
        onFitAllRoutes={() => fitBoundsToRoutes(routes)}
        onFitSelectedRoute={() => {
          if (selectedRoute) {
            fitBoundsToRoutes([selectedRoute]);
          }
        }}
        onToggleAlternatives={() => setShowAlternatives((prev) => !prev)}
        onToggleCheckpoints={() => setShowCheckpoints((prev) => !prev)}
        onSelectWeatherMetric={setWeatherMetric}
      />

      {mapError && (
        <div
          role="alert"
          className="border-b border-amber-200 bg-amber-50 px-4 py-3 text-xs font-medium text-amber-900"
        >
          {mapError}
        </div>
      )}

      <div className="relative h-[380px] w-full sm:h-[460px] lg:h-[520px]">
        <div
          ref={containerRef}
          className="h-full w-full"
          aria-label="Interactive truck route and weather heatmap"
        />

        {routes.length === 0 && !mapError && (
          <div className="pointer-events-none absolute inset-0 flex items-center justify-center bg-slate-900/10 p-4">
            <div className="max-w-md rounded-xl border border-slate-200 bg-white/95 px-5 py-4 text-center shadow-md backdrop-blur-xs">
              <p className="text-sm font-semibold text-slate-900">
                No Routes Generated Yet
              </p>
              <p className="mt-1 text-xs text-slate-600">
                Submit a trip above to render alternative HGV routes, risk-colored checkpoints, and
                forecasted weather heatmaps.
              </p>
            </div>
          </div>
        )}
      </div>

      {selectedCheckpoint && <MapCheckpointDetails checkpoint={selectedCheckpoint} />}

      <MapLegend weatherMetric={weatherMetric} heatmapStats={heatmapResult} />
    </section>
  );
}
