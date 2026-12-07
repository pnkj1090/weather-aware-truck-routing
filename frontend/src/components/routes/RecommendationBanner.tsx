import { RiskSummary } from './RiskSummary';
import type { AnalyzedRoute, RouteRecommendation } from '../../types/api';
import { formatDurationMinutes, formatMiles } from '../../utils/formatters';

interface RecommendationBannerProps {
  recommendation: RouteRecommendation;
  routes: AnalyzedRoute[];
  warnings: string[];
}

export function RecommendationBanner({
  recommendation,
  routes,
  warnings,
}: RecommendationBannerProps) {
  const recommendedRoute = recommendation.recommended_route_id
    ? routes.find((r) => r.route_id === recommendation.recommended_route_id) ?? null
    : null;

  const hasAnyIncompleteWeather = routes.some((r) => r.risk_summary.has_incomplete_weather);

  return (
    <div className="space-y-4">
      {recommendedRoute ? (
        <section
          aria-labelledby="recommendation-heading"
          className="rounded-xl border border-emerald-300 bg-white p-5 shadow-sm sm:p-6"
        >
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div className="space-y-1.5">
              <div className="inline-flex items-center gap-2 rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1 text-xs font-semibold text-emerald-800">
                <span>Recommended Safe Route</span>
              </div>
              <h2
                id="recommendation-heading"
                className="text-xl font-bold tracking-tight text-slate-900"
              >
                {recommendedRoute.route_name}
              </h2>
              <p className="max-w-3xl text-sm leading-relaxed text-slate-700">
                {recommendation.explanation}
              </p>
            </div>

            <div className="grid grid-cols-3 gap-3 text-right sm:gap-5">
              <div>
                <p className="text-xs font-medium uppercase tracking-wider text-slate-500">
                  Distance
                </p>
                <p className="mt-0.5 text-base font-bold text-slate-900">
                  {formatMiles(recommendedRoute.risk_summary.total_distance_miles)}
                </p>
              </div>
              <div>
                <p className="text-xs font-medium uppercase tracking-wider text-slate-500">
                  Est. Duration
                </p>
                <p className="mt-0.5 text-base font-bold text-slate-900">
                  {formatDurationMinutes(recommendedRoute.risk_summary.total_duration_minutes)}
                </p>
              </div>
              <div>
                <p className="text-xs font-medium uppercase tracking-wider text-slate-500">
                  Avg Risk Score
                </p>
                <p className="mt-0.5 text-base font-bold text-slate-900">
                  {recommendedRoute.risk_summary.average_risk_score !== null
                    ? recommendedRoute.risk_summary.average_risk_score.toFixed(2)
                    : 'Unavailable'}
                </p>
              </div>
            </div>
          </div>

          <div className="mt-5 border-t border-slate-100 pt-4">
            <RiskSummary summary={recommendedRoute.risk_summary} />
          </div>
        </section>
      ) : (
        <section
          role="alert"
          aria-labelledby="no-recommendation-heading"
          className="rounded-xl border border-red-300 bg-red-50/70 p-5 shadow-sm sm:p-6"
        >
          <div className="flex items-start gap-3">
            <div
              className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-red-100 text-red-700"
              aria-hidden="true"
            >
              !
            </div>
            <div className="space-y-2">
              <h2
                id="no-recommendation-heading"
                className="text-lg font-bold text-red-900"
              >
                No Safe Route Can Be Recommended
              </h2>
              <p className="text-sm leading-relaxed text-red-800">
                {recommendation.explanation}
              </p>
              {hasAnyIncompleteWeather && (
                <p className="text-xs font-medium text-red-900">
                  One or more routes have incomplete weather forecasts; incomplete routes are
                  marked ineligible and are never treated as Low risk.
                </p>
              )}
              <p className="text-xs text-red-700">
                You can still inspect each route and its checkpoint details below.
              </p>
            </div>
          </div>
        </section>
      )}

      {warnings.length > 0 && (
        <div
          role="status"
          className="rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-900"
        >
          <p className="font-semibold">Route &amp; Weather Notices</p>
          <ul className="mt-1 list-disc space-y-0.5 pl-5 text-xs">
            {warnings.map((warning, idx) => (
              <li key={idx}>{warning}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
