import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ResearchV2 } from "@foresightnine/contracts";
import { apiRequest } from "./http";
import { queryKeys } from "./queries";

export type RecommendationTier = "prefer" | "conditional" | "low_appeal" | "needs_verification";
export type CheckStatus = "checked_changed" | "checked_unchanged" | "check_failed";
export type ProposalStatus = "pending" | "accepted" | "rejected" | "kept_dissent";

export interface ContinuousMetricDatum {
  name: string;
  value: string;
  unit: string;
  currency?: string | null;
  period_label: string;
  definition: string;
  source_id: string;
  quotation?: string | null;
  location?: string | null;
}

export interface CompanyFactBundleRef {
  bundle_id: string;
  entity_id: string;
  cik: string;
  symbol: string;
  company_name: string;
  sector_plugin?: string | null;
  disclosure_rule_version: string;
  accession: string;
  form_type: string;
  period_end_date: string;
  period_label: string;
  disclosed_at: string;
  obtained_at: string;
  revised_at?: string | null;
  source_ids: string[];
  content_sha256: string;
  operating_metrics: ContinuousMetricDatum[];
  metric_provenance?: Record<string, Record<string, string>>;
  counter_evidence: string[];
  open_gaps: string[];
  tbvps_reported_usd?: string | null;
  tbvps_reported_basis?: string | null;
  tbvps_xbrl_std_usd?: string | null;
  rotce_pct?: string | null;
  cet1_pct?: string | null;
  cet1_reg_min_pct?: string | null;
  cet1_buffer_bps?: string | null;
  dividends_per_share_annual_usd?: string | null;
  nii_q_usd?: string | null;
  valuation_model?: "bank_total_return_v1" | "corp_fcf_total_return_v1";
  fcf_per_share_ttm_usd?: string | null;
  eps_ttm_usd?: string | null;
  revenue_yoy_pct?: string | null;
  operating_margin_pct?: string | null;
  roic_pct?: string | null;
  exportable: boolean;
}

export interface ReferencePriceAnchor {
  symbol: string;
  price_usd?: string | null;
  price_date?: string | null;
  session_close_at?: string | null;
  published_at?: string | null;
  exchange: string;
  provider: string;
  license_scope: string;
  is_simulated: boolean;
  split_basis: string;
  dividend_basis: string;
  price_disclosure_order: string;
  status: string;
  source_ref?: string | null;
  exportable: boolean;
}

export interface HoldingPeriodScenario {
  scenario_name: "base" | "downside" | "upside";
  horizon_months: number;
  currency: string;
  tbvps_basis?: string | null;
  starting_tbvps_usd?: string | null;
  rotce_assumption_pct?: string | null;
  coe_pct?: string | null;
  terminal_g_pct?: string | null;
  projected_ending_tbvps_usd?: string | null;
  target_ptbv_multiple?: string | null;
  valuation_basis?: string | null;
  starting_metric_per_share_usd?: string | null;
  projected_ending_metric_per_share_usd?: string | null;
  growth_assumption_pct?: string | null;
  target_multiple?: string | null;
  multiple_rationale: string;
  ending_price_usd: string;
  period_cash_dividends_per_share_usd: string;
  dividend_rationale: string;
  price_return_pct: string;
  dividend_yield_pct: string;
  total_return_pct: string;
  formula_version: string;
}

export interface FlipCondition {
  condition_id: string;
  kind: "price_threshold" | "metric_threshold" | "disclosure_event";
  target_symbol: string;
  metric_key: string;
  operator: "lt" | "lte" | "gt" | "gte" | "eq" | "event";
  threshold_value: string;
  unit: string;
  description: string;
  effect_summary: string;
}

export interface CandidateAssessment {
  symbol: string;
  cik: string;
  company_name: string;
  fact_bundle: CompanyFactBundleRef;
  reference_price?: ReferencePriceAnchor | null;
  scenarios: HoldingPeriodScenario[];
  recommendation_tier: RecommendationTier;
  relative_to: string[];
  decisive_reasons: string[];
  strongest_counterpoint: string;
  missing_inputs: string[];
  reused_from_snapshot_id?: string | null;
}

export interface DualPriceDecomposition {
  symbol: string;
  old_price_usd?: string | null;
  new_price_usd?: string | null;
  old_base_return_pct?: string | null;
  new_facts_at_old_price_return_pct?: string | null;
  new_facts_at_new_price_return_pct?: string | null;
  fundamental_effect_pp?: string | null;
  price_effect_pp?: string | null;
  ranking_at_old_price: string[];
  ranking_at_new_price: string[];
  ranking_groups_at_old_price?: string[][];
  ranking_groups_at_new_price?: string[][];
}

export interface MetricChangeEntry {
  symbol: string;
  metric_name: string;
  old_value?: string | null;
  new_value?: string | null;
  unit: string;
  source_id?: string | null;
  impact_note: string;
}

