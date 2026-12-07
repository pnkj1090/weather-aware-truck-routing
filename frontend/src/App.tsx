import { Suspense, lazy } from 'react';
import { CheckpointTable } from './components/checkpoints/CheckpointTable';
import { AppShell } from './components/layout/AppShell';
import { RouteResults } from './components/routes/RouteResults';
import { TripPlanner } from './components/trip/TripPlanner';
import { ForecastSliderPanel } from './components/weather/ForecastSlider';
import { useBackendHealth } from './hooks/useBackendHealth';
import { useRoutePlanning } from './hooks/useRoutePlanning';

const LazyRouteMap = lazy(() =>
  import('./components/map/RouteMap').then((mod) => ({ default: mod.RouteMap })),
);

function MapLoadingPlaceholder() {
  return (
    <section
      aria-live="polite"
      aria-label="Loading interactive route map"
      className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm"
    >
      <div className="border-b border-slate-200 px-4 py-3 sm:px-5">
        <div className="h-5 w-56 animate-pulse rounded bg-slate-200" />
        <div className="mt-1.5 h-3.5 w-80 animate-pulse rounded bg-slate-100" />
      </div>
      <div className="flex h-[380px] items-center justify-center bg-slate-100/70 sm:h-[460px] lg:h-[520px]">
        <div className="flex items-center gap-3 rounded-lg border border-slate-200 bg-white px-4 py-3 text-sm text-slate-700 shadow-xs">
          <span
            className="h-4 w-4 animate-spin rounded-full border-2 border-blue-700 border-t-transparent"
            aria-hidden="true"
          />
          <span>Loading interactive route &amp; weather map…</span>
        </div>
      </div>
    </section>
  );
}

export function App() {
  const { connectionState, refetch: refetchHealth } = useBackendHealth();
  const {
    isLoading,
    errorMessage,
    response,
    orderedRoutes,
    selectedRoute,
    selectedCheckpointId,
    sliderOffsetHours,
    lastRequest,
    submitTrip,
    retryLastTrip,
    selectRoute,
    selectCheckpoint,
    setSliderOffsetHours,
  } = useRoutePlanning();

  return (
    <AppShell
      connectionState={connectionState}
      onRefreshHealth={refetchHealth}
      hasResults={Boolean(response)}
      attribution={response?.weather_attribution}
    >
      <div className="space-y-6">
        <TripPlanner isLoading={isLoading} onSubmit={submitTrip} />

        {isLoading && (
          <section
            aria-live="polite"
            className="rounded-xl border border-blue-200 bg-blue-50/70 p-6 text-sm text-blue-900"
          >
            <div className="flex items-center gap-3">
              <span
                className="h-5 w-5 animate-spin rounded-full border-2 border-blue-700 border-t-transparent"
                aria-hidden="true"
              />
              <div>
                <p className="font-semibold">Calculating safe truck routes and ETA forecasts…</p>
                <p className="mt-0.5 text-xs text-blue-800">
                  Generating OpenRouteService HGV alternatives, sampling checkpoints, fetching
                  Open-Meteo forecasts, and evaluating load-specific weather rules.
                </p>
              </div>
            </div>
          </section>
        )}

        {errorMessage && !isLoading && (
          <section
            role="alert"
            className="rounded-xl border border-red-300 bg-red-50 p-5 text-sm text-red-900"
          >
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div>
                <h2 className="font-bold">Unable to Evaluate Routes</h2>
                <p className="mt-1 text-xs leading-relaxed text-red-800">{errorMessage}</p>
              </div>
              {lastRequest && (
                <button
                  type="button"
                  onClick={retryLastTrip}
                  className="rounded-lg border border-red-300 bg-white px-3.5 py-2 text-xs font-semibold text-red-800 hover:bg-red-100"
                >
                  Retry Request
                </button>
              )}
            </div>
          </section>
        )}

        {!response && !isLoading && !errorMessage && (
          <section className="rounded-xl border border-dashed border-slate-300 bg-white p-8 text-center">
            <h2 className="text-base font-semibold text-slate-900">
              Ready for Route Safety Analysis
            </h2>
            <p className="mx-auto mt-1.5 max-w-xl text-sm text-slate-600">
              Select an origin and destination, enter your cargo weight, choose a checkpoint
              interval, and set your departure time to compare HGV routes, interactive map layers,
              and forecasted weather risks.
            </p>
          </section>
        )}

        {response && (
          <div className="space-y-6">
            <RouteResults
              response={response}
              orderedRoutes={orderedRoutes}
              selectedRouteId={selectedRoute?.route_id ?? null}
              onSelectRoute={selectRoute}
            />

            <Suspense fallback={<MapLoadingPlaceholder />}>
              <LazyRouteMap
                routes={orderedRoutes}
                selectedRoute={selectedRoute}
                selectedCheckpointId={selectedCheckpointId}
                forecastSlider={response.forecast_slider ?? null}
                sliderOffsetHours={sliderOffsetHours}
                onSelectRoute={selectRoute}
                onSelectCheckpoint={selectCheckpoint}
              />
            </Suspense>

            {selectedRoute && (
              <CheckpointTable
                route={selectedRoute}
                selectedCheckpointId={selectedCheckpointId}
                onSelectCheckpoint={selectCheckpoint}
              />
            )}

            {selectedRoute && response.forecast_slider && (
              <ForecastSliderPanel
                slider={response.forecast_slider}
                selectedRoute={selectedRoute}
                offsetHours={sliderOffsetHours}
                onChangeOffset={setSliderOffsetHours}
              />
            )}
          </div>
        )}
      </div>
    </AppShell>
  );
}

export default App;
