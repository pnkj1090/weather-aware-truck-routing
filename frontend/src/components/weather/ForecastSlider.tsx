import type { CSSProperties } from 'react';
import type { AnalyzedRoute, ForecastSlider } from '../../types/api';
import { formatTimestampLocal, formatWeatherValue } from '../../utils/formatters';

interface ForecastSliderPanelProps {
  slider: ForecastSlider;
  selectedRoute: AnalyzedRoute;
  offsetHours: number;
  onChangeOffset: (offset: number) => void;
}

export function ForecastSliderPanel({
  slider,
  selectedRoute,
  offsetHours,
  onChangeOffset,
}: ForecastSliderPanelProps) {
  const frames = slider.frames;
  const currentFrame =
    frames.find((frame) => frame.offset_hours === offsetHours) ?? frames[0] ?? null;

  const minOffset = slider.start_offset_hours;
  const maxOffset = slider.end_offset_hours;
  const progressPct =
    maxOffset > minOffset ? ((offsetHours - minOffset) / (maxOffset - minOffset)) * 100 : 0;

  const routeObservations = currentFrame
    ? currentFrame.observations.filter((obs) => obs.route_id === selectedRoute.route_id)
    : [];

  const sliderStyle = {
    '--slider-progress': `${progressPct}%`,
  } as CSSProperties;

  return (
    <section
      id="forecast-explorer"
      aria-labelledby="forecast-slider-heading"
      className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6"
    >
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 pb-4">
        <div>
          <h2 id="forecast-slider-heading" className="text-lg font-bold text-slate-900">
            49-Hour Forecast Explorer — {selectedRoute.route_name}
          </h2>
          <p className="mt-1 text-xs text-slate-600">
            Explore hourly forecast conditions from departure (+0h through +48h). Moving this
            slider only previews forecast frames and never alters checkpoint ETAs, eligibility, or
            the safety recommendation.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => onChangeOffset(Math.max(minOffset, offsetHours - 1))}
            disabled={offsetHours <= minOffset}
            className="rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-40"
          >
            -1h
          </button>
          <button
            type="button"
            onClick={() => onChangeOffset(Math.min(maxOffset, offsetHours + 1))}
            disabled={offsetHours >= maxOffset}
            className="rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-40"
          >
            +1h
          </button>
          <button
            type="button"
            onClick={() => onChangeOffset(0)}
            disabled={offsetHours === 0}
            className="rounded-md border border-slate-300 bg-slate-50 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100 disabled:opacity-40"
          >
            Reset (0h)
          </button>
        </div>
      </div>

      <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-4">
        <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
          <label htmlFor="forecast-offset-slider" className="font-semibold text-slate-800">
            Forecast Offset: <span className="text-blue-700">+{offsetHours}h</span> from departure
          </label>
          {currentFrame && (
            <span className="text-xs font-medium text-slate-700">
              {formatTimestampLocal(currentFrame.timestamp_utc)}{' '}
              <span className="text-slate-500">({currentFrame.timestamp_utc})</span>
            </span>
          )}
        </div>

        <input
          id="forecast-offset-slider"
          type="range"
          min={minOffset}
          max={maxOffset}
          step={slider.step_hours}
          value={offsetHours}
          onChange={(e) => onChangeOffset(Number(e.target.value))}
          aria-valuetext={
            currentFrame
              ? `Plus ${offsetHours} hours, ${formatTimestampLocal(currentFrame.timestamp_utc)}`
              : `Plus ${offsetHours} hours`
          }
          style={sliderStyle}
          className="forecast-range mt-2"
        />

        <div className="flex justify-between text-[11px] font-medium text-slate-500">
          <span>0h (Departure)</span>
          <span>+12h</span>
          <span>+24h</span>
          <span>+36h</span>
          <span>+48h</span>
        </div>
      </div>

      <div className="overflow-x-auto rounded-lg border border-slate-200">
        <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
          <thead className="bg-slate-50 text-[11px] font-semibold uppercase tracking-wider text-slate-600">
            <tr>
              <th scope="col" className="px-3 py-2.5">Checkpoint</th>
              <th scope="col" className="px-3 py-2.5">Coordinates</th>
              <th scope="col" className="px-3 py-2.5">Wind</th>
              <th scope="col" className="px-3 py-2.5">Rain</th>
              <th scope="col" className="px-3 py-2.5">Snow</th>
              <th scope="col" className="px-3 py-2.5">Data Status</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 bg-white">
            {routeObservations.map((obs) => {
              const hasMissing = obs.missing_fields.length > 0;
              return (
                <tr key={obs.checkpoint_id}>
                  <td className="whitespace-nowrap px-3 py-2.5 font-semibold text-slate-900">
                    {obs.checkpoint_id}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2.5 font-mono text-[11px] text-slate-600">
                    {obs.latitude.toFixed(4)}, {obs.longitude.toFixed(4)}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2.5 text-slate-800">
                    {formatWeatherValue(obs.wind_speed_mph, 'mph')}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2.5 text-slate-800">
                    {formatWeatherValue(obs.rain_in_hr, 'in/hr', 2)}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2.5 text-slate-800">
                    {formatWeatherValue(obs.snowfall_in_hr, 'in/hr', 2)}
                  </td>
                  <td className="px-3 py-2.5">
                    {hasMissing ? (
                      <span className="inline-flex rounded border border-slate-300 bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-700">
                        Missing: {obs.missing_fields.join(', ')}
                      </span>
                    ) : (
                      <span className="inline-flex rounded border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-800">
                        Complete
                      </span>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}
