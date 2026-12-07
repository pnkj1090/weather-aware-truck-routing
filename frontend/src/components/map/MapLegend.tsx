import type { HeatmapBuildResult } from './mapData';
import {
  CHECKPOINT_RISK_COLORS,
  ROUTE_COLORS,
  WEATHER_METRICS,
  type WeatherMetricKey,
} from './mapStyles';
import { formatTimestampLocal } from '../../utils/formatters';

interface MapLegendProps {
  weatherMetric: WeatherMetricKey;
  heatmapStats: HeatmapBuildResult;
}

export function MapLegend({ weatherMetric, heatmapStats }: MapLegendProps) {
  const activeMetric = weatherMetric !== 'off' ? WEATHER_METRICS[weatherMetric] : null;

  return (
    <div className="border-t border-slate-200 bg-white px-4 py-3.5 text-xs">
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="space-y-2.5">
          <p className="font-semibold uppercase tracking-wider text-[11px] text-slate-500">
            Routes &amp; Checkpoints Legend
          </p>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-slate-700">
            <span className="inline-flex items-center gap-1.5">
              <span
                className="inline-block h-1.5 w-5 rounded-full"
                style={{ backgroundColor: ROUTE_COLORS.recommended }}
                aria-hidden="true"
              />
              Recommended
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span
                className="inline-block h-1 w-5 rounded-full"
                style={{ backgroundColor: ROUTE_COLORS.alternative }}
                aria-hidden="true"
              />
              Eligible Alternative
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span
                className="inline-block h-0.5 w-5 border-t-2 border-dashed"
                style={{ borderColor: ROUTE_COLORS.ineligible }}
                aria-hidden="true"
              />
              Ineligible
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span
                className="inline-flex h-4 w-4 items-center justify-center rounded-full text-[10px] font-bold text-white"
                style={{ backgroundColor: ROUTE_COLORS.origin }}
                aria-hidden="true"
              >
                O
              </span>
              Origin
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span
                className="inline-flex h-4 w-4 items-center justify-center rounded-full text-[10px] font-bold text-white"
                style={{ backgroundColor: ROUTE_COLORS.destination }}
                aria-hidden="true"
              >
                D
              </span>
              Destination
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-x-3.5 gap-y-1.5 text-slate-700">
            {(
              [
                ['Low', CHECKPOINT_RISK_COLORS.Low],
                ['Moderate', CHECKPOINT_RISK_COLORS.Moderate],
                ['High', CHECKPOINT_RISK_COLORS.High],
                ['Severe', CHECKPOINT_RISK_COLORS.Severe],
                ['No Travel', CHECKPOINT_RISK_COLORS['No Travel']],
                ['DATA_UNAVAILABLE', CHECKPOINT_RISK_COLORS.DATA_UNAVAILABLE],
              ] as const
            ).map(([label, color]) => (
              <span key={label} className="inline-flex items-center gap-1.5">
                <span
                  className="inline-block h-2.5 w-2.5 rounded-full border border-white shadow-xs"
                  style={{ backgroundColor: color }}
                  aria-hidden="true"
                />
                <span>{label}</span>
              </span>
            ))}
          </div>
        </div>

        <div className="space-y-2 border-t border-slate-100 pt-3 lg:border-l lg:border-t-0 lg:pl-4 lg:pt-0">
          <p className="font-semibold uppercase tracking-wider text-[11px] text-slate-500">
            Weather Heatmap Overlay
          </p>
          {activeMetric ? (
            <div className="space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-semibold text-slate-900">
                  {activeMetric.label} ({activeMetric.unit})
                </span>
                {heatmapStats.frameTimestampUtc && (
                  <span className="text-[11px] font-medium text-slate-600">
                    Forecast: {formatTimestampLocal(heatmapStats.frameTimestampUtc)}
                  </span>
                )}
              </div>

              <div className="space-y-1">
                <div
                  className="h-2.5 w-full rounded-full"
                  style={{
                    background:
                      'linear-gradient(to right, rgba(37,99,235,0.25), #22c55e, #eab308, #f97316, #dc2626)',
                  }}
                  aria-hidden="true"
                />
                <div className="flex justify-between text-[11px] text-slate-500">
                  <span>0 {activeMetric.unit} (Low intensity)</span>
                  <span>
                    {activeMetric.referenceMax}+ {activeMetric.unit} (High intensity)
                  </span>
                </div>
              </div>

              <p className="text-[11px] text-slate-600">
                Weather heatmap is based on available checkpoint forecast samples (
                {heatmapStats.availableCount} of {heatmapStats.totalCheckpoints} checkpoints
                {heatmapStats.missingCount > 0
                  ? `; ${heatmapStats.missingCount} unavailable excluded`
                  : ''}
                ) — visualizes sampled checkpoint observations rather than a continuous gridded
                meteorological forecast.
              </p>

              {heatmapStats.availableCount === 0 && (
                <p role="status" className="text-[11px] font-medium text-amber-800">
                  No available {activeMetric.label.toLowerCase()} observations exist for the selected
                  forecast frame.
                </p>
              )}
            </div>
          ) : (
            <p className="text-slate-600">
              Heatmap overlay is currently off. Select Wind, Rain, or Snow above to visualize
              sampled checkpoint forecast observations for the active slider timestamp.
            </p>
          )}
        </div>
      </div>
    </div>
  );
}
