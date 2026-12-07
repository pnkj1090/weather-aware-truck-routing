import type { RouteCheckpoint } from '../../types/api';
import { formatMiles, formatTimestampLocal, formatWeatherValue } from '../../utils/formatters';
import { RISK_STYLES } from '../../utils/riskStyles';

interface CheckpointDetailsProps {
  checkpoint: RouteCheckpoint;
}

export function CheckpointDetails({ checkpoint }: CheckpointDetailsProps) {
  const { weather_at_eta: weather, risk_assessment: risk } = checkpoint;
  const badgeStyle = RISK_STYLES[risk.risk_level];

  return (
    <aside
      aria-labelledby="checkpoint-detail-heading"
      className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 sm:p-5"
    >
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-200 pb-3">
        <div>
          <h3 id="checkpoint-detail-heading" className="text-sm font-bold text-slate-900">
            Checkpoint #{checkpoint.sequence_number} Details ({checkpoint.checkpoint_id})
          </h3>
          <p className="mt-0.5 text-xs text-slate-600">
            Coordinates: {checkpoint.latitude.toFixed(4)}, {checkpoint.longitude.toFixed(4)} ·
            From Origin: {formatMiles(checkpoint.distance_from_origin_miles)} ·
            Preceding Segment: {formatMiles(checkpoint.segment_distance_miles)}
          </p>
        </div>

        <span
          className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium ${badgeStyle.badgeClass}`}
        >
          <span className={`h-2 w-2 rounded-full ${badgeStyle.dotClass}`} aria-hidden="true" />
          <span>{badgeStyle.label}</span>
        </span>
      </div>

      <div className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-2">
        <div className="rounded-lg border border-slate-200 bg-white p-3.5">
          <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
            ETA &amp; Weather Conditions
          </h4>
          <dl className="mt-2.5 space-y-1.5 text-xs">
            <div className="flex justify-between gap-2">
              <dt className="text-slate-600">Estimated Arrival</dt>
              <dd className="font-medium text-slate-900">
                {formatTimestampLocal(checkpoint.estimated_arrival_time)}
              </dd>
            </div>
            <div className="flex justify-between gap-2">
              <dt className="text-slate-600">ETA Method</dt>
              <dd className="font-mono text-[11px] text-slate-700">{checkpoint.eta_method}</dd>
            </div>
            <div className="flex justify-between gap-2">
              <dt className="text-slate-600">Wind (10m)</dt>
              <dd className="font-medium text-slate-900">
                {formatWeatherValue(weather.wind_speed_mph, 'mph')} ({risk.wind_classification})
              </dd>
            </div>
            <div className="flex justify-between gap-2">
              <dt className="text-slate-600">Rainfall</dt>
              <dd className="font-medium text-slate-900">
                {formatWeatherValue(weather.rain_in_hr, 'in/hr', 2)} ({risk.rain_classification})
              </dd>
            </div>
            <div className="flex justify-between gap-2">
              <dt className="text-slate-600">Snowfall</dt>
              <dd className="font-medium text-slate-900">
                {formatWeatherValue(weather.snowfall_in_hr, 'in/hr', 2)} ({risk.snow_classification})
              </dd>
            </div>
          </dl>
        </div>

        <div className="rounded-lg border border-slate-200 bg-white p-3.5">
          <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
            Risk Analysis &amp; Overrides
          </h4>

          {!risk.is_weather_complete && (
            <div className="mt-2 rounded-md border border-amber-200 bg-amber-50 px-2.5 py-2 text-xs text-amber-900">
              <span className="font-semibold">Incomplete Weather Data:</span> Missing{' '}
              {risk.missing_fields.join(', ')}. Missing values are never treated as Low risk.
            </div>
          )}

          {risk.applied_overrides.length > 0 && (
            <div className="mt-2 rounded-md border border-orange-200 bg-orange-50 px-2.5 py-2 text-xs text-orange-900">
              <p className="font-semibold">
                Load-Specific Override Applied (Base Wind: {risk.base_wind_classification})
              </p>
              <ul className="mt-1 list-disc space-y-0.5 pl-4">
                {risk.applied_overrides.map((item, idx) => (
                  <li key={idx}>{item}</li>
                ))}
              </ul>
            </div>
          )}

          <ul className="mt-2.5 list-disc space-y-1 pl-4 text-xs text-slate-700">
            {risk.explanations.map((line, idx) => (
              <li key={idx}>{line}</li>
            ))}
          </ul>
        </div>
      </div>
    </aside>
  );
}
