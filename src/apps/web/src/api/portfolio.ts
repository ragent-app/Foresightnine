import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiRequest } from "./http";

export type PortfolioMode = "real" | "simulation";

export interface PortfolioPositionInput {
  symbol?: string | null;
  security_id?: string | null;
  issuer_id?: string | null;
  company_name?: string | null;
  weight_pct?: string | null;
  is_watchlist?: boolean | null;
  holding_thesis?: string | null;
}

export interface PortfolioPutRequest {
  mode: PortfolioMode;
  effective_at?: string | null;
  expected_version?: number | null;
  positions: PortfolioPositionInput[];
  auto_watch?: boolean;
  cache_only?: boolean;
}

export interface PortfolioPositionView {
  security_id: string;
  symbol: string;
  issuer_id?: string | null;
  company_name?: string | null;
  weight_pct?: string | null;
  is_watchlist: boolean;
  holding_thesis?: string | null;
}

export interface PortfolioSnapshotResponse {
  account_id: string;
  mode: PortfolioMode;
  version: number;
  recorded_at: string;
  effective_at: string;
  input_weight_pct: string;
  unallocated_pct: string;
  positions: PortfolioPositionView[];
}

export interface SupplyChainEvidenceQuoteView {
  evidence_id: string;
  role: "relationship" | "previous_capex" | "current_capex" | "calendar" | "diagnostic";
  cik: string;
  accession: string;
  form?: string | null;
  filed_date: string;
  accepted_at?: string | null;
  source_url: string;
  start: number;
  end: number;
  quote: string;
}

export interface SupplyChainRelationshipView {
  relation_id: string;
  supplier_cik: string;
  supplier_symbol?: string | null;
  supplier_name?: string | null;
  customer_cik: string;
  customer_symbol?: string | null;
  customer_name?: string | null;
  product: string;
  purpose: string;
  status: "active" | "terminated";
  concentration?: string | null;
  concentration_denominator?: string | null;
  evidence: SupplyChainEvidenceQuoteView;
}

export interface SupplyChainReadthroughView {
  signal_id: string;
  version: number;
  active: boolean;
  supplier_cik: string;
  supplier_symbol?: string | null;
  customer_cik: string;
  customer_symbol?: string | null;
  product: string;
  purpose: string;
  kind: string;
  period_start: string;
  period_end: string;
  previous_period_start?: string | null;
  previous_period_end?: string | null;
  previous_amount: string;
  current_amount: string;
  change: string;
  change_percent?: string | null;
  currency: string;
  unit: string;
  factor_id: string;
  recorded_at: string;
  effective_at: string;
  limitations: string[];
  evidence_quotes: SupplyChainEvidenceQuoteView[];
}

export interface FactorExposureSummaryView {
  factor_id: string;
  weight_pct: string;
  affected_security_ids: string[];
  readthrough?: SupplyChainReadthroughView | null;
}

export interface PositionExposureView {
  security_id: string;
  symbol: string;
  issuer_id?: string | null;
  company_name?: string | null;
  weight_pct?: string | null;
  is_watchlist: boolean;
  holding_thesis?: string | null;
  checked: boolean;
  red_flag: boolean;
  diagnostic_evidence_refs: string[];
  factor_ids: string[];
  factor_evidence_refs: Record<string, string[]>;
  evidence_gaps: string[];
}

export interface PortfolioExposureResponse {
  account_id: string;
  mode: PortfolioMode;
  has_snapshot: boolean;
  as_of: string;
  portfolio_version: number;
  input_weight_pct: string;
  checked_pct: string;
  unknown_pct: string;
  unallocated_pct: string;
  red_flag_pct: string;
  factor_exposures: FactorExposureSummaryView[];
  positions: PositionExposureView[];
}

export interface CompanyReadthroughResponse {
  cik: string;
  symbol?: string | null;
  as_of: string;
  relationships: SupplyChainRelationshipView[];
  readthroughs: SupplyChainReadthroughView[];
}

