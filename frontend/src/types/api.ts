export type RiskLevel =
  | 'Low'
  | 'Moderate'
  | 'High'
  | 'Severe'
  | 'No Travel'
  | 'DATA_UNAVAILABLE';

export type CheckpointIntervalMiles = 10 | 25 | 50;
export type RoutingPreference = 'fastest' | 'shortest' | 'recommended';
export type RecommendationStatus = 'recommended' | 'alternative' | 'ineligible';
export type EtaMethod = 'step_interpolated' | 'proportional_distance_fallback';

export interface LocationSuggestion {
  location_id: string;
  label: string;
  latitude: number;
  longitude: number;
  layer: string;
  address: Record<string, string>;
}

export interface LocationAutocompleteResponse {
  status: 'success';
  count: number;
  suggestions: LocationSuggestion[];
}

export interface WaypointInput {
  latitude: number;
  longitude: number;
  label?: string | null;
}

export interface RouteGenerationRequest {
  origin: WaypointInput;
  destination: WaypointInput;
  departure_time: string;
  checkpoint_interval_miles: CheckpointIntervalMiles;
  cargo_weight_lb: number;
}

export interface WeatherObservation {
  forecast_timestamp_utc: string;
  wind_speed_mph: number | null;
  rain_in_hr: number | null;
  snowfall_in_hr: number | null;
  missing_fields: string[];
  is_complete: boolean;
}

export interface CheckpointRiskAssessment {
  risk_level: RiskLevel;
  risk_score: number | null;
  wind_classification: RiskLevel;
  rain_classification: RiskLevel;
  snow_classification: RiskLevel;
  base_wind_classification: RiskLevel;
  applied_overrides: string[];
  explanations: string[];
  missing_fields: string[];
  is_weather_complete: boolean;
  is_eligible: boolean;
}

export interface RouteCheckpoint {
  checkpoint_id: string;
  sequence_number: number;
  latitude: number;
  longitude: number;
  distance_from_origin_miles: number;
  segment_distance_miles: number;
  cumulative_duration_seconds: number;
  estimated_arrival_time: string;
  eta_method: EtaMethod;
  weather_at_eta: WeatherObservation;
  risk_assessment: CheckpointRiskAssessment;
}

export interface RouteSegmentSummary {
  segment_index: number;
  distance_meters: number;
  distance_miles: number;
  duration_seconds: number;
  duration_minutes: number;
  step_count: number;
}

export interface RouteInstruction {
  instruction: string;
  distance_meters: number;
  duration_seconds: number;
  name: string;
  step_type: number | null;
  way_points: number[];
}

export interface GeoJsonLineString {
  type: 'LineString';
  coordinates: number[][];
}

export interface RouteRiskSummary {
  total_distance_miles: number;
  low_risk_miles: number;
  moderate_risk_miles: number;
  high_risk_miles: number;
  severe_risk_miles: number;
  no_travel_miles: number;
  data_unavailable_miles: number;
  incomplete_weather_miles: number;
  average_risk_score: number | null;
  total_duration_minutes: number;
  has_incomplete_weather: boolean;
  is_eligible: boolean;
  ineligibility_reasons: string[];
}

export interface AnalyzedRoute {
  route_id: string;
  route_name: string;
  routing_preference: RoutingPreference;
  total_distance_meters: number;
  total_distance_miles: number;
  total_duration_seconds: number;
  total_duration_minutes: number;
  geometry: GeoJsonLineString;
  coordinates: number[][];
  segments: RouteSegmentSummary[];
  instructions: RouteInstruction[];
  departure_time: string;
  is_traffic_aware: boolean;
  checkpoints: RouteCheckpoint[];
  risk_summary: RouteRiskSummary;
  recommendation_status: RecommendationStatus;
  recommendation_rank: number | null;
}

export interface IneligibleRouteInfo {
  route_id: string;
  route_name: string;
  reasons: string[];
}

export interface RouteRecommendation {
  recommended_route_id: string | null;
  ordered_route_ids: string[];
  ineligible_routes: IneligibleRouteInfo[];
  explanation: string;
}

export interface SliderCheckpointObservation {
  route_id: string;
  checkpoint_id: string;
  latitude: number;
  longitude: number;
  wind_speed_mph: number | null;
  rain_in_hr: number | null;
  snowfall_in_hr: number | null;
  missing_fields: string[];
}

export interface ForecastSliderFrame {
  offset_hours: number;
  timestamp_utc: string;
  observations: SliderCheckpointObservation[];
}

export interface ForecastSlider {
  departure_time: string;
  start_offset_hours: number;
  end_offset_hours: number;
  step_hours: number;
  frames: ForecastSliderFrame[];
}

export interface WeatherAttribution {
  provider: string;
  attribution: string;
  attribution_url: string;
}

export interface RouteGenerationResponse {
  status: 'success';
  route_count: number;
  routes: AnalyzedRoute[];
  warnings: string[];
  checkpoint_interval_miles: CheckpointIntervalMiles;
  cargo_weight_lb: number;
  recommendation: RouteRecommendation;
  forecast_slider: ForecastSlider;
  weather_attribution: WeatherAttribution;
}

export interface BackendErrorPayload {
  status?: 'error';
  error_code?: string;
  detail?: string | Record<string, unknown>;
  request_id?: string | null;
}
