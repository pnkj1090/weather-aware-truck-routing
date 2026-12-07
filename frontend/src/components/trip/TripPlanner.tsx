import { useMemo, useState } from 'react';
import { LocationAutocomplete } from './LocationAutocomplete';
import type {
  CheckpointIntervalMiles,
  LocationSuggestion,
  RouteGenerationRequest,
} from '../../types/api';
import {
  getLocalTimezoneName,
  getLocalUtcOffsetLabel,
  localInputToOffsetIso,
  toDateTimeLocalInputValue,
} from '../../utils/formatters';

interface TripPlannerProps {
  isLoading: boolean;
  onSubmit: (request: RouteGenerationRequest) => Promise<void>;
}

interface FormErrors {
  origin?: string;
  destination?: string;
  cargoWeight?: string;
  departureTime?: string;
}

const INTERVAL_OPTIONS: readonly CheckpointIntervalMiles[] = [10, 25, 50];

function getDefaultDepartureInputValue(): string {
  const nextHour = new Date(Date.now() + 60 * 60 * 1000);
  nextHour.setMinutes(0, 0, 0);
  return toDateTimeLocalInputValue(nextHour);
}

export function TripPlanner({ isLoading, onSubmit }: TripPlannerProps) {
  const [origin, setOrigin] = useState<LocationSuggestion | null>(null);
  const [destination, setDestination] = useState<LocationSuggestion | null>(null);
  const [cargoWeightInput, setCargoWeightInput] = useState<string>('');
  const [checkpointInterval, setCheckpointInterval] = useState<CheckpointIntervalMiles>(25);
  const [departureInput, setDepartureInput] = useState<string>(getDefaultDepartureInputValue);
  const [errors, setErrors] = useState<FormErrors>({});

  const localTimezoneName = useMemo(() => getLocalTimezoneName(), []);
  const localOffsetLabel = useMemo(() => getLocalUtcOffsetLabel(), []);

  function validateForm(): RouteGenerationRequest | null {
    const nextErrors: FormErrors = {};

    if (!origin) {
      nextErrors.origin = 'Select an origin location from the autocomplete suggestions.';
    }
    if (!destination) {
      nextErrors.destination = 'Select a destination location from the autocomplete suggestions.';
    }

    if (
      origin &&
      destination &&
      (origin.location_id === destination.location_id ||
        (Math.abs(origin.latitude - destination.latitude) < 1e-6 &&
          Math.abs(origin.longitude - destination.longitude) < 1e-6))
    ) {
      nextErrors.destination = 'Destination must be different from the selected origin.';
    }

    const trimmedWeight = cargoWeightInput.trim();
    if (!trimmedWeight) {
      nextErrors.cargoWeight = 'Cargo weight (lb) is required for load-specific wind safety rules.';
    } else {
      const parsedWeight = Number(trimmedWeight);
      if (!Number.isFinite(parsedWeight) || parsedWeight < 0) {
        nextErrors.cargoWeight = 'Enter a valid finite, non-negative cargo weight in pounds.';
      }
    }

    const isoDeparture = localInputToOffsetIso(departureInput);
    if (!isoDeparture) {
      nextErrors.departureTime = 'Select a valid departure date and time.';
    }

    setErrors(nextErrors);
    if (Object.keys(nextErrors).length > 0 || !origin || !destination || !isoDeparture) {
      return null;
    }

    return {
      origin: {
        latitude: origin.latitude,
        longitude: origin.longitude,
        label: origin.label,
      },
      destination: {
        latitude: destination.latitude,
        longitude: destination.longitude,
        label: destination.label,
      },
      departure_time: isoDeparture,
      checkpoint_interval_miles: checkpointInterval,
      cargo_weight_lb: Number(trimmedWeight),
    };
  }

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (isLoading) {
      return;
    }
    const payload = validateForm();
    if (!payload) {
      return;
    }
    await onSubmit(payload);
  }

  return (
    <section
      id="trip-planner"
      aria-labelledby="trip-planner-heading"
      className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6"
    >
      <div className="border-b border-slate-100 pb-4">
        <h1 id="trip-planner-heading" className="text-xl font-semibold tracking-tight text-slate-900">
          Plan Safe Truck Route
        </h1>
        <p className="mt-1 text-sm text-slate-600">
          Evaluate HGV routes against checkpoint arrival forecasts and cargo-weight wind thresholds.
        </p>
      </div>

      <form onSubmit={handleSubmit} noValidate className="mt-5 space-y-5">
        <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
          <LocationAutocomplete
            id="origin-location"
            label="Origin"
            placeholder="Search origin city or address (e.g., Chicago)"
            selectedLocation={origin}
            onSelect={(loc) => {
              setOrigin(loc);
              if (errors.origin) {
                setErrors((prev) => ({ ...prev, origin: undefined }));
              }
            }}
            error={errors.origin}
          />

          <LocationAutocomplete
            id="destination-location"
            label="Destination"
            placeholder="Search destination city or address (e.g., Indianapolis)"
            selectedLocation={destination}
            onSelect={(loc) => {
              setDestination(loc);
              if (errors.destination) {
                setErrors((prev) => ({ ...prev, destination: undefined }));
              }
            }}
            error={errors.destination}
          />
        </div>

        <div className="grid grid-cols-1 gap-5 md:grid-cols-3">
          <div>
            <label htmlFor="cargo-weight-lb" className="block text-sm font-medium text-slate-800">
              Cargo Weight (lb) <span className="text-red-600" aria-hidden="true">*</span>
            </label>
            <div className="relative mt-1.5">
              <input
                id="cargo-weight-lb"
                type="number"
                inputMode="decimal"
                min="0"
                step="any"
                required
                value={cargoWeightInput}
                onChange={(e) => {
                  setCargoWeightInput(e.target.value);
                  if (errors.cargoWeight) {
                    setErrors((prev) => ({ ...prev, cargoWeight: undefined }));
                  }
                }}
                placeholder="e.g., 35000"
                aria-invalid={Boolean(errors.cargoWeight)}
                aria-describedby={errors.cargoWeight ? 'cargo-weight-error' : 'cargo-weight-hint'}
                className={`block w-full rounded-lg border bg-white py-2.5 pl-3.5 pr-12 text-sm text-slate-900 placeholder:text-slate-400 ${
                  errors.cargoWeight ? 'border-red-500' : 'border-slate-300 focus:border-blue-600'
                }`}
              />
              <span className="pointer-events-none absolute inset-y-0 right-3 flex items-center text-xs font-semibold text-slate-500">
                lb
              </span>
            </div>
            <p id="cargo-weight-hint" className="mt-1 text-xs text-slate-500">
              Stricter wind rules apply above 30,000 lb and 40,000 lb.
            </p>
            {errors.cargoWeight && (
              <p id="cargo-weight-error" role="alert" className="mt-1 text-xs font-medium text-red-700">
                {errors.cargoWeight}
              </p>
            )}
          </div>

          <div>
            <fieldset>
              <legend className="block text-sm font-medium text-slate-800">
                Checkpoint Interval
              </legend>
              <div className="mt-1.5 grid grid-cols-3 gap-2">
                {INTERVAL_OPTIONS.map((interval) => {
                  const selected = checkpointInterval === interval;
                  return (
                    <label
                      key={interval}
                      className={`flex cursor-pointer items-center justify-center rounded-lg border px-3 py-2.5 text-sm font-medium transition ${
                        selected
                          ? 'border-blue-700 bg-blue-50 text-blue-900 ring-1 ring-blue-700'
                          : 'border-slate-300 bg-white text-slate-700 hover:bg-slate-50'
                      }`}
                    >
                      <input
                        type="radio"
                        name="checkpoint_interval_miles"
                        value={interval}
                        checked={selected}
                        onChange={() => setCheckpointInterval(interval)}
                        className="sr-only"
                      />
                      <span>{interval} mi</span>
                    </label>
                  );
                })}
              </div>
              <p className="mt-1 text-xs text-slate-500">
                Spacing between weather &amp; risk checkpoints along each route.
              </p>
            </fieldset>
          </div>

          <div>
            <label htmlFor="departure-datetime" className="block text-sm font-medium text-slate-800">
              Departure Date &amp; Time <span className="text-red-600" aria-hidden="true">*</span>
            </label>
            <input
              id="departure-datetime"
              type="datetime-local"
              required
              value={departureInput}
              onChange={(e) => {
                setDepartureInput(e.target.value);
                if (errors.departureTime) {
                  setErrors((prev) => ({ ...prev, departureTime: undefined }));
                }
              }}
              aria-invalid={Boolean(errors.departureTime)}
              aria-describedby={errors.departureTime ? 'departure-error' : 'departure-hint'}
              className={`mt-1.5 block w-full rounded-lg border bg-white px-3.5 py-2.5 text-sm text-slate-900 ${
                errors.departureTime ? 'border-red-500' : 'border-slate-300 focus:border-blue-600'
              }`}
            />
            <p id="departure-hint" className="mt-1 text-xs text-slate-500">
              Local timezone: <span className="font-medium text-slate-700">{localTimezoneName} ({localOffsetLabel})</span>.
              OpenRouteService uses baseline duration estimates (not traffic-aware) to compute checkpoint ETAs.
            </p>
            {errors.departureTime && (
              <p id="departure-error" role="alert" className="mt-1 text-xs font-medium text-red-700">
                {errors.departureTime}
              </p>
            )}
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-4">
          <p className="text-xs text-slate-500">
            Routes are generated via OpenRouteService HGV profiles and checked against Open-Meteo hourly forecasts.
          </p>

          <button
            type="submit"
            disabled={isLoading}
            className="inline-flex min-h-[42px] items-center justify-center gap-2 rounded-lg bg-slate-900 px-5 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:bg-slate-400"
          >
            {isLoading && (
              <span
                className="h-4 w-4 animate-spin rounded-full border-2 border-white border-t-transparent"
                aria-hidden="true"
              />
            )}
            <span>{isLoading ? 'Evaluating Safe Routes…' : 'Find Safe Routes'}</span>
          </button>
        </div>
      </form>
    </section>
  );
}
