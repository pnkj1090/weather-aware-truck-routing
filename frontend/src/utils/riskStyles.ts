import type { RecommendationStatus, RiskLevel } from '../types/api';

export interface RiskBadgeStyle {
  label: string;
  badgeClass: string;
  dotClass: string;
  barClass: string;
}

export const RISK_STYLES: Record<RiskLevel, RiskBadgeStyle> = {
  Low: {
    label: 'Low Risk',
    badgeClass: 'border-emerald-200 bg-emerald-50 text-emerald-800',
    dotClass: 'bg-emerald-600',
    barClass: 'bg-emerald-500',
  },
  Moderate: {
    label: 'Moderate Risk',
    badgeClass: 'border-amber-200 bg-amber-50 text-amber-900',
    dotClass: 'bg-amber-500',
    barClass: 'bg-amber-400',
  },
  High: {
    label: 'High Risk',
    badgeClass: 'border-orange-200 bg-orange-50 text-orange-900',
    dotClass: 'bg-orange-500',
    barClass: 'bg-orange-500',
  },
  Severe: {
    label: 'Severe Risk',
    badgeClass: 'border-red-300 bg-red-50 text-red-900',
    dotClass: 'bg-red-600',
    barClass: 'bg-red-500',
  },
  'No Travel': {
    label: 'No Travel',
    badgeClass: 'border-red-500 bg-red-700 text-white font-semibold',
    dotClass: 'bg-white',
    barClass: 'bg-red-700',
  },
  DATA_UNAVAILABLE: {
    label: 'DATA_UNAVAILABLE',
    badgeClass: 'border-slate-300 bg-slate-100 text-slate-700',
    dotClass: 'bg-slate-500',
    barClass: 'bg-slate-400',
  },
};

export const RECOMMENDATION_STATUS_STYLES: Record<
  RecommendationStatus,
  { label: string; className: string }
> = {
  recommended: {
    label: 'Recommended',
    className: 'border-emerald-300 bg-emerald-50 text-emerald-800',
  },
  alternative: {
    label: 'Eligible Alternative',
    className: 'border-blue-200 bg-blue-50 text-blue-800',
  },
  ineligible: {
    label: 'Ineligible',
    className: 'border-red-200 bg-red-50 text-red-800',
  },
};
