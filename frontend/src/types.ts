export interface OwnerSummary {
  owner_id: string;
  name: string;
  listings_count: number;
}

export interface LLMStatus {
  base_url: string;
  model: string;
  secondary_model?: string | null;
  has_key: boolean;
  key_masked: string | null;
  mode: "live" | "mock";
  provider_host: string;
  credential_source?: "none" | "env" | "ui";
  presets?: ProviderPreset[];
}

export interface ProviderPreset {
  id: string;
  label: string;
  base_url: string;
  default_model: string;
  key_prefix_hint: string;
  note: string;
}

export interface HealthState {
  status: string;
  now_vn: string;
  clock_overridden: boolean;
  llm: LLMStatus;
  listings_count: number;
  active_task_id: string;
  task_totals: {
    calls: number;
    input_tokens: number;
    cached_input_tokens: number;
    output_tokens: number;
    total_tokens: number;
  };
  viewer: {
    role: "guest" | "renter" | "owner";
    user_id: string | null;
  };
  owners: OwnerSummary[];
}

export interface ListingDTO {
  id: string;
  title: string;
  area: string;
  address_hint: string;
  lat: number;
  lng: number;
  price_vnd: number;
  price_updated_at: string;
  stale_price: boolean;
  bedrooms: number;
  size_m2: number;
  pet_policy: string;
  pet_hint?: string | null;
  description: string;
  contact: { owner_id: string; name: string; phone: string };
  viewing_slots: string[];
  posted_at: string;
  status: string;
  is_canonical: boolean;
  duplicate_count: number;
  duplicate_ids: string[];
  injection_suspected: boolean;
  score?: number;
  distance_km_est?: number | null;
  distance_note?: string | null;
  rank_reasons?: string[];
}

export interface QuickReplyOption {
  label: string;
  quick_reply: Record<string, unknown>;
}

export interface QuestionObj {
  text: string;
  ambiguity_type: string;
  field: string;
  options: QuickReplyOption[];
}

export interface AssumptionChip {
  id: string;
  field: string;
  text: string;
  editable?: boolean;
  edit_options?: QuickReplyOption[];
}

export interface PendingActionCard {
  action_id: string;
  action_type: "book_viewing" | "send_owner_message";
  risk_tier: string;
  status: string;
  params: Record<string, any>;
  params_hash: string;
  confirmation_token: string;
  expires_at: string;
  supersedes_action_id?: string | null;
  linked_action_id?: string | null;
  editable_slots?: string[];
  confirmed_result?: Record<string, any>;
  audit_id?: string;
  revised_notice?: string;
}

export interface CompareTable {
  place_name: string | null;
  unresolved_place?: string | null;
  distance_note: string;
  rows: Array<{
    rank: number;
    id: string;
    title: string;
    area: string;
    price_vnd: number;
    bedrooms: number;
    size_m2: number;
    pet_policy: string;
    distance_km_est: number | null;
    stale_price: boolean;
    score?: number;
    duplicate_count: number;
  }>;
}

export interface ChatTurnResponse {
  session_id: string;
  turn: number;
  task_id: string;
  fastpath_used: boolean;
  assistant_text: string;
  listings: ListingDTO[];
  compare_table: CompareTable | null;
  question: QuestionObj | null;
  assumptions: AssumptionChip[];
  draft_preview: { listing_id: string; owner_name: string; text: string } | null;
  pending_actions: PendingActionCard[];
  plan: PlanView | null;
  turn_tokens: {
    calls: number;
    input_tokens: number;
    cached_input_tokens: number;
    output_tokens: number;
    total_tokens: number;
  };
}

export interface PlanView {
  plan_id: string;
  task_id: string;
  session_id: string;
  brief_version: number;
  status: string;
  duration_ms: number;
  tokens_used: number;
  token_budget: number;
  replan_log: Array<{ trigger: string; action: string }>;
  plan: Record<string, any>;
  subtasks: Array<{
    id: string;
    status: string;
    tokens_used: number;
    token_budget: number;
    output: any;
    error_text?: string | null;
  }>;
  created_at: string;
}

export interface HistoryUserSummary {
  user_id: string;
  brief_compact: string;
  brief_version: number;
  confirmed_count: number;
  inferred_count: number;
  stale_count: number;
  conflicts_count: number;
  seen_count: number;
  shortlist_count: number;
  contacted_count: number;
  sessions_count: number;
  bookings_count: number;
  outbox_count: number;
  last_search_at: string | null;
  updated_at: string | null;
}