export interface SnapshotDiff {
  parent_snapshot_id?: string | null;
  trigger_kind: string;
  conclusion_changed: boolean;
  ranking_changed: boolean;
  old_ranking: string[];
  new_ranking: string[];
  old_ranking_groups?: string[][];
  new_ranking_groups?: string[][];
  affected_symbols: string[];
  reused_symbols: string[];
  report_period_mismatch_notes: string[];
  metric_changes: MetricChangeEntry[];
  assumption_impacts: string[];
  dual_price_decompositions: DualPriceDecomposition[];
  explanation: string;
  check_status: CheckStatus;
  check_error?: string | null;
  last_successful_check_at?: string | null;
}

export interface PendingJudgmentProposal {
  proposal_id: string;
  target_claim_id: string;
  target_kind: "confirmed_thesis" | "holding_reason";
  symbol: string;
  old_statement: string;
  proposed_statement: string;
  evidence_refs: string[];
  rationale: string;
  status: ProposalStatus;
  decided_at?: string | null;
  decision_note?: string | null;
}

export interface ContinuousTask {
  controls?: { selected_source_ids?: string[] | null };
  goal: "valuation" | "facts" | "dividend_safety";
  source_ids: string[];
  attachments: Array<{ source_id: string; status: string; symbols: string[]; character_start?: number; character_end?: number }>;
  scope: string;
  stop_reason?: string;
  evidence_required: string[];
  requested_symbols: string[];
  model_calls: number;
  search_calls: number;
  cache_only: boolean;
}

export interface ContinuousResearchSnapshot {
  task?: ContinuousTask;
  schema_version: "v1";
  snapshot_id: string;
  topic_id: string;
  version_id?: string | null;
  parent_snapshot_id?: string | null;
  account_id: string;
  as_of: string;
  created_at: string;
  trigger_kind: string;
  question: string;
  horizon_months: number;
  currency: string;
  candidates: CandidateAssessment[];
  ranking_order: string[];
  ranking_groups?: string[][];
  ranking_scope?: "complete" | "partial" | "unavailable";
  flip_conditions: FlipCondition[];
  comparability_warnings: string[];
  update_diff?: SnapshotDiff | null;
  pending_proposals: PendingJudgmentProposal[];
  tracking_status: "untracked" | "tracked";
  source_event_keys: string[];
  reused_operating_research: boolean;
  exportable: boolean;
  is_simulated: boolean;
}

export interface ContinuousTopicHistoryView {
  tracking_reasons?: Record<string, Array<"holding" | "watchlist" | "explicit" | "this_topic" | "other_topic" | "disabled" | "unresolved">>;
  source_checks?: Array<{
    symbol: string;
    kind: "price" | "disclosure";
    provider: string;
    status: "ok" | "stale" | "missing" | "failed" | "blocked" | "future";
    checked_at: string;
    last_successful_at?: string;
    price_date?: string;
  }>;
  topic_id: string;
  tracking_status: "untracked" | "tracked";
  latest_snapshot_id?: string | null;
  latest_check_status?: CheckStatus | null;
  latest_check_error?: string | null;
  last_successful_check_at?: string | null;
  snapshots: ContinuousResearchSnapshot[];
  latest_snapshot?: ContinuousResearchSnapshot | null;
}

export interface ContinuousTrackingResponse {
  topic_id: string;
  tracking_status: "untracked" | "tracked";
  subscription_ids: string[];
}

export interface ContinuousLaunchRequest {
  source_ids?: string[];
  scope?: string;
  controls?: Omit<ResearchV2.ResearchRunRequest, "parent_version_id">;
  symbols: string[];
  question?: string | null;
  horizon_months?: number;
  currency?: string;
  as_of?: string | null;
  manual_prices?: Record<string, string> | null;
  auto_track?: boolean;
  topic_id?: string | null;
  cache_only?: boolean;
}

export interface ContinuousLaunchResponse {
  topic: { topic_id: string };
  snapshot: ContinuousResearchSnapshot;
}

export interface ContinuousUpdateResponse {
  snapshot: ContinuousResearchSnapshot;
  deduplicated: boolean;
  check_status: CheckStatus;
  inbox_item_id?: string | null;
}

const enc = encodeURIComponent;

export function launchContinuousTopic(
  body: ContinuousLaunchRequest,
): Promise<ContinuousLaunchResponse> {
  return apiRequest<ContinuousLaunchResponse>(
    "/v2/research/continuous/launch",
    { method: "POST", body },
  );
}

export function verifyContinuousNews(topicId: string, body: { source_id: string; symbol: string; original_source_id?: string }) {
  return apiRequest<{ status: "verified" | "duplicate" | "corrected" | "lead_only"; reason: string }>(
    `/v2/research/topics/${enc(topicId)}/continuous/news-check`, { method: "POST", body },
  );
}

export function checkContinuousNow(
  topicId: string,
  body: { as_of?: string | null; manual_prices?: Record<string, string> | null; cache_only?: boolean } = {},
): Promise<ContinuousUpdateResponse> {
  return apiRequest<ContinuousUpdateResponse>(
    `/v2/research/topics/${enc(topicId)}/continuous/check-now`,
    { method: "POST", body },
  );
}

