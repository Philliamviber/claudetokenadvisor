import axios from 'axios';

const api = axios.create({
  baseURL: 'http://localhost:8000',
  timeout: 30000,
});

export default api;

// ── Types ──────────────────────────────────────────────────────────────────

export interface Window5h {
  window_id: string;
  start_time: string;
  end_time: string;
  total_input_tokens: number;
  total_output_tokens: number;
  total_cache_read_tokens: number;
  total_cache_write_5m_tokens: number;
  total_cache_write_1h_tokens: number;
  notional_cost: number | null;
  prompt_count: number;
}

export interface CCSession {
  session_id: string;
  file_path: string;
  cwd: string | null;
  git_branch: string | null;
  start_time: string | null;
  end_time: string | null;
  event_count: number;
  total_input_tokens: number;
  total_output_tokens: number;
  total_cache_read_tokens: number;
  notional_cost: number | null;
}

export interface Prompt {
  prompt_uuid: string;
  session_id: string;
  window_id: string | null;
  timestamp: string;
  model: string | null;
  total_input_tokens: number;
  total_output_tokens: number;
  total_cache_read_tokens: number;
  total_cache_write_5m_tokens: number;
  total_cache_write_1h_tokens: number;
  subagent_input_tokens: number;
  subagent_output_tokens: number;
  notional_cost: number | null;
  user_text: string | null;
  review_score?: number | null;
}

export interface FanoutSubagent {
  sub_session_id: string;
  file_path: string;
  label: string;
  input_tokens: number;
  output_tokens: number;
  notional_cost: number;
  turn_count: number;
  cost_pct: number;
}

export interface FanoutTreeNode {
  id: string;
  label: string;
  notional_cost: number;
  parent_only_cost?: number;
  input_tokens?: number;
  output_tokens?: number;
  turn_count?: number;
  cost_pct?: number;
  children?: FanoutTreeNode[];
}

export interface FanoutWarning {
  level: 'medium' | 'high';
  message: string;
}

export interface PromptFanout {
  prompt_uuid: string;
  has_subagents: boolean;
  fanout_count: number;
  total_cost: number;
  parent_only_cost: number;
  subagent_total_cost: number;
  multiplier: number | null;
  per_subagent: FanoutSubagent[];
  tree: FanoutTreeNode;
  warnings: FanoutWarning[];
}

export interface Review {
  score: number;
  verdict: string;
  cost_efficiency: string;
  issues: string[];
  rewrite_suggestions: string[];
  claude_code_tips: string[];
  syntax_hints: string[];
  model_used?: string;
  created_at?: string;
}

export interface PromptDetail {
  prompt: Prompt;
  turns: Turn[];
  cost_breakdown: CostBreakdown;
  review: Review | null;
}

export interface Turn {
  uuid: string;
  timestamp: string;
  model: string | null;
  is_sidechain: number;
  input_tokens: number;
  output_tokens: number;
  cache_read_input_tokens: number;
  cache_write_5m_tokens: number;
  cache_write_1h_tokens: number;
  notional_cost: number | null;
}

export interface CostBreakdown {
  model: string | null;
  model_known: boolean;
  rates: Record<string, number>;
  components: Record<string, { tokens: number; rate_per_1m: number | null; cost: number | null }>;
  total_notional_cost: number | null;
  note: string;
}

export interface CurrentUsage {
  active_window: Window5h | null;
  active_window_pct: number | null;
  reset_in_seconds: number | null;
  cap_5h_tokens: number | null;
  caps_known: boolean;
  tier: string | null;
  tier_label: string | null;
  weekly_per_model: WeeklyModelUsage[];
}

export interface WeeklyModelUsage {
  model: string;
  total_tokens: number;
  total_cost: number | null;
  weekly_cap: number | null;
  pct_of_weekly_cap: number | null;
}

export interface StatsData {
  tokens_over_time: Array<{
    timestamp: string;
    model: string | null;
    total_input_tokens: number;
    total_output_tokens: number;
    total_cache_read_tokens: number;
    total_cache_write_tokens: number;
    notional_cost: number | null;
  }>;
  cost_per_prompt: Array<{
    prompt_uuid: string;
    timestamp: string;
    model: string | null;
    notional_cost: number | null;
    total_tokens: number;
  }>;
  token_split: {
    total_input: number | null;
    total_output: number | null;
    total_cache_read: number | null;
    total_cache_write: number | null;
  };
}

export interface AppSettings {
  claude_data_dir: string;
  plan_tier: string;
  cap_5h_tokens: number | null;
  cap_weekly_tokens: number | null;
  has_api_key: boolean;
  pricing: Record<string, Record<string, number>>;
  known_tiers: string[];
  detected_tier: string | null;
  review_models: Record<string, string>;
}

// ── API helpers ────────────────────────────────────────────────────────────

export const getWindows = () => api.get<{ windows: Window5h[] }>('/windows').then(r => r.data.windows);
export const getSessions = () => api.get<{ sessions: CCSession[] }>('/sessions').then(r => r.data.sessions);
export const getPrompts = (params?: { window_id?: string; session_id?: string }) =>
  api.get<{ prompts: Prompt[] }>('/prompts', { params }).then(r => r.data.prompts);
export const getPrompt = (id: string) => api.get<PromptDetail>(`/prompts/${id}`).then(r => r.data);
export const reviewPrompt = (id: string, model = 'claude-sonnet-4-6') =>
  api.post<{ review: Review }>(`/prompts/${id}/review`, null, { params: { model } }).then(r => r.data.review);
export const getStats = (window_id?: string) =>
  api.get<StatsData>('/stats', { params: window_id ? { window_id } : {} }).then(r => r.data);
export const getCurrentUsage = () => api.get<CurrentUsage>('/usage/current').then(r => r.data);
export const getSettings = () => api.get<AppSettings>('/settings').then(r => r.data);
export const updateSettings = (data: Partial<AppSettings> & { anthropic_api_key?: string }) =>
  api.put<AppSettings>('/settings', data).then(r => r.data);
export const triggerIngest = () => api.post('/ingest').then(r => r.data);
export const getPromptFanout = (id: string) =>
  api.get<PromptFanout>(`/prompts/${id}/fanout`).then(r => r.data);
