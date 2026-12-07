import { RecommendationBanner } from './RecommendationBanner';
import { RouteCard } from './RouteCard';
import type { AnalyzedRoute, RouteGenerationResponse } from '../../types/api';

interface RouteResultsProps {
  response: RouteGenerationResponse;
  orderedRoutes: AnalyzedRoute[];
  selectedRouteId: string | null;
  onSelectRoute: (routeId: string) => void;
}

export function RouteResults({
  response,
  orderedRoutes,
  selectedRouteId,
  onSelectRoute,
}: RouteResultsProps) {
  return (
    <section id="route-analysis" aria-labelledby="route-comparison-heading" className="space-y-6">
      <RecommendationBanner
        recommendation={response.recommendation}
        routes={orderedRoutes}
        warnings={response.warnings}
      />

      <div className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 id="route-comparison-heading" className="text-lg font-bold text-slate-900">
              Route Comparison ({response.route_count})
            </h2>
            <p className="text-xs text-slate-600">
              Ordered by safety eligibility, fewest Severe miles, fewest High miles, lowest average
              risk score, and shortest duration · Cargo: {response.cargo_weight_lb.toLocaleString()} lb ·
              Interval: {response.checkpoint_interval_miles} mi
            </p>
          </div>
        </div>

        <div className="space-y-4">
          {orderedRoutes.map((route) => (
            <RouteCard
              key={route.route_id}
              route={route}
              isSelected={route.route_id === selectedRouteId}
              onSelect={onSelectRoute}
            />
          ))}
        </div>
      </div>
    </section>
  );
}
