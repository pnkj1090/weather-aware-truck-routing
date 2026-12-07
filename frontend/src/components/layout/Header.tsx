import { StatusBadge } from '../StatusBadge';
import type { ConnectionState } from '../../types/health';

interface HeaderProps {
  connectionState: ConnectionState;
  onRefreshHealth: () => void;
  hasResults: boolean;
}

export function Header({ connectionState, onRefreshHealth, hasResults }: HeaderProps) {
  return (
    <header className="sticky top-0 z-30 border-b border-slate-800 bg-slate-900 text-white shadow-sm">
      <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-4 py-3.5 sm:px-6 lg:px-8">
        <div className="flex items-center gap-3">
          <div
            className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border border-blue-400/30 bg-blue-600/20 text-blue-300"
            aria-hidden="true"
          >
            <svg
              className="h-5 w-5"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.8"
              strokeLinecap="round"
              strokeLinejoin="round"
            >
              <path d="M1 4h14v11H1z" />
              <path d="M15 8h4l4 4v3h-8V8z" />
              <circle cx="5.5" cy="17.5" r="2" />
              <circle cx="18.5" cy="17.5" r="2" />
            </svg>
          </div>
          <div>
            <p className="text-base font-semibold tracking-tight text-white sm:text-lg">
              Weather-Aware Truck Routing
            </p>
            <p className="text-xs text-slate-300">
              HGV route safety intelligence combining cargo thresholds &amp; ETA forecasts
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-4">
          <nav aria-label="Primary" className="hidden items-center gap-5 text-sm md:flex">
            <a
              href="#trip-planner"
              className="text-slate-200 transition hover:text-white"
            >
              Trip Planner
            </a>
            {hasResults && (
              <>
                <a
                  href="#route-analysis"
                  className="text-slate-200 transition hover:text-white"
                >
                  Route Comparison
                </a>
                <a
                  href="#route-map"
                  className="text-slate-200 transition hover:text-white"
                >
                  Interactive Map
                </a>
                <a
                  href="#checkpoint-details"
                  className="text-slate-200 transition hover:text-white"
                >
                  Checkpoints
                </a>
                <a
                  href="#forecast-explorer"
                  className="text-slate-200 transition hover:text-white"
                >
                  49h Forecast
                </a>
              </>
            )}
          </nav>

          <div className="flex items-center gap-2">
            <StatusBadge state={connectionState} />
            {connectionState === 'error' && (
              <button
                type="button"
                onClick={onRefreshHealth}
                className="rounded-md border border-slate-600 bg-slate-800 px-2.5 py-1 text-xs font-medium text-slate-200 transition hover:bg-slate-700"
              >
                Retry
              </button>
            )}
          </div>
        </div>
      </div>
    </header>
  );
}
