import { RiskSummary } from './RiskSummary';
import type { AnalyzedRoute } from '../../types/api';
import { formatDurationMinutes, formatMiles } from '../../utils/formatters';
import { RECOMMENDATION_STATUS_STYLES } from '../../utils/riskStyles';

interface RouteCardProps {
  route: AnalyzedRoute;
  isSelected: boolean;
  onSelect: (routeId: string) => void;
}

export function RouteCard({ route, isSelected, onSelect }: RouteCardProps) {
  const statusStyle = RECOMMENDATION_STATUS_STYLES[route.recommendation_status];
  const summary = route.risk_summary;

  return (
    <article
      className={`rounded-xl border bg-white p-5 transition ${
        isSelected
          ? 'border-blue-700 ring-2 ring-blue-700/20 shadow-md'
          : 'border-slate-200 shadow-sm hover:border-slate-300'
      }`}
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <span
              className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-semibold ${statusStyle.className}`}
            >
              {statusStyle.label}
              {route.recommendation_rank !== null ? ` · Rank #${route.recommendation_rank}` : ''}
            </span>
            <span className="rounded bg-slate-100 px-2 py-0.5 text-xs font-medium capitalize text-slate-700">
              {route.routing_preference}
            </span>
            <span
              className={`rounded px-2 py-0.5 text-xs font-medium ${
                summary.is_eligible
                  ? 'bg-emerald-50 text-emerald-800'
                  : 'bg-red-50 text-red-800'
              }`}
            >
              {summary.is_eligible ? 'Eligible' : 'Ineligible'}
            </span>
          </div>

          <h3 className="mt-2 text-base font-bold text-slate-900">{route.route_name}</h3>
        </div>

        <button
          type="button"
          onClick={() => onSelect(route.route_id)}
          aria-pressed={isSelected}
          className={`min-h-[38px] rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
            isSelected
              ? 'bg-blue-700 text-white'
              : 'border border-slate-300 bg-white text-slate-800 hover:bg-slate-50'
          }`}
        >
          {isSelected ? 'Inspecting Route' : 'Inspect Checkpoints'}
        </button>
      </div>

      <dl className="mt-4 grid grid-cols-2 gap-3 border-y border-slate-100 py-3 sm:grid-cols-4">
        <div>
          <dt className="text-xs text-slate-500">Total Distance</dt>
          <dd className="mt-0.5 text-sm font-semibold text-slate-900">
            {formatMiles(summary.total_distance_miles)}
          </dd>
        </div>
        <div>
          <dt className="text-xs text-slate-500">Est. Duration</dt>
          <dd className="mt-0.5 text-sm font-semibold text-slate-900">
            {formatDurationMinutes(summary.total_duration_minutes)}
          </dd>
        </div>
        <div>
          <dt className="text-xs text-slate-500">Avg Risk Score</dt>
          <dd className="mt-0.5 text-sm font-semibold text-slate-900">
            {summary.average_risk_score !== null ? summary.average_risk_score.toFixed(2) : 'Unavailable'}
          </dd>
        </div>
        <div>
          <dt className="text-xs text-slate-500">Checkpoints</dt>
          <dd className="mt-0.5 text-sm font-semibold text-slate-900">
            {route.checkpoints.length}
          </dd>
        </div>
      </dl>

      <div className="mt-4">
        <RiskSummary summary={summary} compact />
      </div>

      {!summary.is_eligible && summary.ineligibility_reasons.length > 0 && (
        <div className="mt-4 rounded-lg border border-red-200 bg-red-50/70 px-3.5 py-2.5 text-xs text-red-900">
          <p className="font-semibold">Exclusion Reasons</p>
          <ul className="mt-1 list-disc space-y-0.5 pl-4">
            {summary.ineligibility_reasons.map((reason, idx) => (
              <li key={idx}>{reason}</li>
            ))}
          </ul>
        </div>
      )}
    </article>
  );
}
