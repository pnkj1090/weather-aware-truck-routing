import type { ConnectionState } from '../types/health';

interface StatusBadgeProps {
  state: ConnectionState;
}

const STATUS_STYLES: Record<
  ConnectionState,
  { label: string; badgeClass: string; dotClass: string }
> = {
  loading: {
    label: 'Checking Backend…',
    badgeClass: 'border-sky-500/40 bg-sky-500/15 text-sky-200',
    dotClass: 'bg-sky-400 animate-pulse',
  },
  connected: {
    label: 'Backend Connected',
    badgeClass: 'border-emerald-500/40 bg-emerald-500/15 text-emerald-200',
    dotClass: 'bg-emerald-400',
  },
  degraded: {
    label: 'Service Degraded',
    badgeClass: 'border-amber-500/40 bg-amber-500/15 text-amber-200',
    dotClass: 'bg-amber-400',
  },
  error: {
    label: 'Connection Failed',
    badgeClass: 'border-rose-500/40 bg-rose-500/15 text-rose-200',
    dotClass: 'bg-rose-400',
  },
};

export function StatusBadge({ state }: StatusBadgeProps) {
  const { label, badgeClass, dotClass } = STATUS_STYLES[state];

  return (
    <span
      className={`inline-flex items-center gap-2 rounded-full border px-3 py-1 text-xs font-medium tracking-wide ${badgeClass}`}
    >
      <span className={`h-2 w-2 rounded-full ${dotClass}`} aria-hidden="true" />
      <span>{label}</span>
    </span>
  );
}
