import { describe, expect, it } from 'vitest';
import {
  formatDurationMinutes,
  formatMiles,
  formatWeatherValue,
  getLocalUtcOffsetLabel,
  localInputToOffsetIso,
  toDateTimeLocalInputValue,
} from './formatters';

describe('formatters utilities', () => {
  it('converts local datetime input into an explicit timezone-offset ISO 8601 string', () => {
    const iso = localInputToOffsetIso('2026-12-10T08:30');
    expect(iso).not.toBeNull();
    expect(iso).toMatch(/^2026-12-10T08:30:00[+-]\d{2}:\d{2}$/);
    expect(localInputToOffsetIso('')).toBeNull();
    expect(localInputToOffsetIso('2026-02-31T08:00')).toBeNull();
  });

  it('formats local UTC offset labels and round-trips Date objects', () => {
    const sample = new Date(2026, 11, 10, 8, 15, 0);
    expect(toDateTimeLocalInputValue(sample)).toBe('2026-12-10T08:15');
    expect(getLocalUtcOffsetLabel(sample)).toMatch(/^UTC[+-]\d{2}:\d{2}$/);
  });

  it('formats mileage, duration, and missing weather values without coercing null to zero', () => {
    expect(formatMiles(25)).toBe('25.0 mi');
    expect(formatMiles(12.345, 2)).toBe('12.35 mi');
    expect(formatDurationMinutes(45)).toBe('45 min');
    expect(formatDurationMinutes(125)).toBe('2h 5m');
    expect(formatWeatherValue(null, 'mph')).toBe('Unavailable');
    expect(formatWeatherValue(Number.NaN, 'in/hr')).toBe('Unavailable');
    expect(formatWeatherValue(0, 'in/hr', 2)).toBe('0.00 in/hr');
  });
});