export interface SupplyChainScanRequest {
  customer_symbol?: string | null;
  customer_cik?: string | null;
  accession?: string | null;
  aliases?: { name: string; cik: string; known_at: string }[];
  as_of?: string | null;
  cache_only?: boolean;
}

export interface SupplyChainScanResponse {
  customer_cik: string;
  customer_symbol?: string | null;
  accession: string;
  relationships: SupplyChainRelationshipView[];
  gaps: string[];
}

export const portfolioKeys = {
  snapshot: (mode: PortfolioMode) => ["portfolio", "snapshot", mode] as const,
  exposure: (mode: PortfolioMode, asOf?: string | null) => ["portfolio", "exposure", mode, asOf ?? "now"] as const,
  readthrough: (identifier: string) => ["portfolio", "readthrough", identifier.toUpperCase()] as const,
};

export async function fetchPortfolio(mode: PortfolioMode): Promise<PortfolioSnapshotResponse | null> {
  const res = await apiRequest<PortfolioSnapshotResponse | Record<string, unknown> | null>(
    `/v2/research/portfolio?mode=${encodeURIComponent(mode)}`,
  );
  if (!res || typeof res !== "object" || !Array.isArray((res as PortfolioSnapshotResponse).positions)) {
    return null;
  }
  return res as PortfolioSnapshotResponse;
}

export async function fetchPortfolioExposure(
  mode: PortfolioMode,
  asOf?: string | null,
): Promise<PortfolioExposureResponse> {
  const params = new URLSearchParams({ mode });
  if (asOf && asOf.trim()) params.set("as_of", asOf.trim());
  return apiRequest<PortfolioExposureResponse>(`/v2/research/portfolio/exposure?${params.toString()}`);
}

export async function savePortfolioSnapshot(body: PortfolioPutRequest): Promise<PortfolioSnapshotResponse> {
  return apiRequest<PortfolioSnapshotResponse>("/v2/research/portfolio", {
    method: "PUT",
    body,
  });
}

export async function fetchCompanyReadthrough(identifier: string): Promise<CompanyReadthroughResponse> {
  return apiRequest<CompanyReadthroughResponse>(
    `/v2/research/companies/${encodeURIComponent(identifier)}/readthrough`,
  );
}

export async function scanSupplyChain(body: SupplyChainScanRequest): Promise<SupplyChainScanResponse> {
  return apiRequest<SupplyChainScanResponse>("/v2/research/supply-chain/scan", {
    method: "POST",
    body,
  });
}

export function usePortfolio(mode: PortfolioMode = "real", enabled = true) {
  return useQuery({
    queryKey: portfolioKeys.snapshot(mode),
    queryFn: () => fetchPortfolio(mode),
    enabled,
    staleTime: 15_000,
    retry: false,
  });
}

export function usePortfolioExposure(mode: PortfolioMode = "real", asOf?: string | null, enabled = true) {
  return useQuery({
    queryKey: portfolioKeys.exposure(mode, asOf),
    queryFn: () => fetchPortfolioExposure(mode, asOf),
    enabled,
    staleTime: 15_000,
    retry: false,
  });
}

export function useSavePortfolio() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: PortfolioPutRequest) => savePortfolioSnapshot(body),
    onSuccess: (saved) => {
      qc.setQueryData(portfolioKeys.snapshot(saved.mode), saved);
      void qc.invalidateQueries({ queryKey: ["portfolio", "exposure", saved.mode] });
      void qc.invalidateQueries({ queryKey: ["radar", "subscriptions"] });
    },
  });
}

export function useCompanyReadthrough(identifier: string | null, enabled = true) {
  return useQuery({
    queryKey: portfolioKeys.readthrough(identifier ?? ""),
    queryFn: () => fetchCompanyReadthrough(identifier!),
    enabled: Boolean(identifier) && enabled,
    staleTime: 30_000,
    retry: false,
  });
}

export function useScanSupplyChain() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: SupplyChainScanRequest) => scanSupplyChain(body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["portfolio", "exposure"] });
    },
  });
}
