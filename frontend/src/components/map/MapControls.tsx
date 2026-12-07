import type { WeatherMetricKey } from './mapStyles';

interface MapControlsProps {
  hasRoutes: boolean;
  hasSelectedRoute: boolean;
  showAlternatives: boolean;
  showCheckpoints: boolean;
  weatherMetric: WeatherMetricKey;
  onFitAllRoutes: () => void;
  onFitSelectedRoute: () => void;
  onToggleAlternatives: () => void;
  onToggleCheckpoints: () => void;
  onSelectWeatherMetric: (metric: WeatherMetricKey) => void;
}

const METRIC_OPTIONS: readonly { key: WeatherMetricKey; label: string }[] = [
  { key: 'wind', label: 'Wind' },
  { key: 'rain', label: 'Rain' },
  { key: 'snow', label: 'Snow' },
  { key: 'off', label: 'Off' },
];

export function MapControls({
  hasRoutes,
  hasSelectedRoute,
  showAlternatives,
  showCheckpoints,
  weatherMetric,
  onFitAllRoutes,
  onFitSelectedRoute,
  onToggleAlternatives,
  onToggleCheckpoints,
  onSelectWeatherMetric,
}: MapControlsProps) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-slate-50/80 px-4 py-3">
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          onClick={onFitAllRoutes}
          disabled={!hasRoutes}
          className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 transition hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-45"
        >
          Fit All Routes
        </button>
        <button
          type="button"
          onClick={onFitSelectedRoute}
          disabled={!hasSelectedRoute}
          className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 transition hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-45"
        >
          Fit Selected Route
        </button>

        <span className="mx-1 hidden h-4 w-px bg-slate-300 sm:inline-block" aria-hidden="true" />

        <button
          type="button"
          onClick={onToggleAlternatives}
          aria-pressed={showAlternatives}
          disabled={!hasRoutes}
          className={`rounded-md border px-2.5 py-1.5 text-xs font-medium transition disabled:cursor-not-allowed disabled:opacity-45 ${
            showAlternatives
              ? 'border-blue-300 bg-blue-50 text-blue-800'
              : 'border-slate-300 bg-white text-slate-600 hover:bg-slate-100'
          }`}
        >
          Alternatives
        </button>

        <button
          type="button"
          onClick={onToggleCheckpoints}
          aria-pressed={showCheckpoints}
          disabled={!hasSelectedRoute}
          className={`rounded-md border px-2.5 py-1.5 text-xs font-medium transition disabled:cursor-not-allowed disabled:opacity-45 ${
            showCheckpoints
              ? 'border-blue-300 bg-blue-50 text-blue-800'
              : 'border-slate-300 bg-white text-slate-600 hover:bg-slate-100'
          }`}
        >
          Checkpoints
        </button>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs font-semibold text-slate-700">Weather Heatmap:</span>
        <div role="group" aria-label="Weather heatmap metric" className="inline-flex rounded-md border border-slate-300 bg-white p-0.5">
          {METRIC_OPTIONS.map((opt) => {
            const active = weatherMetric === opt.key;
            return (
              <button
                key={opt.key}
                type="button"
                onClick={() => onSelectWeatherMetric(opt.key)}
                aria-pressed={active}
                disabled={!hasSelectedRoute}
                className={`rounded px-2.5 py-1 text-xs font-medium transition disabled:cursor-not-allowed disabled:opacity-45 ${
                  active
                    ? 'bg-slate-900 text-white'
                    : 'text-slate-700 hover:bg-slate-100'
                }`}
              >
                {opt.label}
              </button>
            );
          })}
        </div>
      </div>
    </div>
  );
}
