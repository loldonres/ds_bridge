export interface TokenOut {
  id: string;
  name: string;
  token_prefix: string;
  is_active: boolean;
  rpm_limit: number;
  rpd_limit: number;
  allowed_models: string[] | null;
  expires_at: string | null;
  last_used_at: string | null;
  total_requests: number;
  created_at: string;
}

export interface TokenCreated extends TokenOut {
  token: string;
}

export interface SessionOut {
  id: string;
  slug: string;
  display_name: string;
  status: string;
  status_reason: string | null;
  is_enabled: boolean;
  cooldown_seconds: number;
  cooldown_until: string | null;
  total_requests: number;
  consecutive_errors: number;
  last_health_check_at: string | null;
  has_storage_state: boolean;
  worker_running: boolean;
  last_chat_url: string | null;
  created_at: string;
}

export interface SessionListResponse {
  items: SessionOut[];
  queue_size: number;
  max_queue_size: number;
}

export interface SessionActionResponse {
  ok: boolean;
  session: SessionOut | null;
  detail: string | null;
}

export interface LogOut {
  id: string;
  token_id: string | null;
  session_id: string | null;
  session_slug: string | null;
  requested_model: string;
  mode: string;
  conversation_id: string | null;
  is_stream: boolean;
  capture_source: string | null;
  status_code: number;
  error_type: string | null;
  error_message: string | null;
  queue_wait_ms: number;
  ttft_ms: number | null;
  latency_ms: number;
  prompt_chars: number;
  completion_chars: number;
  estimated_tokens: number;
  created_at: string;
}

export interface LogsPage {
  items: LogOut[];
  total: number;
  limit: number;
  offset: number;
}

export interface EventOut {
  id: string;
  session_id: string | null;
  level: string;
  event_type: string;
  message: string;
  created_at: string;
}

export interface MetricsSummary {
  range: string;
  total_requests: number;
  success_rate: number;
  avg_ttft_ms: number | null;
  avg_latency_ms: number;
  avg_queue_wait_ms: number;
  errors: number;
  modes: Record<string, number>;
}

export interface TimeseriesPoint {
  ts: string;
  requests: number;
  errors: number;
  avg_ttft_ms: number | null;
  avg_latency_ms: number | null;
  avg_queue_wait_ms: number | null;
}

export interface TimeseriesResponse {
  range: string;
  bucket_seconds: number;
  points: TimeseriesPoint[];
}

export interface SelectorsResponse {
  yaml: string;
  version: number | null;
  path: string;
  updated_at: number;
}

export interface ModelObject {
  id: string;
  object: string;
  created: number;
  owned_by: string;
}
