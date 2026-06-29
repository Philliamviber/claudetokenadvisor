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
  is_lifecycle?: number;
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

export interface InitialPromptShare {
  prompt_notional_cost: number;
  session_notional_cost: number;
  pct_of_session: number | null;
  flag_optimize_loop: boolean;
}

export interface PromptDetail {
  prompt: Prompt;
  turns: Turn[];
  cost_breakdown: CostBreakdown;
  initial_prompt_share: InitialPromptShare;
  review: Review | null;
}

export interface CacheEconomics {
  cache_read_tokens: number;
  cache_write_5m_tokens: number;
  cache_write_1h_tokens: number;
  total_input_tokens: number;
  cache_hit_ratio: number;
  session_count: number;
  fresh_session_count: number;
  fresh_session_overhead_cost: number;
  estimated_cache_write_cost: number;
  note?: string;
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
  lifecycle_count: number;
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

export interface PrRun {
  id: number;
  run_id: string;
  pr_number: number;
  session_id: string | null;
  repo: string | null;
  branch: string | null;
  flag_status: string | null;
  status: string | null;
  review_score: number | null;
  notional_cost: number | null;
  total_tokens: number | null;
  runtime_minutes: number | null;
  loop_count: number | null;
  efficiency_score: number | null;
  is_expensive?: boolean;
  is_inefficient?: boolean;
  session_start_time?: string | null;
  session_end_time?: string | null;
}

export interface OrchestratorRun {
  run_id: string;
  repo: string | null;
  branch: string | null;
  start_time: string | null;
  end_time: string | null;
  pr_count: number | null;
  total_notional_cost: number | null;
  status: string | null;
  source: string | null;
}

export interface RunDetail {
  run: OrchestratorRun;
  pr_runs: PrRun[];
  outcomes: {
    counts: { success: number; redflag: number; blocked: number; unknown: number };
    cost_per_successful_pr: number | null;
    cost_per_failed_pr: number | null;
  };
  cache_economics?: CacheEconomics;
}

export interface EfficiencyRankedPr {
  pr_number: number;
  session_id: string | null;
  efficiency_score: number;
  is_expensive: boolean;
  is_inefficient: boolean;
  notional_cost: number | null;
  total_tokens: number | null;
  runtime_minutes: number | null;
  loop_count: number | null;
  cache_hit_ratio: number | null;
  review_score: number | null;
  flag_status: string | null;
  status: string | null;
  outcome: number;
  rationale: string;
}

export interface RunEfficiency {
  run_id: string;
  ranked: EfficiencyRankedPr[];
  outliers: {
    top_expensive: number[];
    least_efficient: number[];
  };
  note: string;
}

// ── API helpers ────────────────────────────────────────────────────────────

export const getWindows = () => api.get<{ windows: Window5h[] }>('/windows').then(r => r.data.windows);
export const getRuns = () => api.get<{ runs: OrchestratorRun[] }>('/runs').then(r => r.data.runs);
export const getRunDetail = (run_id: string) => api.get<RunDetail>(`/runs/${run_id}`).then(r => r.data);
export const getRunEfficiency = (run_id: string) =>
  api.get<RunEfficiency>(`/runs/${run_id}/efficiency`).then(r => r.data);
export const getSessions = (params?: { include_lifecycle?: boolean }) =>
  api.get<{ sessions: CCSession[] }>('/sessions', { params }).then(r => r.data.sessions);
export const getPrompts = (params?: { window_id?: string; session_id?: string }) =>
  api.get<{ prompts: Prompt[] }>('/prompts', { params }).then(r => r.data.prompts);
export const getPrompt = (id: string) => api.get<PromptDetail>(`/prompts/${id}`).then(r => r.data);
export const reviewPrompt = (id: string, model = 'claude-sonnet-4-6') =>
  api.post<{ review: Review }>(`/prompts/${id}/review`, null, { params: { model } }).then(r => r.data.review);
export const getStats = (params?: { window_id?: string; include_lifecycle?: boolean }) =>
  api.get<StatsData>('/stats', { params: params ?? {} }).then(r => r.data);
export const getCurrentUsage = () => api.get<CurrentUsage>('/usage/current').then(r => r.data);
export const getSettings = () => api.get<AppSettings>('/settings').then(r => r.data);
export const updateSettings = (data: Partial<AppSettings> & { anthropic_api_key?: string }) =>
  api.put<AppSettings>('/settings', data).then(r => r.data);
export const triggerIngest = () => api.post('/ingest').then(r => r.data);
export const getPromptFanout = (id: string) =>
  api.get<PromptFanout>(`/prompts/${id}/fanout`).then(r => r.data);

export interface EncodingScan {
  encoding_warning_count: number;
  locations: Array<{ pos: number; kind: string; preview: string }>;
  ascii_safe_preview: string;
  would_block: boolean;
}

export interface TruncationScan {
  truncation_score: number;
  suspicious_line: string | null;
  blocking_reason: string | null;
  would_block: boolean;
}

export interface PromptSafety {
  prompt_uuid: string;
  encoding: EncodingScan;
  truncation: TruncationScan;
  would_block: boolean;
}

export const getPromptSafety = (id: string) =>
  api.get<PromptSafety>(`/prompts/${id}/safety`).then(r => r.data);

// ── Prompt quality (FR-010) ────────────────────────────────────────────────

export interface PromptQualityChecks {
  has_single_pr_scope: boolean;
  has_acceptance_criteria: boolean;
  has_gate_or_precondition: boolean;
  has_stop_condition: boolean;
  has_loop_budget: boolean;
  has_encoding_artifacts: boolean;
  has_truncation_risk: boolean;
  has_repeated_boilerplate: boolean;
}

export interface PromptQuality {
  prompt_uuid: string;
  checks: PromptQualityChecks;
  score: number;
  suggestions: string[];
}

export interface QualityTrendBucket {
  week: string;
  avg_score: number;
  count: number;
}

export interface QualityTrends {
  trends: QualityTrendBucket[];
}

export const getPromptQuality = (id: string) =>
  api.get<PromptQuality>(`/prompts/${id}/quality`).then(r => r.data);

export const getQualityTrends = () =>
  api.get<QualityTrends>('/quality/trends').then(r => r.data);

// ── Recommendation feed ────────────────────────────────────────────────────

export interface Recommendation {
  id: number;
  severity: 'info' | 'warning' | 'critical';
  type: string;
  message: string;
  reason: string;
  evidence: string; // JSON string
  suggested_action: string;
  estimated_benefit: string | null;
  session_id: string | null;
  created_at: string;
  acknowledged: number;
}

export interface RecommendationFeedResponse {
  feed: Recommendation[];
  count: number;
  window_hours: number;
}

export const getRecommendationFeed = (params?: {
  window_hours?: number;
  session_id?: string;
  include_acknowledged?: boolean;
}) =>
  api
    .get<RecommendationFeedResponse>('/recommendations/feed', { params })
    .then(r => r.data);

export const acknowledgeRecommendation = (id: number) =>
  api.post<{ ok: boolean; id: number; acknowledged: boolean }>(
    `/recommendations/${id}/acknowledge`,
  ).then(r => r.data);

// ── Weekly forecast ────────────────────────────────────────────────────────

export interface WeeklyForecastModel {
  model: string;
  weekly_tokens: number;
  weekly_cap: number | null;
  weekly_pct: number | null;
  rate_per_hour: number;
  projected_total_tokens: number;
  projected_pct: number | null;
  time_to_50pct: string | null;
  time_to_80pct: string | null;
  time_to_90pct: string | null;
  time_to_100pct: string | null;
}

export interface WeeklyForecast {
  caps_known: boolean;
  hours_to_reset: number;
  reset_at: string;
  by_model: WeeklyForecastModel[];
  aggregate: {
    weekly_tokens: number;
    rate_per_hour: number;
    projected_total_tokens: number;
  };
  worst_projected_pct: number | null;
  severity: 'ok' | 'info' | 'warning' | 'critical';
  advice: string;
}

export const getWeeklyForecast = (emit_recommendations = false) =>
  api
    .get<WeeklyForecast>('/forecast/weekly', {
      params: { emit_recommendations },
    })
    .then(r => r.data);

// ── Cost aggregates ────────────────────────────────────────────────────────

export interface CostByTaskRow {
  task_type: string;
  total_cost: number;
  session_count: number;
}

export interface CostByTaskResponse {
  by_task: CostByTaskRow[];
  total_cost: number;
  days: number;
  note: string;
}

export const getCostByTask = (days = 7) =>
  api.get<CostByTaskResponse>('/cost/by-task', { params: { days } }).then(r => r.data);

export interface CostByRepoRow {
  repo_name: string;
  total_cost: number;
  session_count: number;
}

export interface CostByRepoResponse {
  by_repo: CostByRepoRow[];
  total_cost: number;
  days: number;
  note: string;
}

export const getCostByRepo = (days = 7) =>
  api.get<CostByRepoResponse>('/cost/by-repo', { params: { days } }).then(r => r.data);

export interface AgentRankingRow {
  rank: number;
  session_id: string;
  label: string;
  total_cost: number;
  total_tokens: number;
  input_tokens: number;
  output_tokens: number;
  turn_count: number;
  roi: number | null;
}

export interface AgentRankingAggregate {
  total_sessions: number;
  total_cost: number;
  total_tokens: number;
  avg_cost_per_session: number;
}

export interface AgentRankingResponse {
  ranking: AgentRankingRow[];
  aggregate: AgentRankingAggregate;
  days: number;
  note: string;
}

export const getAgentsRanking = (days = 7) =>
  api.get<AgentRankingResponse>('/agents/ranking', { params: { days } }).then(r => r.data);

export const getCacheEconomics = () =>
  api.get<CacheEconomics>('/cache-economics', { params: { emit_recommendations: false } }).then(r => r.data);

// ── Per-run model recommendations (FR-013) ─────────────────────────────────

export interface PrModelRec {
  pr_number: number;
  task_type: string;
  recommended_model: string | null;
  actual_model: string | null;
  has_mismatch: boolean;
  potential_savings_usd: number;
}

export interface RunModelRecsResponse {
  run_id: string;
  per_pr: PrModelRec[];
  potential_savings_usd: number;
  advisory_note: string;
}

export const getRunModelRecs = (run_id: string) =>
  api.get<RunModelRecsResponse>(`/runs/${run_id}/model-recommendations`).then(r => r.data);

// ── Boilerplate dedup advisor (FR-014) ────────────────────────────────────

export interface BoilerplateSection {
  hash: string;
  occurrences: number;
  repeated_token_count: number;
  sample_text: string;
  move_to: string;
  estimated_saving_tokens: number;
  estimated_saving_usd: number;
}

export interface BoilerplateResponse {
  sections: BoilerplateSection[];
  count: number;
  total_estimated_saving_tokens: number;
  total_estimated_saving_usd: number;
  note: string;
}

export const getBoilerplate = (min_occurrences = 2) =>
  api
    .get<BoilerplateResponse>('/advisor/boilerplate', {
      params: { min_occurrences, emit_recommendation: false },
    })
    .then(r => r.data);

// ── Failure reporting (FR-015) ────────────────────────────────────────────

export interface FailureEntry {
  pr_number: number;
  flag_status: string;
  status: string;
  one_line_reason: string;
  recommended_action: string;
  session_id: string | null;
  pr_run_id: number;
}

export interface RunFailuresResponse {
  run_id: string;
  failures: FailureEntry[];
  run_summary: {
    redflag_count: number;
    redflags: number[];
    blocked_count: number;
  };
}

export const getRunFailures = (run_id: string) =>
  api.get<RunFailuresResponse>(`/runs/${run_id}/failures`).then(r => r.data);

// ── API Usage & Cost Estimate (PR13 / issue #1) ───────────────────────────

export interface ApiUsageDay {
  date: string;
  total_cost_usd: number;
  total_tokens: number;
  calls: number;
}

export interface ApiUsageByModel {
  model: string;
  total_cost_usd: number;
  total_tokens: number;
  calls: number;
}

export interface ApiUsageTotals {
  total_cost_usd: number;
  total_tokens: number;
  calls: number;
}

export interface ApiUsageResponse {
  over_time: ApiUsageDay[];
  by_model: ApiUsageByModel[];
  totals: ApiUsageTotals;
  note: string;
}

export interface CostEstimateBasis {
  window_days: number;
  total_tokens: number;
  total_cost_usd: number;
  daily_avg_cost_usd: number;
}

export interface CostEstimateProjection {
  daily_usd: number;
  weekly_usd: number;
  monthly_usd: number;
}

export interface CostEstimateByModel {
  model: string;
  tokens: number;
  cost_usd: number;
}

export interface CostEstimateByWorkspace {
  repo: string;
  tokens: number;
  cost_usd: number;
}

export interface CostEstimateResponse {
  basis: CostEstimateBasis;
  projection: CostEstimateProjection;
  by_model: CostEstimateByModel[];
  by_workspace: CostEstimateByWorkspace[];
  ai_narrative: string | null;
  note: string;
}

export const getApiUsage = () =>
  api.get<ApiUsageResponse>('/api/usage').then(r => r.data);

export const getCostEstimate = (params?: { window_days?: number; review?: boolean }) =>
  api.get<CostEstimateResponse>('/api/cost-estimate', { params }).then(r => r.data);

// ── CSV export ─────────────────────────────────────────────────────────────

export type ExportScope =
  | 'windows'
  | 'sessions'
  | 'prompts'
  | 'cost_by_repo'
  | 'cost_by_branch'
  | 'cost_by_task'
  | 'recommendations'
  | 'risk_history';

export const getExportUrl = (
  scope: ExportScope,
  params?: { window_id?: string; session_id?: string; days?: number },
): string => {
  const p = new URLSearchParams({ scope });
  if (params?.window_id) p.set('window_id', params.window_id);
  if (params?.session_id) p.set('session_id', params.session_id);
  if (params?.days != null) p.set('days', String(params.days));
  return `http://localhost:8000/export.csv?${p.toString()}`;
};

// ── Draft prompt scorer (PR14 / issue #17) ────────────────────────────────

export interface ScoreDraftAiReview {
  score: number;
  verdict: string;
  issues: string[];
  rewrite_suggestions: string[];
  claude_code_tips: string[];
}

export interface ScoreDraftResult {
  deterministic_score: number;
  checks: PromptQualityChecks;
  suggestions: string[];
  ai_review: ScoreDraftAiReview | null;
  suggested_rewrite: string | null;
  note: string;
}

export const scoreDraft = (prompt_text: string, model?: string) =>
  api
    .post<ScoreDraftResult>('/score-draft', { prompt_text, model })
    .then(r => r.data);
