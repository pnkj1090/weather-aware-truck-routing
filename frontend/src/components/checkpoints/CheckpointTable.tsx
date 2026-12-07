import { CheckpointDetails } from './CheckpointDetails';
import type { AnalyzedRoute } from '../../types/api';
import { formatMiles, formatTimestampLocal, formatWeatherValue } from '../../utils/formatters';
import { RISK_STYLES } from '../../utils/riskStyles';

interface CheckpointTableProps {
  route: AnalyzedRoute;
  selectedCheckpointId: string | null;
  onSelectCheckpoint: (checkpointId: string) => void;
}

export function CheckpointTable({
  route,
  selectedCheckpointId,
  onSelectCheckpoint,
}: CheckpointTableProps) {
  const selectedCheckpoint =
    route.checkpoints.find((cp) => cp.checkpoint_id === selectedCheckpointId) ??
    route.checkpoints[0] ??
    null;

  return (
    <section
      id="checkpoint-details"
      aria-labelledby="checkpoint-table-heading"
      className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-4">
        <div>
          <h2 id="checkpoint-table-heading" className="text-lg font-bold text-slate-900">
            Checkpoint Weather &amp; Risk — {route.route_name}
          </h2>
          <p className="text-xs text-slate-600">
            Select any checkpoint row to inspect full weather classifications, missing fields, and
            cargo-weight overrides.
          </p>
        </div>
        <span className="rounded-md bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-700">
          {route.checkpoints.length} checkpoints
        </span>
      </div>

      <div className="overflow-x-auto rounded-lg border border-slate-200">
        <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
          <thead className="bg-slate-50 text-[11px] font-semibold uppercase tracking-wider text-slate-600">
            <tr>
              <th scope="col" className="px-3 py-2.5">CP #</th>
              <th scope="col" className="px-3 py-2.5">From Origin</th>
              <th scope="col" className="px-3 py-2.5">Segment</th>
              <th scope="col" className="px-3 py-2.5">Est. Arrival</th>
              <th scope="col" className="px-3 py-2.5">Wind</th>
              <th scope="col" className="px-3 py-2.5">Rain</th>
              <th scope="col" className="px-3 py-2.5">Snow</th>
              <th scope="col" className="px-3 py-2.5">Risk</th>
              <th scope="col" className="px-3 py-2.5">Overrides / Notes</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 bg-white">
            {route.checkpoints.map((cp) => {
              const isSelected = selectedCheckpoint?.checkpoint_id === cp.checkpoint_id;
              const style = RISK_STYLES[cp.risk_assessment.risk_level];
              const hasOverride = cp.risk_assessment.applied_overrides.length > 0;
              const incomplete = !cp.risk_assessment.is_weather_complete;

              return (
                <tr
                  key={cp.checkpoint_id}
                  className={isSelected ? 'bg-blue-50/70' : 'hover:bg-slate-50'}
                >
                  <td className="whitespace-nowrap px-3 py-2.5 font-semibold text-slate-900">
                    <button
                      type="button"
                      onClick={() => onSelectCheckpoint(cp.checkpoint_id)}
                      aria-pressed={isSelected}
                      className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 font-semibold text-blue-700 underline-offset-2 hover:underline"
                    >
                      <span>#{cp.sequence_number}</span>
                    </button>
                  </td>
                  <td className="whitespace-nowrap px-3 py-2.5 text-slate-800">
                    {formatMiles(cp.distance_from_origin_miles)}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2.5 text-slate-700">
                    {formatMiles(cp.segment_distance_miles)}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2.5 text-slate-700">
                    {formatTimestampLocal(cp.estimated_arrival_time)}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2.5 text-slate-800">
                    {formatWeatherValue(cp.weather_at_eta.wind_speed_mph, 'mph')}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2.5 text-slate-800">
                    {formatWeatherValue(cp.weather_at_eta.rain_in_hr, 'in/hr', 2)}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2.5 text-slate-800">
                    {formatWeatherValue(cp.weather_at_eta.snowfall_in_hr, 'in/hr', 2)}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2.5">
                    <span
                      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${style.badgeClass}`}
                    >
                      <span className={`h-1.5 w-1.5 rounded-full ${style.dotClass}`} aria-hidden="true" />
                      <span>{style.label}</span>
                    </span>
                  </td>
                  <td className="px-3 py-2.5 text-slate-700">
                    <div className="flex flex-wrap items-center gap-1.5">
                      {hasOverride && (
                        <span className="rounded border border-orange-200 bg-orange-50 px-1.5 py-0.5 text-[11px] font-semibold text-orange-900">
                          Load Override
                        </span>
                      )}
                      {incomplete && (
                        <span className="rounded border border-slate-300 bg-slate-100 px-1.5 py-0.5 text-[11px] font-medium text-slate-700">
                          Missing: {cp.risk_assessment.missing_fields.join(', ')}
                        </span>
                      )}
                      {!hasOverride && !incomplete && (
                        <span className="text-slate-400">—</span>
                      )}
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {selectedCheckpoint && <CheckpointDetails checkpoint={selectedCheckpoint} />}
    </section>
  );
}