export function repriceContinuousSnapshot(
  topicId: string,
  body: {
    parent_snapshot_id?: string | null;
    as_of: string;
    is_simulated?: boolean;
    prices: Record<string, ReferencePriceAnchor>;
  },
): Promise<ContinuousResearchSnapshot> {
  return apiRequest<ContinuousResearchSnapshot>(
    `/v2/research/topics/${enc(topicId)}/continuous/reprice`,
    { method: "POST", body },
  );
}

export function listContinuousSnapshots(
  topicId: string,
  signal?: AbortSignal,
): Promise<ContinuousTopicHistoryView> {
  return apiRequest<ContinuousTopicHistoryView>(
    `/v2/research/topics/${enc(topicId)}/continuous/snapshots`,
    signal ? { signal } : {},
  );
}

export function getContinuousSnapshot(
  topicId: string,
  snapshotId: string,
  signal?: AbortSignal,
): Promise<ContinuousResearchSnapshot> {
  return apiRequest<ContinuousResearchSnapshot>(
    `/v2/research/topics/${enc(topicId)}/continuous/snapshots/${enc(snapshotId)}`,
    signal ? { signal } : {},
  );
}

export async function exportContinuousSnapshotMarkdown(
  topicId: string,
  snapshotId: string,
): Promise<string> {
  const response = await apiRequest<Response>(
    `/v2/research/topics/${enc(topicId)}/continuous/snapshots/${enc(snapshotId)}/export?format=markdown`,
    { raw: true, accept: "text/markdown" },
  );
  return response.text();
}

export function decideContinuousProposal(
  topicId: string,
  snapshotId: string,
  proposalId: string,
  body: { decision: "accept" | "reject" | "keep_dissent"; decision_note?: string | null },
): Promise<ContinuousResearchSnapshot> {
  return apiRequest<ContinuousResearchSnapshot>(
    `/v2/research/topics/${enc(topicId)}/continuous/snapshots/${enc(snapshotId)}/proposals/${enc(proposalId)}/decide`,
    { method: "POST", body },
  );
}

export function setContinuousTracking(
  topicId: string,
  enabled: boolean,
): Promise<ContinuousTrackingResponse> {
  return apiRequest<ContinuousTrackingResponse>(
    `/v2/research/topics/${enc(topicId)}/continuous/tracking`,
    { method: "POST", body: { enabled } },
  );
}

export const continuousQueryKey = (topicId: string) => ["continuous-snapshots", topicId] as const;

export function useContinuousSnapshots(topicId: string, enabled = true) {
  return useQuery({
    queryKey: continuousQueryKey(topicId),
    queryFn: ({ signal }) => listContinuousSnapshots(topicId, signal),
    enabled: Boolean(topicId && enabled),
  });
}

export function useContinuousProposalDecision(topicId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (vars: {
      snapshotId: string;
      proposalId: string;
      decision: "accept" | "reject" | "keep_dissent";
      decision_note?: string | null;
    }) => decideContinuousProposal(topicId, vars.snapshotId, vars.proposalId, { decision: vars.decision, ...(vars.decision_note ? { decision_note: vars.decision_note } : {}) }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: continuousQueryKey(topicId) });
      void qc.invalidateQueries({ queryKey: ["radar", "ledger", topicId] });
      void qc.invalidateQueries({ queryKey: ["radar", "inbox"] });
      void qc.invalidateQueries({ queryKey: queryKeys.topic(topicId) });
    },
  });
}

export function useContinuousTrackingMutation(topicId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (enabled: boolean) => setContinuousTracking(topicId, enabled),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: continuousQueryKey(topicId) });
      void qc.invalidateQueries({ queryKey: ["radar-subscriptions"] });
    },
  });
}

export function useLaunchContinuousTopic() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: ContinuousLaunchRequest) => launchContinuousTopic(body),
    onSuccess: (res) => {
      void qc.invalidateQueries({ queryKey: queryKeys.topics });
      void qc.invalidateQueries({ queryKey: queryKeys.topic(res.topic.topic_id) });
      void qc.invalidateQueries({ queryKey: continuousQueryKey(res.topic.topic_id) });
    },
  });
}

export function useCheckContinuousNow(topicId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { as_of?: string | null; manual_prices?: Record<string, string> | null; cache_only?: boolean } = {}) =>
      checkContinuousNow(topicId, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: continuousQueryKey(topicId) });
      void qc.invalidateQueries({ queryKey: queryKeys.topic(topicId) });
      void qc.invalidateQueries({ queryKey: ["radar", "inbox"] });
    },
  });
}

export function useRepriceContinuousSnapshot(topicId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      parent_snapshot_id?: string | null;
      as_of: string;
      is_simulated?: boolean;
      prices: Record<string, ReferencePriceAnchor>;
    }) => repriceContinuousSnapshot(topicId, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: continuousQueryKey(topicId) });
      void qc.invalidateQueries({ queryKey: queryKeys.topic(topicId) });
    },
  });
}
