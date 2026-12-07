import type { RouteCheckpoint } from '../../types/api';
import { formatMiles, formatTimestampLocal, formatWeatherValue } from '../../utils/formatters';
import { RISK_STYLES } from '../../utils/riskStyles';

interface MapCheckpointDetailsProps {
  checkpoint: RouteCheckpoint;
}

export function MapCheckpointDetails({ checkpoint }: MapCheckpointDetailsProps) {
  const { weather_at_eta: weather, risk_assessment: risk } = checkpoint;
  const riskStyle = RISK_STYLES[risk.risk_level];

  return (
    <div className="border-t border-slate-200 bg-slate-50/90 px-4 py-3 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-bold text-slate-900">
            Selected Checkpoint #{checkpoint.sequence_number}
          </span>
          <span
            className={`inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[11px] font-medium ${riskStyle.badgeClass}`}
          >
            <span className={`h-1.5 w-1.5 rounded-full ${riskStyle.dotClass}`} aria-hidden="true" />
            <span>{riskStyle.label}</span>
          </span>
          <span className="text-slate-600">
            {formatMiles(checkpoint.distance_from_origin_miles)} from origin · ETA:{' '}
            <span className="font-medium text-slate-800">
              {formatTimestampLocal(checkpoint.estimated_arrival_time)}
            </span>
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-3 text-slate-700">
          <span>
            Wind:{' '}
            <strong className="text-slate-900">
              {formatWeatherValue(weather.wind_speed_mph, 'mph')}
            </strong>
          </span>
          <span>
            Rain:{' '}
            <strong className="text-slate-900">
              {formatWeatherValue(weather.rain_in_hr, 'in/hr', 2)}
            </strong>
          </span>
          <span>
            Snow:{' '}
            <strong className="text-slate-900">
              {formatWeatherValue(weather.snowfall_in_hr, 'in/hr', 2)}
            </strong>
          </span>
        </div>
      </div>

      {!risk.is_weather_complete && (
        <p className="mt-1.5 text-[11px] font-medium text-amber-900">
          Missing ETA weather fields: {risk.missing_fields.join(', ')}.
        </p>
      )}
    </div>
  );
}