export interface HistoryScenario {
  id: string;
  code: string;
  title: string;
  category: string;
  target_user_id: string;
  summary: string;
  what_it_tests: string[];
}

export interface HistorySessionSummary {
  session_id: string;
  user_id: string;
  turn_count: number;
  stage: string;
  focus_listing_id: string | null;
  last_results: string[];
  message_count: number;
  first_user_text: string | null;
  last_message_role: string | null;
  last_message_text: string | null;
  created_at: string;
  updated_at: string;
}

export interface HistorySessionMessage {
  id: string;
  session_id: string;
  turn: number;
  role: "user" | "assistant" | "system";
  text: string;
  payload: Record<string, any>;
  created_at: string;
}

export interface HistoryOverview {
  user_id: string;
  viewer: { role: "guest" | "renter" | "owner"; user_id: string | null };
  field_labels: Record<string, string>;
  memory: {
    brief: any;
    compact: string;
    shortlist: string[];
    seen_listing_ids: string[];
    contacted_ids: string[];
    last_search_at: string | null;
    shortlist_listings: ListingDTO[];
    seen_listings: ListingDTO[];
    contacted_listings: ListingDTO[];
  };
  sessions: HistorySessionSummary[];
  bookings: Array<{
    id: string;
    listing_id: string;
    listing_title: string;
    listing_area: string;
    price_vnd: number | null;
    slot: string;
    renter_id: string;
    action_id: string;
    created_at: string;
  }>;
  outbox: Array<{
    id: string;
    listing_id: string;
    listing_title: string;
    owner_id: string;
    owner_name: string;
    renter_id: string;
    message_text: string;
    action_id: string;
    sent_at: string;
  }>;
  brief_history: Array<{
    field: string;
    old: any;
    new: any;
    at: string;
    by: string;
    turn_id?: string | null;
  }>;
  stats: {
    sessions_count: number;
    total_turns: number;
    seen_count: number;
    shortlist_count: number;
    contacted_count: number;
    bookings_count: number;
    outbox_count: number;
    brief_version: number;
    confirmed_count: number;
    inferred_count: number;
    stale_count: number;
    conflicts_count: number;
  };
}

export interface ActiveScenarioGuide {
  code: string;
  title: string;
  userId: string;
  note: string;
  prompts: Array<{ label: string; text: string }>;
}

export interface CostProfile {
  rent_vnd: number;
  electricity_rate_kwh: number;
  electricity_is_state_rate: boolean;
  electricity_source: string;
  water_mode: "per_person" | "per_m3";
  water_rate: number;
  water_source: string;
  management_fee_vnd: number;
  management_source: string;
  moto_parking_vnd: number;
  moto_source: string;
  car_parking_vnd: number;
  car_source: string;
  deposit_months: number;
  deposit_label: string;
  baseline_extras_vnd: number;
  estimated_total_vnd: number;
  move_in_cash_vnd: number;
  disclosed_items_count: number;
}

export interface MarketBenchmark {
  scope_label: string;
  peer_count: number;
  min_vnd: number;
  median_vnd: number;
  max_vnd: number;
  price_per_m2: number;
  median_price_per_m2: number;
  diff_vs_median_pct: number;
  position_pct: number;
  level: "good" | "fair" | "high" | "warn";
  verdict: string;
}

export interface TrustPassport {
  score: number;
  tier: "high" | "medium" | "low";
  label: string;
  checks: Array<{ passed: boolean; label: string; detail: string }>;
}

export interface PropertyInsights {
  viewer: { role: string; user_id: string | null };
  listing: ListingDTO;
  cost_profile: CostProfile;
  market_benchmark: MarketBenchmark;
  trust_passport: TrustPassport;
  nearest_places: Array<{ id: string; name: string; distance_km_est: number }>;
  available_slots: string[];
  in_shortlist: boolean;
  is_contacted: boolean;
}

export interface SideBySideComparison {
  commute_place_name: string | null;
  items: Array<{
    listing: ListingDTO;
    cost_profile: CostProfile;
    market_benchmark: MarketBenchmark;
    trust_passport: TrustPassport;
    commute_distance_km_est: number | null;
    nearest_places: Array<{ id: string; name: string; distance_km_est: number }>;
  }>;
  best: {
    lowest_rent: string | null;
    lowest_total_cost: string | null;
    lowest_price_per_m2: string | null;
    largest_size: string | null;
    highest_trust: string | null;
    closest_commute: string | null;
  };
  verdicts: Array<{
    badge: string;
    listing_id: string;
    title: string;
    reason: string;
  }>;
}
