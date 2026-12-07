import type { RouteRiskSummary } from '../../types/api';
import { formatMiles } from '../../utils/formatters';
import { RISK_STYLES } from '../../utils/riskStyles';

interface RiskSummaryProps {
  summary: RouteRiskSummary;
  compact?: boolean;
}

export function RiskSummary({ summary, compact = false }: RiskSummaryProps) {
  const total = summary.total_distance_miles > 0 ? summary.total_distance_miles : 1;

  const buckets = [
    { key: 'Low', label: 'Low', miles: summary.low_risk_miles, barClass: RISK_STYLES.Low.barClass },
    { key: 'Moderate', label: 'Moderate', miles: summary.moderate_risk_miles, barClass: RISK_STYLES.Moderate.barClass },
    { key: 'High', label: 'High', miles: summary.high_risk_miles, barClass: RISK_STYLES.High.barClass },
    { key: 'Severe', label: 'Severe', miles: summary.severe_risk_miles, barClass: RISK_STYLES.Severe.barClass },
    { key: 'No Travel', label: 'No Travel', miles: summary.no_travel_miles, barClass: RISK_STYLES['No Travel'].barClass },
    {
      key: 'DATA_UNAVAILABLE',
      label: 'Unavailable',
      miles: summary.data_unavailable_miles,
      barClass: RISK_STYLES.DATA_UNAVAILABLE.barClass,
    },
  ] as const;

  return (
    <div className="space-y-3">
      <div
        className="flex h-2.5 w-full overflow-hidden rounded-full bg-slate-200"
        role="img"
        aria-label={`Risk mileage distribution: ${buckets
          .filter((b) => b.miles > 0)
          .map((b) => `${b.label} ${formatMiles(b.miles)}`)
          .join(', ')}`}
      >
        {buckets.map((bucket) => {
          if (bucket.miles <= 0) {
            return null;
          }
          const pct = (bucket.miles / total) * 100;
          return (
            <div
              key={bucket.key}
              style={{ width: `${pct}%` }}
              className={bucket.barClass}
              title={`${bucket.label}: ${formatMiles(bucket.miles)}`}
            />
          );
        })}
      </div>

      <dl
        className={`grid gap-2 text-xs ${
          compact ? 'grid-cols-3 sm:grid-cols-6' : 'grid-cols-2 sm:grid-cols-3 lg:grid-cols-6'
        }`}
      >
        {buckets.map((bucket) => (
          <div
            key={bucket.key}
            className="rounded-md border border-slate-200 bg-slate-50/70 px-2.5 py-1.5"
          >
            <dt className="flex items-center gap-1.5 text-[11px] font-medium text-slate-600">
              <span className={`h-2 w-2 rounded-full ${bucket.barClass}`} aria-hidden="true" />
              <span>{bucket.label}</span>
            </dt>
            <dd className="mt-0.5 font-semibold text-slate-900">
              {formatMiles(bucket.miles)}
            </dd>
          </div>
        ))}
      </dl>
    </div>
  );
}
