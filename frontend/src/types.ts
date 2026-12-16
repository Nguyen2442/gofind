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
