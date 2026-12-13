from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from copy import copy, deepcopy
from dataclasses import asdict, replace as dataclass_replace
from collections.abc import Callable, Mapping, Sequence
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
import json
import logging
import math
import os
import random
import re
import secrets
import tempfile
from pathlib import Path
from threading import BoundedSemaphore, Event, RLock, Thread
from time import monotonic, sleep
from typing import Annotated, Any, Literal, NamedTuple
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import uuid4

from fastapi import Body, Depends, FastAPI, Header, Query, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse, StreamingResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, ValidationError, model_validator
from starlette.middleware.cors import CORSMiddleware

from .research_bank_versions import BANK_DISCLOSURE_VERSION, BANK_VALUATION_VERSION
from .contract_models import (
    CONTRACT_SCHEMA,
    OAuthAuthorizationResponse,
    OAuthProviderName,
    OAuthProvidersResponse,
    OAuthProviderReadiness,
    OAuthStartRequest,
    OAuthTicketExchangeRequest,
)
from .abuse import AbuseBackend
from .redis_abuse import build_abuse_control
from .models import (
    AssetSearchResponse,
    CancelOperationRequest,
    ChallengeMessageRequest,
    ChallengeOperationResponse,
    ChallengeRecord,
    ClientAttestationOperationResponse,
    ClientComputationAttestRequest,
    ConfirmChallengeRequest,
    CreateChallengeRequest,
    CreateSessionRequest,
    ErrorDetail,
    ErrorResponse,
    EvidenceItem,
    EvidenceSubmissionRequest,
    FactorLibraryManifest,
    FactorLibraryShard,
    HealthResponse,
    MarketDataManifest,
    MarketDataManifestOperationResponse,
    MarketDataManifestRequest,
    MarketDataShardOperationResponse,
    MarketDataShardRequest,
    MethodologyResponse,
    Operation,
    OperationResponse,
    ProbabilityAssessment,
    ProbabilityOperationResponse,
    ProbabilityRequest,
    ResearchSession,
    ResumeOperationRequest,
    SearchCandidate,
    SearchCandidatesResponse,
    SessionOperationResponse,
    SourceRef,
    ThesisDocument,
    Worldline,
    WorldlineBundle,
    WorldlineBundleOperationResponse,
    WorldlineRequest,
)
from .operations import ApiProblem, OperationManager, format_sse
from .retention import RetentionPolicy, cleanup_research_state, prune_document_blob_store
from .research_blob_store import configured_blob_store
from .security import BodyTooLarge, SecurityBoundaryMiddleware, TrustedProxyResolver, build_captcha_verifier, build_security_config
from .telemetry import record_provider_failure, record_stale_data_denial, telemetry
from .phase4_live import LivePhase4Adapter
from .phase3 import (
    ChallengeDraft,
    ChallengeInput,
    LlmProvider,
    ProviderFailure,
    ProviderPolicy,
    SearchEvidenceBundle,
    build_llm_provider,
    build_search_evidence_provider,
)
from .openai_compatible import OpenAICompatibleLlmProvider, OpenAICompatibleSettings
from .phase4 import DeterministicMockProbabilityAssessor, DeterministicMockWorldlineGenerator, ProbabilityAssessmentInput, WorldlineGenerationInput
from .providers import FixedClock, MockDataProvider, MockFactorProvider, MockResearchProvider, RuntimeClock, build_attestation
from .registry import ASSET_INDEX, get_asset as registry_get_asset, search_assets as registry_search_assets
from .services import (
    ContractViolation,
    content_hash,
    deterministic_id,
    validate_branch_probability_consistency,
    validate_payload,
    validate_probability_semantics,
    validate_worldline_bundle_semantics,
)
from .storage import JsonDocumentRepository, StorageConfig, StorageConflictError, StorageMode, _drop_legacy_null_fields, account_items, build_repository, owner_items
from .research_topics import (AttachSourcesInput, ResearchCalculation, ResearchFact, ResearchFullExport, ResearchInput, ResearchMetadataExport,
    ResearchTopic, ResearchTopics, ResearchTurn, TopicDeletion, TopicForkInput, TopicMeta, TopicNotFound, TopicUpdate, TopicVersionConflict,
    VersionInput, VersionRestoreInput)
from .research_clock import build_research_clock
from .research_progress import build_progress
from .research_live_stream import (
    ResearchLiveBroker,
    format_org_graph_sse_frame,
    format_sse_frame,
    normalize_org_graph_event,
    parse_last_event_id,
    parse_org_last_event_id,
)
from .research_answer_evidence import AnswerEvidence, invalidate_edited_answers, part_references, visible_answer_content
from .research_turns import merge_turn, prior_research_input
from .research_turn_persister import ResearchTurnPersister, record_failed_checkpoint_version
from .research_calculations import BINARY_FORMULAS, CalculationError, CalculationRequest, PublicCalculationRequest, ConfirmDirectionRequest, CreateResearchCalculationRequest, MULTI_FACT_FORMULAS, NumericFact, RecalculateRequest, calculate, calculation_input_status, claim_calculation_differences, direction_confirmation_fingerprint, direction_user_confirmed, verified_direction_proof, table_user_confirmed, xbrl_source_consistent, suggest_percentage_calculations, is_percent_unit, monetary_currency_not_in_quotation, monetary_currency_unspecified, monetary_scale_not_in_quotation, table_currency_quote_missing, currency_value_conflict, quotation_is_inside_table_row, quotation_is_table_row, quotation_is_pdf_layout_row, table_period_conflict, legacy_percentage_difference_unit
from .research_sources import PAGED_RETRIEVAL_METHODS, ResearchSource, ResearchSources, RetrievalMethod, SourceInput, SourceNotFound, SourcePermissionError, locate_user_quotation, partial_ascii_token, pdf_text_spacing_suspect, table_context_window
from .research_table_provenance import bounded_table_trace
from .research_analysis import SELECTION_METHOD as RESEARCH_SELECTION_METHOD, _directional_negative_amount, _directional_negative_percent, _quoted_numbers
from .research_runs import DOCUMENT_OVERVIEW_QUESTION, ResearchRunRequest, ResearchRunResult, resolve_automatic_research_request
from .research_source_policy import prepare_sources, summarize_sources
from .research_budget import ResearchExecutionBudget
from .research_coordinator import ResearchExecutionContext
from .research_lifecycle import ResearchVersionChain
from .research_official_retrieval import execute_official_retrieval, official_source_id
from .research_news_tool import default_news_providers
from .research_run_insights import method_pack_records
from .research_ocr import OcrUsageHooks, build_ocr_pages_callback, vision_engine_configured
from .research_workflow import ResearchWorkflow
from .research_recovery import (RecoveryJournal, RUNTIME_CHECKPOINT_SCHEMA_VERSION,
    runtime_poison_pill_blocked, _POISON_PILL_MESSAGE,
    runtime_truncation_loop_blocked, _REPEATED_TRUNCATION_MESSAGE,
    runtime_timeout_loop_blocked, _REPEATED_TIMEOUT_MESSAGE,
    runtime_interruption_no_progress_blocked, _REPEATED_INTERRUPTION_MESSAGE)
from .research_topics import ResearchContent, ResearchInstruction, SavedResearchInstruction, ResearchVersion
from .research_run_instructions import (
    InstructionConflict, InstructionInvalid, InstructionNotFound, ResearchRunInstructions,
)
from .research_fetch import (
    HTML_EXTRACTION_DISCLOSURE,
    MAX_FETCH_BYTES,
    PUBLIC_DOMAIN_OFFICIAL_HOSTS,
    FetchFailure,
    FetchSourceRequest,
    fetch_allowed_hosts,
    fetch_official_text,
    fetch_source_document,
    is_sec_host,
    validate_public_https_url,
)
from .research_sec import SecConceptRequest, SecIdentityRequest, SecFailure, fetch_sec_concept, fetch_sec_filing, pace_sec_request, search_sec_identities, reserve_sec_request, validate_user_agent
from .research_source_catalog import canonical_source_url, source_capabilities
from .research_source_terms import user_initiated_basis, user_initiated_scope
from .issuer_documents import IssuerDocuments
from .research_uploads import HtmlUploadRequest, PdfFailure, PdfReextractRequest, PdfUploadRequest, extract_pdf, extract_uploaded_html
from .earnings_external_data import ExternalEarningsService
from .fin_data.adapters.fmp import FmpEarningsAdapter
from .fin_data.adapters.sec_deep import SecDeepAdapter
from .fin_data.adapters.sec_edgar import SecEdgarAdapter, cik10
from .fin_data.adapters.sec_events import (
    EventCategory,
    SecPacingError,
    SecPacingLimiter,
    scan_sec_material_events,
)
from .fin_data.adapters.sec_events.form8k import fetch_lazy_attachment
from .research_earnings_diagnostics import GuidanceMetricInput, NonGaapBridgeInput, PeriodFinancials
from .research_governance_audit import (
    CdaAttributionBrief,
    Def14aFactSnapshot,
    GovernanceAuditReport,
    GuidanceCredibilityAudit,
    GuidanceCredibilityLedger,
    assemble_governance_audit_report,
    compute_capital_allocation_audit,
    backfill_guidance_from_8k_releases,
    evaluate_guidance_credibility,
    extract_guidance_records_from_dossier,
    generate_cda_attribution_brief,
    load_or_fetch_def14a_snapshots,
    load_v25_governance_rules,
    upsert_guidance_ledger_records,
)
from .research_peer_compare import (
    PeerAttributionBrief,
    PeerBankMetrics,
    PeerComparisonMatrix,
    PeerSuggestResponse,
    UserPeerGroup,
    assemble_bank_peer_matrix,
    assemble_peer_matrix,
    compute_company_metrics_from_snapshot,
    generate_peer_attribution_brief,
    load_or_fetch_company_snapshot,
    load_peer_groups_config,
    resolve_ticker_to_cik,
    suggest_peers_for_symbol,
)
from .fin_data.adapters.sec_bank_disclosure import (
    BankDisclosureSnapshot,
    BankQualificationResult,
    BankSegmentSnapshot,
    fetch_bank_disclosure_snapshot,
    qualify_bank_sector_applicability,
)
from .research_bank_restatement import bank_restatement_notes, needs_bank_restatement, restated_dossier
from .research_bank_diagnostics import (
    BankDiagnosticsSummary,
    BankValuationResult,
    evaluate_bank_diagnostics,
    evaluate_bank_valuation,
)
from .research_earnings_export import ExportUnavailableError, MarkdownReportMode, export_earnings_dossier
from .research_earnings_routing import (
    EarningsSquadRouteDecision,
    derive_sources_mode,
    detect_us_earnings_squad_route,
)
from .research_earnings_squad import (
    EarningsDossier,
    EarningsSquadOrchestrator,
    FinToolboxToolRunner,
    OrgGraphEvent,
    PrefetchDependencies,
    SlotBinding,
    SlotModelRequest,
    SlotModelResponse,
    SquadCancelledError,
    SquadCheckpoint,
    SquadCheckpointStore,
    SquadConfigurationError,
    SquadExecutionError,
    SquadModelRunner,
    SquadPrefetchRequest,
    SquadToolViolationError,
    UserSteeringInstruction,
    render_deep_report,
    resolve_squad_slots,
)
from .research_event_analyst import analyze_sec_events
from .research_fin_tools import SecEventCategoryInput, normalize_sec_event_categories
from .research_model_slots import (
    ModelSlotConfig,
    ModelSlotError,
    resolve_model_slots,
    slot_routing_summary,
)
from .research_signals import LazyAttachmentRef, SecEventAnalysisResult, SecEventScanResult
from .research_thesis_ledger import (
    ThesisClaim,
    ThesisLedger,
    ThesisLedgerHistoryView,
    WatchTrigger,
    build_thesis_draft_from_continuous_snapshot,
    build_thesis_draft_from_dossier,
    build_thesis_draft_from_topic,
    confirm_thesis_ledger_version,
    continuous_claim_inputs,
    diff_thesis_ledgers,
)
from .research_radar_scheduler import (
    radar_scan_options,
    ChangeInboxItem,
    FilingWatchSubscription,
    update_tracking_reasons,
    InboxDecisionAction,
    InboxImpactLevel,
    InboxReviewState,
    InboxSourceChannel,
    RadarHealthSummary,
    RadarSweepSummary,
    WatchChannel,
    apply_inbox_decision,
    PeerWatchConfig,
    run_p1b_radar_sweep,
    seen_accessions_for_channel,
    summarize_radar_health,
    upsert_inbox_item_with_folding,
    upsert_inbox_item_with_status,
)
from .research_continuous_review import review_goals, scenario_comparison
from .research_judgments import publish_judgments
from .research_continuous_task import (
    ContinuousTask, TaskControls, goal_for, inspect_attachment, evidence_for,
    question_plan, missing_comparison_target, named_symbols,
)
from .research_continuous_coverage import SourceCheck, checks as _source_checks, merge_checks as _merge_continuous_checks, price_state
from .research_continuous import (
    proposal_revision,
    CandidateAssessment,
    CheckStatus,
    CompanyFactBundleRef,
    MetricDatum,
    ContinuousResearchSnapshot,
    ContinuousTopicHistoryView,
    PendingJudgmentProposal,
    ReferencePriceAnchor,
    TriggerKind,
    apply_continuous_update,
    build_initial_continuous_snapshot,
    build_pinned_snapshot_context,
    decide_judgment_proposal,
    evaluate_price_flip_conditions,
    holding_condition_limit,
    pinned_snapshot_source_ids,
    render_continuous_snapshot_markdown,
)
from .fin_data.adapters.sec_deep import split_filing_sections
from .research_supply_chain_projection import IssuerAlias, extract_named_suppliers
from .research_capital_api import register_capital_routes
from .research_capital_store import ResearchCapitalStore
from .research_portfolio_service import (
    CompanyReadthroughResponse,
    PortfolioExposureResponse,
    PortfolioPutRequest,
    PortfolioSnapshotResponse,
    SupplyChainEvaluateRequest,
    SupplyChainEvaluateResponse,
    SupplyChainReadthroughView,
    SupplyChainRelationshipView,
    SupplyChainScanRequest,
    SupplyChainScanResponse,
    _load_latest_readthrough_records,
    _snapshot_to_response as _portfolio_snapshot_to_response,
    build_supply_chain_inbox_item,
    compute_account_portfolio_exposure,
    deserialize_relationship,
    evaluate_and_store_readthrough,
    load_account_portfolio_snapshots,
    parse_iso_datetime,
    readthrough_to_view,
    relationship_to_view,
    save_account_portfolio_snapshot,
    serialize_relationship,
)

_DEFAULT_FETCH_OFFICIAL_TEXT = fetch_official_text
_DEFAULT_RESERVE_SEC_REQUEST = reserve_sec_request
_HTML_RETRIEVAL_METHODS = frozenset({"official_html", "user_html", "sec_filing_html", "web_html"})
_PDF_RETRIEVAL_METHODS = frozenset({"user_pdf", "web_pdf"})
_BINARY_DOC_RETRIEVAL_METHODS = frozenset({"user_pptx", "user_docx", "user_text"})


def _original_blob_sha256(source: ResearchSource) -> str | None:
    prov = source.provenance if isinstance(source.provenance, Mapping) else {}
    dp = prov.get("document_pages") if isinstance(prov.get("document_pages"), Mapping) else {}
    raw = dp.get("original_blob_sha256") or prov.get("original_blob_sha256")
    return str(raw).strip().lower() if isinstance(raw, str) and raw.strip() else None


def _has_retained_original(source: ResearchSource) -> bool:
    if source.original_pdf_base64 or source.original_html_base64:
        return True
    digest = _original_blob_sha256(source)
    if not digest:
        return False
    store = configured_blob_store()
    return store is not None and store.path_for(digest) is not None


def _read_retained_original_bytes(source: ResearchSource) -> bytes | None:
    import base64

    raw_b64 = source.original_pdf_base64 or source.original_html_base64
    if raw_b64:
        try:
            return base64.b64decode(raw_b64)
        except Exception:
            return None
    digest = _original_blob_sha256(source)
    if not digest:
        return None
    store = configured_blob_store()
    if store is None:
        return None
    blob_path = store.path_for(digest)
    if blob_path is None:
        return None
    try:
        return blob_path.read_bytes()
    except OSError:
        return None


def _configured_sec_user_agent() -> tuple[str | None, bool]:
    raw = os.environ.get("FORESIGHTNINE_SEC_USER_AGENT") or os.environ.get("SEC_USER_AGENT")
    try:
        return validate_user_agent(raw), True
    except SecFailure:
        return None, False


def _resolve_market_key(account_id: str, policy=None) -> tuple[str | None, str | None]:
    """(api_key, credential_owner) for Twelve Data market data, or (None, None).

    The account's own key always wins ('user_byok'). The platform environment key is used
    ('platform') only when the fin_data policy explicitly allows twelve_data for credential_owner
    'platform' for identity or bars; with the default policy it is never read.
    """
    try:
        _order, credentials = market_data_settings.runtime(account_id)
    except MarketCredentialError:
        credentials = {}
    own = credentials.get("twelve_data") or None
    if own:
        return own, "user_byok"
    policy = policy or load_fin_data_policy()
    allowed = any(not isinstance(policy.decide("twelve_data", category, credential_owner="platform"), FinDataDenied)
                  for category in ("identity", "bars_daily", "bars_intraday"))
    if allowed:
        platform = platform_secret("FORESIGHTNINE_TWELVEDATA_API_KEY") or ""
        if platform:
            return platform, "platform"
    return None, None


def _resolve_tushare_key(account_id: str, policy=None) -> tuple[str | None, str | None]:
    """(token, credential_owner) for Tushare A-share data, or (None, None).

    Same rule as Twelve Data: the account's own token wins ('user_byok'); the platform token
    (FORESIGHTNINE_TUSHARE_TOKEN) is used ('platform') only when the fin_data policy explicitly allows tushare for
    credential_owner 'platform'. The default policy denies it.
    """
    try:
        _order, credentials = market_data_settings.runtime(account_id)
    except MarketCredentialError:
        credentials = {}
    own = credentials.get("tushare") or None
    if own:
        return own, "user_byok"
    policy = policy or load_fin_data_policy()
    allowed = any(not isinstance(policy.decide("tushare", category, credential_owner="platform"), FinDataDenied)
                  for category in ("identity", "bars_daily", "financials"))
    if allowed:
        platform = platform_secret("FORESIGHTNINE_TUSHARE_TOKEN") or ""
        if platform:
            return platform, "platform"
    return None, None


def _resolve_fmp_key(account_id: str, policy=None) -> tuple[str | None, str | None]:
    """(api_key, credential_owner) for FMP earnings consensus & transcripts, or (None, None).

    The account's own FMP BYOK key wins ('user_byok'). The platform environment key
    (FORESIGHTNINE_FMP_API_KEY) is used ('platform') only when the fin_data policy allows it
    (requires FORESIGHTNINE_FMP_ALLOW_PLATFORM_KEY=true or explicit policy opt-in).
    """
    return resolve_fmp_key(
        account_id,
        market_data_settings,
        policy=policy,
        platform_secret_lookup=platform_secret,
    )


def _cn_data_possible(tushare_key: str | None, policy=None) -> bool:
    """A-share/HK price data may be possible: a Tushare token, BaoStock, or Yahoo allowed by policy. Reachability is
    not probed here (admission must stay fast); the tools report cn_provider_unreachable per call."""
    from .fin_data.adapters.baostock import baostock_installed
    if tushare_key is not None or baostock_installed():
        return True
    policy = policy or load_fin_data_policy()
    return not isinstance(policy.decide("yahoo", "bars_daily", "SSE", credential_owner="platform"), FinDataDenied) or \
        not isinstance(policy.decide("yahoo", "bars_daily", "HKEX", credential_owner="platform"), FinDataDenied)


oauth_trace_logger = logging.getLogger("foresightnine.oauth")
from .operation_store import build_operation_store
from .oauth_foundation import OAuthConfigurationError, OAuthExchangeTicketError, OAuthFoundation, OAuthTransactionError, SUPPORTED_PROVIDERS
from .oauth_identity import OAuthIdentity, OAuthSessionResponse
from .oauth_provider import OAuthProviderClient, OAuthProviderError
from .market_provider import MarketSnapshotRequest, build_snapshot_response
from .fin_data.policy import Denied as FinDataDenied, load_policy as load_fin_data_policy
from .admin_auth import ELEVATION_HEADER, AdminAuthError, AdminGate
from .admin_router import create_admin_router
from .platform_secrets import PlatformSecretError, PlatformSecretStore, configure as configure_platform_secrets, default_cipher as platform_secret_cipher, managed_secret, managed_secrets, platform_secret, provider_registry, search_secret_name
from .market_credentials import (
    AccountMarketDataSettings,
    MarketCredentialCipher,
    MarketCredentialError,
    MarketDataConfigResponse,
    MarketDataConfigUpdate,
    MarketProviderTestRequest,
    MarketProviderTestResponse,
    StoredMarketDataConfig,
    resolve_fmp_key,
)
from .model_discovery import ModelCatalog, ModelDiscoveryRequest, discover_models
from .model_credentials import (
    AccountModelSettings,
    ModelConfigResponse,
    ModelConfigTestResponse,
    ModelConfigUpdate,
    ModelCredentialCipher,
    ModelCredentialError,
    StoredModelConfig,
)
from .local_auth import (
    LocalAccount,
    LocalAuthError,
    LocalRegisterRequest,
    LocalSession,
    authenticate as authenticate_local,
    delete_account as delete_local_account,
    login as login_local,
    logout as logout_local,
    purge_expired_sessions,
    register as register_local,
    issue_session as issue_local_session,
)
from .billing import (
    configured_research_model,
    BillingError,
    BillingLedger,
    GooglePlaySubscriptionVerifier,
    GooglePlayVerifyRequest,
    PurchaseRecord,
    PurchaseTokenCipher,
    BillingState,
    UsageLedgerEntry,
)

IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=128)]

ERROR_RESPONSES = {
    400: {"model": ErrorResponse, "description": "Malformed request or replay cursor"},
    403: {"model": ErrorResponse, "description": "Invalid operation control token"},
    404: {"model": ErrorResponse, "description": "Entity not found"},
    409: {"model": ErrorResponse, "description": "Idempotency or lifecycle conflict"},
    413: {"model": ErrorResponse, "description": "Request body exceeds the configured limit"},
    415: {"model": ErrorResponse, "description": "Unsupported request content type"},
    422: {"model": ErrorResponse, "description": "Strict contract validation failure"},
    429: {"model": ErrorResponse, "description": "Rate or model-call quota exceeded"},
    500: {"model": ErrorResponse, "description": "Validated internal failure"},
}

@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Verify external state before accepting traffic in a persistent runtime."""
    _assert_runtime_ready()
    try:
        operations.recover_expired_leases()
        _reconcile_orphaned_earnings_squads()
        _reconcile_orphaned_call_audits()
    except Exception:
        logging.getLogger(__name__).exception("Startup reconciliation failed")
    stopped = asyncio.Event()
    async def supervise() -> None:
        while not stopped.is_set():
            try:
                await asyncio.to_thread(_reconcile_research_work)
            except Exception:
                logging.getLogger(__name__).exception("Research job reconciliation failed")
            try:
                await asyncio.wait_for(stopped.wait(), timeout=5)
            except TimeoutError:
                pass
    supervisor = asyncio.create_task(supervise())

    radar_bg_task: asyncio.Task[None] | None = None
    if _radar_bg_sweep_enabled():
        radar_interval = _radar_bg_sweep_interval_seconds()
        _radar_logger = logging.getLogger(__name__)

        async def radar_bg_loop() -> None:
            _radar_logger.info("radar_bg_loop_started interval_s=%.0f", radar_interval)
            # Stagger initial wakeup slightly so API readiness is unaffected
            try:
                await asyncio.wait_for(stopped.wait(), timeout=min(60.0, radar_interval))
            except TimeoutError:
                pass
            while not stopped.is_set():
                cnt = 0
                try:
                    t0 = monotonic()
                    cnt = await asyncio.to_thread(_run_background_radar_sweep_once)
                    _radar_logger.info(
                        "radar_bg_sweep_tick processed=%d elapsed_ms=%d",
                        cnt,
                        int((monotonic() - t0) * 1000),
                    )
                except Exception:
                    _radar_logger.exception("Background radar sweep failed")
                try:
                    await asyncio.wait_for(stopped.wait(), timeout=0.01 if cnt else min(1.0, radar_interval) if _RADAR_WORKERS else radar_interval)
                except TimeoutError:
                    pass

        radar_bg_task = asyncio.create_task(radar_bg_loop())

    blob_prune_task: asyncio.Task[None] | None = None
    if not (os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("FORESIGHTNINE_ENV", "").strip().lower() == "test"):
        prune_interval = max(
            300.0,
            float(os.environ.get("FORESIGHTNINE_DOCUMENT_STORE_PRUNE_INTERVAL_SECONDS", "21600") or "21600"),
        )

        async def blob_prune_loop() -> None:
            try:
                await asyncio.wait_for(stopped.wait(), timeout=120.0)
            except TimeoutError:
                pass
            while not stopped.is_set():
                try:
                    await asyncio.to_thread(_maybe_prune_document_blob_store)
                except Exception:
                    logging.getLogger(__name__).exception("Background blob store prune failed")
                try:
                    await asyncio.wait_for(stopped.wait(), timeout=prune_interval)
                except TimeoutError:
                    pass

        blob_prune_task = asyncio.create_task(blob_prune_loop())

    try:
        yield
    finally:
        stopped.set()
        await supervisor
        if radar_bg_task is not None:
            await radar_bg_task
            if not await asyncio.to_thread(_wait_radar_workers, 30.0):
                logging.getLogger(__name__).warning("radar workers still running at shutdown; leases remain until completion or expiry")
        if blob_prune_task is not None:
            await blob_prune_task


app = FastAPI(
    title="ForesightNine API",
    version="1.0.0",
    description="Research and simulation API for the ForesightNine personal investment decision agent.",
    lifespan=lifespan,
)
clock = FixedClock()
lifecycle_clock = RuntimeClock()
research_provider = MockResearchProvider(clock)
probability_assessor = DeterministicMockProbabilityAssessor(clock)
worldline_generator = DeterministicMockWorldlineGenerator(probability_assessor, clock)
challenge_provider = build_llm_provider()
evidence_provider = build_search_evidence_provider()
data_provider = MockDataProvider(clock)
factor_provider = MockFactorProvider(clock)
security_config = build_security_config()
_model_call_quota_raw = os.getenv("FORESIGHTNINE_MODEL_CALL_QUOTA", "").strip()
try:
    _model_call_quota = int(_model_call_quota_raw) if _model_call_quota_raw else None
    if _model_call_quota is not None and _model_call_quota < 0:
        raise ValueError("model quota must be non-negative")
except ValueError as error:
    raise RuntimeError("Invalid model call quota configuration") from error
abuse_control: AbuseBackend = build_abuse_control(model_quota=_model_call_quota)
captcha_verifier = build_captcha_verifier(security_config)
trusted_proxy_resolver = TrustedProxyResolver(security_config.trusted_proxies)
retention_policy = RetentionPolicy()
try:
    oauth_foundation: OAuthFoundation | None = OAuthFoundation.from_environment()
except OAuthConfigurationError:
    # OAuth is optional.  Invalid or absent deployment configuration must make
    # every provider unavailable without preventing the research API from booting.
    oauth_foundation = None


def _oauth_client_secret(provider: str) -> str:
    foundation = oauth_foundation
    if foundation is None:
        raise OAuthProviderError("OAuth client secret is unavailable")
    return foundation.configuration.provider_config(provider).client_secret


oauth_provider_client = OAuthProviderClient(client_secret_for=_oauth_client_secret)

def _storage_environment(environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """Normalize deployment URL names to the storage foundation's safe alias.

    The production preflight intentionally names the server-side URL as either
    ``FORESIGHTNINE_POSTGRES_URL`` or ``DATABASE_URL``.  ``storage.py`` keeps
    its narrower ``FORESIGHTNINE_POSTGRES_DSN`` input, so the API adapts the
    names without changing the storage foundation or ever logging the value.
    The existing DSN name remains the highest-priority compatibility alias.
    """
    normalized = dict(environ if environ is not None else os.environ)
    if not normalized.get("FORESIGHTNINE_POSTGRES_DSN", "").strip():
        for name in ("FORESIGHTNINE_POSTGRES_URL", "DATABASE_URL"):
            configured_url = normalized.get(name)
            if configured_url and configured_url.strip():
                normalized["FORESIGHTNINE_POSTGRES_DSN"] = configured_url
                break
    return normalized


def _storage_config(environ: Mapping[str, str] | None = None) -> StorageConfig:
    return StorageConfig.from_env(_storage_environment(environ))


def _build_entity_repositories(
    config: StorageConfig,
) -> tuple[
    JsonDocumentRepository[ResearchSession],
    JsonDocumentRepository[ThesisDocument],
    JsonDocumentRepository[ChallengeRecord],
    JsonDocumentRepository[int],
    JsonDocumentRepository[EvidenceItem],
    JsonDocumentRepository[Worldline],
    JsonDocumentRepository[MarketDataManifest],
    JsonDocumentRepository[str],
    JsonDocumentRepository[LocalAccount],
    JsonDocumentRepository[LocalSession],
    JsonDocumentRepository[OAuthIdentity],
    JsonDocumentRepository[BillingState],
    JsonDocumentRepository[PurchaseRecord],
    JsonDocumentRepository[UsageLedgerEntry],
    JsonDocumentRepository[StoredMarketDataConfig],
    JsonDocumentRepository[StoredModelConfig],
    JsonDocumentRepository[ChallengeRecord],
]:
    """Build every API entity map with its canonical typed document loader."""
    return (
        build_repository(config, "sessions", value_loader=ResearchSession.model_validate),
        build_repository(config, "theses", value_loader=ThesisDocument.model_validate),
        build_repository(config, "challenges", value_loader=ChallengeRecord.model_validate),
        build_repository(config, "challenge_turns", value_loader=int),
        build_repository(config, "evidence", value_loader=EvidenceItem.model_validate),
        build_repository(config, "worldlines", value_loader=Worldline.model_validate),
        build_repository(config, "market_manifests", value_loader=MarketDataManifest.model_validate),
        build_repository(config, "worldline_challenges", value_loader=str),
        build_repository(config, "accounts", value_loader=LocalAccount.model_validate),
        build_repository(config, "auth_sessions", value_loader=LocalSession.model_validate),
        build_repository(config, "oauth_identities", value_loader=OAuthIdentity.model_validate),
        build_repository(config, "billing_states", value_loader=BillingState.model_validate),
        build_repository(config, "billing_purchases", value_loader=PurchaseRecord.model_validate),
        build_repository(config, "usage_ledger", value_loader=UsageLedgerEntry.model_validate),
        build_repository(config, "market_data_configs", value_loader=StoredMarketDataConfig.model_validate),
        build_repository(config, "model_configs", value_loader=StoredModelConfig.model_validate),
        build_repository(config, "challenge_operation_results", value_loader=ChallengeRecord.model_validate),
    )


storage_config = _storage_config()
RESEARCH_TOPICS = build_repository(storage_config, "research_topics", value_loader=ResearchTopic.model_validate)
RESEARCH_TOPIC_META = build_repository(storage_config, "research_topic_meta", value_loader=TopicMeta.model_validate)
research_topics = ResearchTopics(RESEARCH_TOPICS, RESEARCH_TOPIC_META)
RESEARCH_SOURCES = build_repository(storage_config, "research_sources", value_loader=ResearchSource.model_validate)
research_sources = ResearchSources(RESEARCH_SOURCES)
RESEARCH_RUN_INPUTS = build_repository(storage_config, "research_run_inputs")
TURN_RECORDS = build_repository(storage_config, "research_turn_instructions")
TURN_STATUS = build_repository(storage_config, "research_turn_status")
RESEARCH_WORK = build_repository(storage_config, "research_turn_work")
EARNINGS_SQUAD_STATES = build_repository(storage_config, "earnings_squad_states")
EARNINGS_SQUAD_CHECKPOINTS = build_repository(storage_config, "earnings_squad_checkpoints")
turn_instructions = ResearchRunInstructions(TURN_RECORDS)
SOURCE_RATE_LIMITS = build_repository(storage_config, "source_rate_limits")
SEC_EVENTS_L1_RAW = build_repository(storage_config, "sec_events_l1_raw")
SEC_EVENTS_L2_SEMANTIC = build_repository(storage_config, "sec_events_l2_semantic")
SEC_EVENTS_ANALYSIS_RESULTS = build_repository(
    storage_config,
    "sec_events_analysis_results",
    value_loader=SecEventAnalysisResult.model_validate,
)
THESIS_LEDGERS = build_repository(
    storage_config,
    "thesis_ledgers",
    value_loader=ThesisLedger.model_validate,
)
WATCH_SUBSCRIPTIONS = build_repository(
    storage_config,
    "watch_subscriptions",
    value_loader=FilingWatchSubscription.model_validate,
)
DELTA_REVIEW_RUNS = build_repository(storage_config, "delta_review_runs")
CHANGE_INBOX_ITEMS = build_repository(
    storage_config,
    "change_inbox_items",
    value_loader=ChangeInboxItem.model_validate,
)
RADAR_SWEEP_RESULTS = build_repository(
    storage_config,
    "radar_sweep_results",
    value_loader=RadarSweepSummary.model_validate,
)
PEER_GROUPS = build_repository(
    storage_config,
    "peer_groups",
    value_loader=UserPeerGroup.model_validate,
)
PEER_COMPANY_SNAPSHOTS = build_repository(storage_config, "peer_company_snapshots")
PEER_COMPARE_CACHE = build_repository(storage_config, "peer_compare_cache")
PEER_QUOTE_CACHE = build_repository(storage_config, "peer_quote_cache")
DEF14A_FACT_SNAPSHOTS = build_repository(storage_config, "def14a_fact_snapshots")
BANK_DISCLOSURE_SNAPSHOTS = build_repository(storage_config, "bank_disclosure_snapshots")
GUIDANCE_CREDIBILITY_LEDGER = build_repository(storage_config, "guidance_credibility_ledger")
GOVERNANCE_L2_CACHE = build_repository(storage_config, "governance_l2_cache")
RUNTIME_MAINTENANCE_LEASES = build_repository(storage_config, "runtime_maintenance_leases")
# V3a Call Verification & Collision Collections (all user collections strictly carry top-level owner_id)
V3A_DOC_PARSED_FACTS = build_repository(storage_config, "v3a_doc_parsed_facts")
V3A_CALL_L2_EXTRACTIONS = build_repository(storage_config, "v3a_call_l2_extractions")
V3A_SELLSIDE_EXTRACTIONS = build_repository(storage_config, "v3a_sellside_extractions")
V3A_VERBAL_COMMITMENT_LEDGER = build_repository(storage_config, "v3a_verbal_commitment_ledger")
V3A_ACCOUNT_COMPANY_INDEX = build_repository(storage_config, "v3a_account_company_index")
V3A_ENTITY_ALIASES = build_repository(storage_config, "v3a_entity_aliases")
V3A_ACCOUNT_MANIFEST = build_repository(storage_config, "v3a_account_manifest")
V3A_CALL_AUDIT_STATES = build_repository(storage_config, "v3a_call_audit_states")
SEC_10Q_REDLINE_CACHE = build_repository(storage_config, "sec_10q_redline_cache")
CONTINUOUS_RESEARCH_SNAPSHOTS = build_repository(
    storage_config,
    "continuous_research_snapshots",
    value_loader=ContinuousResearchSnapshot.model_validate,
)
CONTINUOUS_RESEARCH_EVENTS = build_repository(storage_config, "continuous_research_events")
CAPITAL_STORE = ResearchCapitalStore(build_repository(storage_config, "research_capital"))
CAPITAL_PREVIEWS = build_repository(storage_config, "research_capital_previews")
PORTFOLIO_SNAPSHOTS = build_repository(storage_config, "portfolio_snapshots")
PORTFOLIO_DIAGNOSTICS = build_repository(storage_config, "portfolio_diagnostics")
SUPPLY_CHAIN_RELATIONS = build_repository(storage_config, "supply_chain_relations")
SUPPLY_CHAIN_READTHROUGHS = build_repository(storage_config, "supply_chain_readthroughs")
(
    SESSIONS,
    THESES,
    CHALLENGES,
    CHALLENGE_TURNS,
    EVIDENCE,
    WORLDLINES,
    MARKET_MANIFESTS,
    WORLDLINE_CHALLENGES,
    ACCOUNTS,
    AUTH_SESSIONS,
    OAUTH_IDENTITIES,
    BILLING_STATES,
    BILLING_PURCHASES,
    USAGE_LEDGER,
    MARKET_DATA_CONFIGS,
    MODEL_CONFIGS,
    CHALLENGE_OPERATION_RESULTS,
) = _build_entity_repositories(storage_config)
operations = OperationManager(lifecycle_clock, store=build_operation_store(storage_config))
research_live_broker = ResearchLiveBroker()
_ACTIVE_SQUAD_LOCK = RLock()
_ACTIVE_SQUAD_RUNS: dict[tuple[str, str], dict[str, Any]] = {}
_ACTIVE_CALL_AUDIT_LOCK = RLock()
_ACTIVE_CALL_AUDIT_RUNS: dict[str, dict[str, Any]] = {}
_V3A_SINGLEFLIGHT_MAP: dict[tuple[str, str, str, str], str] = {}
OPERATION_SESSIONS: dict[str, str] = {}
CHALLENGE_OPERATION_IDS: dict[str, str] = {}
billing_ledger = BillingLedger(
    BILLING_STATES,
    BILLING_PURCHASES,
    USAGE_LEDGER,
    cipher=PurchaseTokenCipher.from_environment(),
)


def _publish_research_terminal(operation_id: str, status: str) -> None:
    inputs = RESEARCH_RUN_INPUTS.get(operation_id)
    if not inputs:
        return
    owner_id = inputs.get("owner_id")
    topic_id = inputs.get("topic_id")
    if not isinstance(owner_id, str) or not isinstance(topic_id, str):
        return
    if inputs.get("run_mode") == "earnings_squad":
        row = EARNINGS_SQUAD_STATES.get(_squad_state_key(owner_id, topic_id)) or {}
        dossier_raw = row.get("dossier") if isinstance(row, Mapping) else None
        ver_id = dossier_raw.get("dossier_id") if isinstance(dossier_raw, Mapping) else None
        org_events = list(row.get("org_events") or []) if isinstance(row, Mapping) else []
        research_live_broker.publish_terminal(
            operation_id,
            operation_status=status,
            version_id=ver_id,
            progress={
                "org_events": org_events,
                "logical_status": "stopped" if status == "cancelled" else status,
                "current_operation_id": operation_id,
            },
        )
        return
    version = None
    if status == "completed":
        try:
            topic = research_topics.get(owner_id, topic_id)
            version = next(
                (
                    v
                    for v in reversed(topic.versions)
                    if v.created_by == "agent" and v.content.turns and operation_id in v.content.turns[-1].operation_ids
                ),
                None,
            )
        except TopicNotFound:
            version = None
    progress = build_progress(
        operation_id=operation_id,
        operation_status=status,
        inputs=inputs,
        checkpoint=inputs.get("runtime_checkpoint") or None,
        saved_turn=version.content.turns[-1] if version else None,
        version_id=version.version_id if version else None,
        after=0,
    )
    turn_id = (inputs.get('turn') or {}).get('turn_id')
    doc = TURN_RECORDS.get(turn_id) if turn_id else None
    if doc and doc['account_id'] == owner_id:
        progress.update(_turn_progress_fields(doc, status, version))
    research_live_broker.publish_terminal(
        operation_id,
        operation_status=status,
        version_id=version.version_id if version else None,
        progress=progress,
    )


def _release_terminal_reservation(operation_id: str, status: str) -> None:
    # A terminal operation alone does not establish whether submission occurred
    # or whether a provider charged it. Known-unsent paths release explicitly.
    _publish_research_terminal(operation_id, status)


operations.set_terminal_observer(_release_terminal_reservation)
market_data_settings = AccountMarketDataSettings(
    MARKET_DATA_CONFIGS,
    MarketCredentialCipher.from_environment(),
)
model_settings = AccountModelSettings(
    MODEL_CONFIGS,
    ModelCredentialCipher.from_environment(),
)
PLATFORM_SECRETS = build_repository(storage_config, "platform_secrets", value_loader=None)
PLATFORM_SECRET_AUDIT = build_repository(storage_config, "platform_secret_audit")
ADMIN_ELEVATIONS = build_repository(storage_config, "admin_elevations")
ADMIN_ATTEMPTS = build_repository(storage_config, "admin_attempts")
platform_secret_store = PlatformSecretStore(PLATFORM_SECRETS, PLATFORM_SECRET_AUDIT, platform_secret_cipher(), now=lifecycle_clock.now)
configure_platform_secrets(platform_secret_store)
admin_gate = AdminGate(OAUTH_IDENTITIES, ADMIN_ELEVATIONS, ADMIN_ATTEMPTS, lifecycle_clock.now)


def _store_challenge_operation_result(operation_id: str, challenge: ChallengeRecord) -> None:
    """Persist the immutable challenge version named by one terminal receipt."""
    CHALLENGE_OPERATION_RESULTS[operation_id] = challenge


def _commit_challenge_mutation(
    challenge_id: str,
    *,
    expected: ChallengeRecord,
    expected_turn: int,
    operation: Callable[[], None],
) -> None:
    """Commit one aggregate mutation only if its source snapshot is current.

    Provider work intentionally runs outside this lock. The short terminal
    section is serialized per challenge in memory and by a PostgreSQL
    transaction advisory lock in deployed runtimes. A loser fails closed
    rather than overwriting a sibling message, evidence, or confirmation.
    """
    def guarded() -> None:
        current = CHALLENGES.get(challenge_id)
        current_turn = CHALLENGE_TURNS.get(challenge_id)
        if current is None or current.content_hash != expected.content_hash or current_turn != expected_turn:
            # StorageConflictError crosses the repository callback boundary
            # unchanged; translate it to the public API contract outside that
            # boundary so PostgreSQL does not wrap it as a storage outage.
            raise StorageConflictError("Challenge aggregate version conflict.")
        operation()

    try:
        CHALLENGES.with_advisory_lock(f"challenge-mutation:{challenge_id}", guarded)
    except StorageConflictError as error:
        raise ApiProblem(
            409,
            "lifecycle_conflict",
            "Challenge changed while this operation was running; reload the current challenge and retry.",
        ) from error


def _remove_challenge_operation_result(operation_id: str, challenge: ChallengeRecord) -> None:
    stored = CHALLENGE_OPERATION_RESULTS.get(operation_id)
    if stored is not None and stored.content_hash == challenge.content_hash:
        CHALLENGE_OPERATION_RESULTS.delete(operation_id)


def _warn_if_research_timeout_mismatch(
    max_output_tokens: int | None,
    timeout_seconds: float | None,
    *,
    source: str,
) -> None:
    """Emit a non-blocking warning when high research output caps pair with short LLM timeouts."""
    import math
    if (
        type(max_output_tokens) is int
        and max_output_tokens >= 8192
        and isinstance(timeout_seconds, (int, float))
        and not isinstance(timeout_seconds, bool)
        and math.isfinite(timeout_seconds)
        and timeout_seconds < 240
    ):
        logging.getLogger(__name__).warning(
            "research_timeout_output_mismatch source=%s max_output_tokens=%s timeout_seconds=%s recommended_min_timeout=240",
            source,
            max_output_tokens,
            timeout_seconds,
        )


def _assert_runtime_ready() -> None:
    """Probe every external dependency required by the selected runtime."""
    if storage_config.mode is StorageMode.POSTGRES:
        try:
            SESSIONS.check_ready()
            ACCOUNTS.check_ready()
            AUTH_SESSIONS.check_ready()
            OAUTH_IDENTITIES.check_ready()
            MARKET_DATA_CONFIGS.check_ready()
            MODEL_CONFIGS.check_ready()
            CHALLENGE_OPERATION_RESULTS.check_ready()
            operations.store.check_ready()
        except Exception as error:
            raise RuntimeError("Persistent PostgreSQL state is not ready.") from error
    try:
        abuse_control.check_ready()
    except Exception as error:
        raise RuntimeError("Abuse-control state is not ready.") from error
    raw_max_output = os.environ.get("FORESIGHTNINE_RESEARCH_MAX_OUTPUT_TOKENS", "").strip()
    if raw_max_output:
        try:
            configured_max_output = int(raw_max_output)
        except ValueError:
            configured_max_output = None
        if configured_max_output is not None and configured_max_output >= 8192:
            raw_timeout = os.environ.get("FORESIGHTNINE_RESEARCH_LLM_TIMEOUT_SECONDS", "").strip()
            if not raw_timeout and os.environ.get("FORESIGHTNINE_RESEARCH_MODEL_PROTOCOL", "").strip() != "anthropic_messages":
                raw_timeout = os.environ.get("FORESIGHTNINE_LLM_TIMEOUT_SECONDS", "").strip()
            try:
                configured_timeout = float(raw_timeout or "20")
            except ValueError:
                configured_timeout = None
            _warn_if_research_timeout_mismatch(
                configured_max_output,
                configured_timeout,
                source="startup_config",
            )

NORMAL_CONFIRM_MINIMUM_TOTAL = 30
NORMAL_CONFIRM_MINIMUM_CRITICAL_SCORE = 3
NORMAL_CONFIRM_CRITICAL_CRITERIA = (
    "premise_clarity",
    "time_boundary",
    "causal_chain",
    "asset_transmission",
    "falsifiability",
)


def reset_state() -> None:
    operations.reset()
    research_live_broker.reset()
    RESEARCH_TOPICS.clear()
    RESEARCH_TOPIC_META.clear()
    RESEARCH_SOURCES.clear()
    RESEARCH_RUN_INPUTS.clear()
    RESEARCH_WORK.clear()
    TURN_STATUS.clear()
    TURN_RECORDS.clear()
    with _ACTIVE_SQUAD_LOCK:
        for entry in _ACTIVE_SQUAD_RUNS.values():
            orch = entry.get("orchestrator")
            if orch is not None and callable(getattr(orch, "cancel", None)):
                orch.cancel()
        _ACTIVE_SQUAD_RUNS.clear()
    EARNINGS_SQUAD_STATES.clear()
    EARNINGS_SQUAD_CHECKPOINTS.clear()
    SOURCE_RATE_LIMITS.clear()
    SEC_EVENTS_L1_RAW.clear()
    SEC_EVENTS_L2_SEMANTIC.clear()
    SEC_EVENTS_ANALYSIS_RESULTS.clear()
    THESIS_LEDGERS.clear()
    WATCH_SUBSCRIPTIONS.clear()
    DELTA_REVIEW_RUNS.clear()
    CHANGE_INBOX_ITEMS.clear()
    RADAR_SWEEP_RESULTS.clear()
    PEER_GROUPS.clear()
    PEER_COMPANY_SNAPSHOTS.clear()
    PEER_COMPARE_CACHE.clear()
    PEER_QUOTE_CACHE.clear()
    DEF14A_FACT_SNAPSHOTS.clear()
    BANK_DISCLOSURE_SNAPSHOTS.clear()
    GUIDANCE_CREDIBILITY_LEDGER.clear()
    GOVERNANCE_L2_CACHE.clear()
    RUNTIME_MAINTENANCE_LEASES.clear()
    CONTINUOUS_RESEARCH_SNAPSHOTS.clear()
    CONTINUOUS_RESEARCH_EVENTS.clear()
    CAPITAL_STORE.repository.clear()
    CAPITAL_PREVIEWS.clear()
    PORTFOLIO_SNAPSHOTS.clear()
    PORTFOLIO_DIAGNOSTICS.clear()
    SUPPLY_CHAIN_RELATIONS.clear()
    SUPPLY_CHAIN_READTHROUGHS.clear()
    with _ACTIVE_CALL_AUDIT_LOCK:
        for entry in _ACTIVE_CALL_AUDIT_RUNS.values():
            ev = entry.get("cancel_event")
            if ev is not None and callable(getattr(ev, "set", None)):
                ev.set()
        _ACTIVE_CALL_AUDIT_RUNS.clear()
        _V3A_SINGLEFLIGHT_MAP.clear()
    for _v3a_repo in (
        V3A_DOC_PARSED_FACTS,
        V3A_CALL_L2_EXTRACTIONS,
        V3A_SELLSIDE_EXTRACTIONS,
        V3A_VERBAL_COMMITMENT_LEDGER,
        V3A_ACCOUNT_COMPANY_INDEX,
        V3A_ENTITY_ALIASES,
        V3A_ACCOUNT_MANIFEST,
        V3A_CALL_AUDIT_STATES,
        SEC_10Q_REDLINE_CACHE,
    ):
        _v3a_repo.clear()
    abuse_control.reset()
    telemetry.reset()
    SESSIONS.clear()
    THESES.clear()
    CHALLENGES.clear()
    CHALLENGE_TURNS.clear()
    EVIDENCE.clear()
    WORLDLINES.clear()
    MARKET_MANIFESTS.clear()
    WORLDLINE_CHALLENGES.clear()
    ACCOUNTS.clear()
    AUTH_SESSIONS.clear()
    OAUTH_IDENTITIES.clear()
    BILLING_STATES.clear()
    BILLING_PURCHASES.clear()
    USAGE_LEDGER.clear()
    MARKET_DATA_CONFIGS.clear()
    MODEL_CONFIGS.clear()
    PLATFORM_SECRETS.clear()
    ADMIN_ELEVATIONS.clear()
    ADMIN_ATTEMPTS.clear()
    platform_secret_store.invalidate()
    CHALLENGE_OPERATION_RESULTS.clear()
    OPERATION_SESSIONS.clear()
    CHALLENGE_OPERATION_IDS.clear()
    _v3a_fast_cache_invalidate()


def _claim_maintenance_lease(task_name: str, *, ttl_seconds: float = 300.0, min_interval_seconds: float = 0.0) -> str | None:
    """Atomically claim a short-lived maintenance lease via ``RUNTIME_MAINTENANCE_LEASES``; returns ``holder_id`` or ``None``."""
    lease_key = f"lease:{task_name}"
    holder_id = f"pid:{os.getpid()}:{uuid4().hex[:8]}"

    def _try_claim() -> str | None:
        now_dt = lifecycle_clock.now()
        now_ts = now_dt.timestamp()
        existing = RUNTIME_MAINTENANCE_LEASES.get(lease_key)
        if isinstance(existing, Mapping):
            exp = float(existing.get("lease_expires_ts") or 0.0)
            last_done = float(existing.get("last_completed_ts") or 0.0)
            if exp > now_ts:
                return None
            if min_interval_seconds > 0 and last_done > 0 and (now_ts - last_done) < min_interval_seconds:
                return None
        RUNTIME_MAINTENANCE_LEASES.put(
            lease_key,
            {
                "task_name": task_name,
                "holder_id": holder_id,
                "claimed_at": now_dt.isoformat(),
                "lease_expires_ts": now_ts + max(30.0, float(ttl_seconds)),
                "last_completed_ts": existing.get("last_completed_ts") if isinstance(existing, Mapping) else None,
                "last_completed_at": existing.get("last_completed_at") if isinstance(existing, Mapping) else None,
                "last_processed_count": existing.get("last_processed_count") if isinstance(existing, Mapping) else None,
                "last_inbox_created": existing.get("last_inbox_created") if isinstance(existing, Mapping) else None,
                "last_duration_ms": existing.get("last_duration_ms") if isinstance(existing, Mapping) else None,
                "last_error": existing.get("last_error") if isinstance(existing, Mapping) else None,
            },
        )
        return holder_id

    claimed = RUNTIME_MAINTENANCE_LEASES.with_advisory_lock(f"maint:{task_name}", _try_claim)
    return str(claimed) if claimed else None


def _renew_maintenance_lease(task_name: str, holder_id: str, *, ttl_seconds: float = 300.0) -> bool:
    """Renew an active maintenance lease only if ``holder_id`` still owns it."""
    lease_key = f"lease:{task_name}"

    def _renew() -> bool:
        now_dt = lifecycle_clock.now()
        existing = RUNTIME_MAINTENANCE_LEASES.get(lease_key)
        if (not isinstance(existing, Mapping) or existing.get("holder_id") != holder_id
                or float(existing.get("lease_expires_ts") or 0) <= now_dt.timestamp()):
            return False
        updated = dict(existing)
        updated["lease_expires_ts"] = now_dt.timestamp() + max(30.0, float(ttl_seconds))
        updated["renewed_at"] = now_dt.isoformat()
        RUNTIME_MAINTENANCE_LEASES.put(lease_key, updated)
        return True

    try:
        return bool(RUNTIME_MAINTENANCE_LEASES.with_advisory_lock(f"maint:{task_name}", _renew))
    except Exception:
        return False


def _release_maintenance_lease(
    task_name: str,
    *,
    holder_id: str | None = None,
    completed: bool = True,
    stats: Mapping[str, Any] | None = None,
) -> None:
    lease_key = f"lease:{task_name}"

    def _release() -> None:
        now_dt = lifecycle_clock.now()
        existing = RUNTIME_MAINTENANCE_LEASES.get(lease_key)
        if holder_id is not None and isinstance(existing, Mapping):
            cur_holder = existing.get("holder_id")
            if cur_holder and cur_holder != holder_id:
                return  # Lease already taken over by a newer holder; never clobber!
        base = dict(existing) if isinstance(existing, Mapping) else {"task_name": task_name}
        base["lease_expires_ts"] = 0.0
        if completed:
            base["last_completed_ts"] = now_dt.timestamp()
            base["last_completed_at"] = now_dt.isoformat()
        if isinstance(stats, Mapping):
            for k_st in ("last_processed_count", "last_inbox_created", "last_duration_ms", "last_error"):
                if k_st in stats:
                    base[k_st] = stats[k_st]
        RUNTIME_MAINTENANCE_LEASES.put(lease_key, base)

    try:
        RUNTIME_MAINTENANCE_LEASES.with_advisory_lock(f"maint:{task_name}", _release)
    except Exception:
        pass


def _maybe_prune_document_blob_store() -> None:
    store = configured_blob_store()
    if store is None:
        return
    interval = float(os.environ.get("FORESIGHTNINE_DOCUMENT_STORE_PRUNE_INTERVAL_SECONDS", "21600") or "21600")
    holder_id = _claim_maintenance_lease("blob_store_prune", ttl_seconds=300.0, min_interval_seconds=max(0.0, interval))
    if not holder_id:
        return
    t0 = monotonic()
    try:
        max_bytes = int(os.environ.get("FORESIGHTNINE_DOCUMENT_STORE_MAX_BYTES", str(512 * 1024 * 1024)))
        max_age_days = float(os.environ.get("FORESIGHTNINE_DOCUMENT_STORE_MAX_AGE_DAYS", "30"))
        prune_document_blob_store(
            store,
            live_sha256s_fn=research_sources.live_blob_sha256s,
            max_age_seconds=max_age_days * 86400.0,
            max_total_bytes=max_bytes,
            min_orphan_age_seconds=3600.0,
        )
        _release_maintenance_lease(
            "blob_store_prune",
            holder_id=holder_id,
            completed=True,
            stats={"last_duration_ms": int((monotonic() - t0) * 1000), "last_error": None},
        )
    except Exception as exc:
        _release_maintenance_lease(
            "blob_store_prune",
            holder_id=holder_id,
            completed=False,
            stats={"last_duration_ms": int((monotonic() - t0) * 1000), "last_error": str(exc)[:300]},
        )


_CLEANUP_THROTTLE_LOCK = RLock()
_LAST_MIDDLEWARE_CLEANUP_TS = 0.0


def cleanup_expired_state() -> object:
    purge_expired_sessions(AUTH_SESSIONS, now=lifecycle_clock.now())
    durable_operation_sessions = operations.session_ids()
    active_session_ids = {
        durable_operation_sessions[operation_id]
        for operation_id in operations.active_operation_ids()
        if operation_id in durable_operation_sessions
    }
    report = cleanup_research_state(
        sessions=SESSIONS, theses=THESES, challenges=CHALLENGES,
        challenge_turns=CHALLENGE_TURNS, evidence=EVIDENCE, worldlines=WORLDLINES,
        market_manifests=MARKET_MANIFESTS,
        worldline_challenges=WORLDLINE_CHALLENGES, active_session_ids=active_session_ids,
        operations=operations, now=lifecycle_clock.now(), policy=retention_policy,
    )
    # Terminal operation status alone cannot establish that a provider request
    # was not submitted. Explicit known-unsent failure paths release their own
    # reservation; unknown or settled usage remains for reconciliation.
    active = operations.active_operation_ids()
    for operation_id in tuple(OPERATION_SESSIONS):
        if operation_id not in active:
            OPERATION_SESSIONS.pop(operation_id, None)
    for operation_id, _challenge in tuple(CHALLENGE_OPERATION_RESULTS.items_for_retention()):
        if operations.store.get_operation(operation_id) is None:
            CHALLENGE_OPERATION_RESULTS.delete(operation_id)
    for operation_id, _analysis in tuple(SEC_EVENTS_ANALYSIS_RESULTS.items_for_retention()):
        if operations.store.get_operation(operation_id) is None:
            SEC_EVENTS_ANALYSIS_RESULTS.delete(operation_id)
    research_live_broker.prune_expired()
    return report


def _cleanup_expired_state_throttled() -> object | None:
    """In-memory throttled cleanup at middleware boundary so steady-state HTTP traffic never blocks on DB maintenance."""
    global _LAST_MIDDLEWARE_CLEANUP_TS
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return cleanup_expired_state()
    now_m = monotonic()
    with _CLEANUP_THROTTLE_LOCK:
        if now_m - _LAST_MIDDLEWARE_CLEANUP_TS < 60.0:
            return None
        _LAST_MIDDLEWARE_CLEANUP_TS = now_m
    return cleanup_expired_state()


def _model_subjects(request: Request, session_id: str | None = None) -> tuple[str, ...]:
    client_ip = getattr(request.state, "client_ip", "0.0.0.0")
    # Keep a shared rolling 24-hour bucket in addition to per-IP/session
    # limits.  The provider call reservation is still idempotency keyed, so a
    # replay cannot consume the global daily allowance twice.
    subjects = ["global:daily", f"ip:{client_ip}"]
    retained_session = session_id or getattr(request.state, "session_id", None)
    if retained_session:
        subjects.append(f"session:{retained_session}")
    return tuple(subjects)


def _model_provider_for_request(request: Request, *, research: bool = False) -> tuple[LlmProvider, bool]:
    """Resolve an account-owned provider once, without mutating the global one."""
    authorization = request.headers.get("Authorization")
    if authorization is None:
        request.state.model_account = None
        request.state.personal_model = False
        return challenge_provider, False
    try:
        account, _ = authenticate_local(ACCOUNTS, AUTH_SESSIONS, authorization, now=lifecycle_clock.now())
    except LocalAuthError as error:
        # An explicitly supplied but invalid/expired credential must never turn
        # into an anonymous platform-model request.
        raise _local_auth_problem(error) from error
    return _model_provider_for_account(account, request, research=research)


def _model_provider_for_account_id(account_id: str, *, research: bool) -> tuple[LlmProvider, bool, Any]:
    """Request-less per-account provider resolver (safe for both HTTP routes and background lifespan sweeps)."""
    try:
        settings, resolved_config = model_settings.runtime_configuration(account_id)
    except ModelCredentialError as error:
        raise ApiProblem(error.status_code, error.code, error.message, retryable=error.status_code == 503, retry_after=30) from error
    if settings is None:
        if research:
            protocol = os.environ.get('FORESIGHTNINE_RESEARCH_MODEL_PROTOCOL', 'openai_chat_completions')
            if protocol == 'anthropic_messages':
                if not os.environ.get('FORESIGHTNINE_RESEARCH_LLM_CREDENTIAL_REVISION', '').strip():
                    raise ApiProblem(503, 'internal_error', 'Research credential revision is required for safe recovery.')
                try:
                    settings = OpenAICompatibleSettings.from_values(
                        base_url=os.environ.get('FORESIGHTNINE_RESEARCH_LLM_BASE_URL'),
                        model=os.environ.get('FORESIGHTNINE_RESEARCH_LLM_MODEL'),
                        api_key=os.environ.get('FORESIGHTNINE_RESEARCH_LLM_API_KEY'),
                        allowlist=os.environ.get('FORESIGHTNINE_RESEARCH_LLM_ALLOWED_HOSTS'))
                except ProviderFailure:
                    raise ApiProblem(503, 'internal_error', 'Research model configuration is unavailable.') from None
                return _messages_research_provider(settings), False, None
            if protocol != 'openai_chat_completions':
                raise ApiProblem(503, 'internal_error', 'Research model protocol is unsupported.')
        return challenge_provider, False, None
    if resolved_config.protocol in ('anthropic_messages', 'openai_responses') and not research:
        raise ApiProblem(422, 'invalid_request', 'This model protocol is available for research only.')
    return _personal_model_provider(settings, resolved_config, research=research), True, resolved_config


def _model_provider_for_account(account: LocalAccount, request: Request, *, research: bool) -> tuple[LlmProvider, bool]:
    request.state.model_account = account
    provider, is_personal, resolved_config = _model_provider_for_account_id(account.account_id, research=research)
    request.state.resolved_model_config = resolved_config
    request.state.personal_model = is_personal
    return provider, is_personal


def _personal_model_provider(settings: OpenAICompatibleSettings, config: StoredModelConfig, *, research: bool):
    if config.protocol == 'anthropic_messages':
        allowed = {url.strip().rstrip('/') for url in os.environ.get('FORESIGHTNINE_MESSAGES_PERSONAL_BASE_URL', '').split(',') if url.strip()}
        if allowed and settings.base_url not in allowed:
            raise ApiProblem(422, 'invalid_request', 'This Messages endpoint is outside the configured personal endpoint permissions.')
        if config.messages_options is None:
            raise ApiProblem(422, 'invalid_request', 'Configure the Messages version, authentication scheme and output limit in model settings.')
    if research and not settings.tools_verified:
        raise ApiProblem(422, 'invalid_request', 'Verify research tools for this model in model settings.')
    if config.protocol == 'openai_responses':
        from .openai_responses import OpenAIResponsesProvider
        return OpenAIResponsesProvider(settings)
    if config.protocol == 'anthropic_messages':
        from .anthropic_messages import AnthropicMessagesProvider
        from .openai_compatible import _llm_timeout_from_environment
        from .phase3 import ProviderPolicy
        options = config.messages_options
        policy = ProviderPolicy(max_output_tokens=options.max_tokens, timeout_seconds=_llm_timeout_from_environment())
        return AnthropicMessagesProvider(settings, policy, anthropic_version=options.version,
                                        auth_scheme=options.auth_scheme, max_tokens=options.max_tokens, effort=options.effort)
    return OpenAICompatibleLlmProvider(settings)


def _messages_research_provider(settings: OpenAICompatibleSettings) -> Any:
    from .anthropic_messages import AnthropicMessagesProvider
    from .phase3 import ProviderPolicy
    try:
        maximum = int(os.environ['FORESIGHTNINE_RESEARCH_MAX_OUTPUT_TOKENS'])
        version = os.environ['FORESIGHTNINE_MESSAGES_VERSION'].strip()
        auth = os.environ['FORESIGHTNINE_MESSAGES_AUTH_SCHEME'].strip()
        timeout = float(os.environ.get('FORESIGHTNINE_RESEARCH_LLM_TIMEOUT_SECONDS', '20'))
        import math
        if maximum <= 0 or not version or not auth or not math.isfinite(timeout) or not 0 < timeout <= 600:
            raise ValueError()
        if os.environ.get('FORESIGHTNINE_LLM_CAPABILITY_PROFILES', '').strip():
            from .anthropic_messages import _endpoint
            from .provider_capabilities import configured_profile
            profile = configured_profile(_endpoint(settings.base_url), settings.model, protocol='anthropic_messages')
            if not profile or profile.version != version or not (profile.native_tools and profile.continuation):
                raise ValueError()
            stream_enabled = profile.stream is True
        elif (os.environ.get('FORESIGHTNINE_MESSAGES_NATIVE_TOOLS') != 'true'
                or os.environ.get('FORESIGHTNINE_MESSAGES_CONTINUATION') != 'true'
                or os.environ.get('FORESIGHTNINE_MESSAGES_CAPABILITY_BASE_URL', '').rstrip('/') != settings.base_url
                or os.environ.get('FORESIGHTNINE_MESSAGES_CAPABILITY_MODEL') != settings.model
                or os.environ.get('FORESIGHTNINE_MESSAGES_CAPABILITY_VERSION') != version):
            raise ValueError()
        else:
            stream_enabled = os.environ.get('FORESIGHTNINE_MESSAGES_STREAM') == 'true'
    except (KeyError, ValueError, ProviderFailure):
        raise ApiProblem(503, 'internal_error', 'Messages research requires an explicit output limit, version, authentication scheme and native tools capability.') from None
    _warn_if_research_timeout_mismatch(maximum, timeout, source="messages_provider")
    try:
        return AnthropicMessagesProvider(settings, ProviderPolicy(max_output_tokens=maximum, timeout_seconds=timeout),
                                         anthropic_version=version, auth_scheme=auth, max_tokens=maximum,
                                         stream_enabled=stream_enabled)
    except ProviderFailure:
        raise ApiProblem(503, 'internal_error', 'Messages research configuration is invalid.') from None


def _reserve_model_call(request: Request, operation_id: str, *, session_id: str | None = None, token_budget: int | None,
                        provider_model: str | None = None) -> None:
    decision = abuse_control.model.reserve(operation_id, _model_subjects(request, session_id))
    if not decision.available:
        raise ApiProblem(
            503, "internal_error", "Abuse controls are temporarily unavailable.",
            retryable=True, retry_after=decision.retry_after or 1,
            details=[ErrorDetail(location="abuse_control", message="abuse_backend_unavailable")],
        )
    if not decision.allowed:
        raise ApiProblem(
            429, "quota_exceeded", "Model-call quota exceeded; retry later.",
            retryable=True, retry_after=decision.retry_after,
        )
    if token_budget == 0:
        # A deterministic local mock has no model usage and needs no ledger reservation.
        return
    # An authenticated account receives the same server-side token gate for
    # every provider call.  Anonymous sessions retain the legacy abuse-control
    # call quota and never create billing records.
    account = getattr(request.state, "model_account", None)
    if account is None:
        authorization = request.headers.get("Authorization")
        try:
            account, _ = authenticate_local(ACCOUNTS, AUTH_SESSIONS, authorization, now=lifecycle_clock.now())
        except LocalAuthError:
            account = None
    if account is not None and not getattr(request.state, "personal_model", False):
        reservation_id = f"model:{operation_id}"
        if token_budget is None:
            raise ApiProblem(
                503, "internal_error", "Unable to bound the account token reservation.",
                retryable=False,
                details=[ErrorDetail(location="billing", message="billing_reservation_unknown")],
            )
        try:
            billing_ledger.reserve(account.account_id, reservation_id, token_budget, now=lifecycle_clock.now(), provider_model=provider_model)
        except BillingError as error:
            raise ApiProblem(error.status_code, error.code, error.message, retryable=error.status_code in {502, 503}, retry_after=error.retry_after) from error
        request.state.billing_account_id = account.account_id
        request.state.billing_reservation_id = reservation_id
        request.state.billing_token_budget = token_budget


def _settle_model_call(request: Request, operation_id: str, total_tokens: int | None) -> None:
    account_id = getattr(request.state, "billing_account_id", None)
    reservation_id = getattr(request.state, "billing_reservation_id", f"model:{operation_id}")
    if not account_id:
        if total_tokens is not None:
            request.state.model_submission_started = False
        return
    if total_tokens is None:
        # Keep the reservation unresolved; never invent actual consumption.
        return
    try:
        actual_tokens = max(0, int(total_tokens))
        billing_ledger.settle(reservation_id, actual_tokens, now=lifecycle_clock.now())
        request.state.model_submission_started = False
    except BillingError as error:
        raise ApiProblem(error.status_code, error.code, error.message, retryable=error.status_code in {502, 503}, retry_after=error.retry_after) from error


def _release_model_call(request: Request) -> None:
    reservation_id = getattr(request.state, "billing_reservation_id", None)
    if reservation_id and not getattr(request.state, 'model_submission_started', False):
        billing_ledger.release(reservation_id, now=lifecycle_clock.now(), reverse_settled=True)


def _prepare_scenario_model_call(request: Request, operation_id: str, session_id: str | None,
                                 provider: Any, prompt: str, system: str) -> int | None:
    def remaining() -> int | None:
        account = getattr(request.state, 'model_account', None)
        if account is None or getattr(request.state, 'personal_model', False):
            return None
        return billing_ledger.snapshot(account.account_id, now=lifecycle_clock.now())['quota_remaining']
    ctx = ResearchExecutionContext(
        budget=ResearchExecutionBudget(None, None, None, float('inf')), cost_limited=False,
        ensure_running=lambda: None, cancel_event=lambda: None,
        reserve=lambda call_id, tokens: _reserve_model_call(request, call_id, session_id=session_id, token_budget=tokens),
        settle=lambda *_: None, reserve_search=lambda: None, entitlement_remaining=remaining)
    reservation, output_cap = ctx.prepare_model_call(provider, prompt, system)
    ctx.start_model(operation_id, reservation)
    return output_cap


def _generate_challenge_with_budget(provider: Any, request: Request, operation_id: str,
                                    session_id: str | None, challenge_input: ChallengeInput):
    if isinstance(provider, OpenAICompatibleLlmProvider):
        return provider.generate_challenge(challenge_input,
            prepare_call=lambda prompt, system: _prepare_scenario_model_call(request, operation_id, session_id, provider, prompt, system),
            on_submission=lambda: setattr(request.state, 'model_submission_started', True))
    if getattr(provider, 'name', None) == 'deterministic_mock':
        _reserve_model_call(request, operation_id, session_id=session_id, token_budget=0)
        return provider.generate_challenge(challenge_input)
    account = getattr(request.state, 'model_account', None)
    if account is not None and not getattr(request.state, 'personal_model', False):
        raise ProviderFailure('provider_budget_unknown', 'Provider output usage cannot be bounded.', retryable=False)
    _reserve_model_call(request, operation_id, session_id=session_id, token_budget=None)
    request.state.model_submission_started = True
    return provider.generate_challenge(challenge_input)


def _release_model_on_failure(
    request: Request,
    build_result: Callable[[str], tuple[BaseModel, str]],
) -> Callable[[str], tuple[BaseModel, str]]:
    """Release an accepted async reservation when its worker fails."""
    def wrapped(operation_id: str) -> tuple[BaseModel, str]:
        try:
            return build_result(operation_id)
        except BaseException as error:
            # Record only bounded internal categories, never provider text,
            # account identifiers, prompt content, or credentials.
            logging.getLogger(__name__).warning(
                "model_operation_failed kind=%s code=%s",
                type(error).__name__, error.code if isinstance(error, ProviderFailure) else "internal",
            )
            _release_model_call(request)
            raise
    return wrapped


def _reserve_search_call(request: Request) -> None:
    """Reserve one provider-search call before crossing the external boundary.

    The request middleware already enforces the per-IP/session sliding window.
    Reuse the provider-call quota as the daily budget so MCP search cannot be
    used to bypass the same public cost bound as challenge generation.
    """
    decision = abuse_control.model.reserve(f"search:{uuid4().hex}", _model_subjects(request))
    if not decision.available:
        raise ApiProblem(
            503, "internal_error", "Abuse controls are temporarily unavailable.",
            retryable=True, retry_after=decision.retry_after or 1,
            details=[ErrorDetail(location="abuse_control", message="abuse_backend_unavailable")],
        )
    if not decision.allowed:
        raise ApiProblem(
            429, "quota_exceeded", "Search-provider quota exceeded; retry later.",
            retryable=True, retry_after=decision.retry_after,
        )


def _bind_operation_session(operation_id: str, session_id: str | None) -> None:
    if session_id:
        OPERATION_SESSIONS[operation_id] = session_id


def _session_for_challenge(challenge_id: str) -> str | None:
    challenge = CHALLENGES.get(challenge_id)
    if challenge is None:
        return None
    thesis = THESES.get(challenge.thesis_id)
    return thesis.session_id if thesis is not None else None


app.add_middleware(
    CORSMiddleware,
    allow_origins=list(security_config.allowed_origins),
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "Last-Event-ID", "X-Captcha-Token", "X-Session-ID", ELEVATION_HEADER],
    max_age=600,
)
app.add_middleware(
    SecurityBoundaryMiddleware,
    config=security_config,
    abuse=abuse_control,
    captcha=lambda: captcha_verifier,
    resolver=trusted_proxy_resolver,
    cleanup=_cleanup_expired_state_throttled,
)


@app.middleware("http")
async def canonical_web_host(request: Request, call_next: Any) -> Response:
    """Keep the public apex as a path-preserving entry to the canonical app host."""
    host = request.headers.get("host", "").partition(":")[0].lower()
    if host in {"foresightnine.com", "www.foresightnine.com"}:
        target = urlunsplit(("https", "app.foresightnine.com", request.url.path, request.url.query, ""))
        return RedirectResponse(target, status_code=308, headers={"Cache-Control": "public, max-age=3600"})
    return await call_next(request)


@app.middleware("http")
async def model_config_test_content_type(request: Request, call_next: Any) -> Response:
    """Keep the no-body model probe compatible with the JSON-only boundary."""
    if (
        request.method == "POST"
        and request.url.path == "/v1/account/model-config/test"
        and "content-type" not in request.headers
    ):
        request.scope["headers"] = [
            *[(key, value) for key, value in request.scope["headers"] if key.lower() != b"content-type"],
            (b"content-type", b"application/json"),
        ]
    return await call_next(request)


def _metadata(payload: dict[str, Any], ref_id: str, label: str, source_type: str = "model_inference") -> dict[str, Any]:
    ref = SourceRef(ref_id=ref_id, source_type=source_type, label=label)
    refs = (ref,)
    hash_input = {"schema_version": "v1", "source_refs": [ref.model_dump(mode="json", exclude_none=True)], **payload}
    return {
        "schema_version": "v1",
        "created_at": lifecycle_clock.now(),
        "source_refs": refs,
        "content_hash": content_hash(hash_input),
    }


def _request_payload(model: BaseModel) -> dict[str, Any]:
    return model.model_dump(mode="json", exclude_none=True)


def _validate_request(model: BaseModel, contract: str) -> None:
    try:
        validate_payload(model, contract)
    except ContractViolation as error:
        raise ApiProblem(422, "validation_error", str(error)) from error


def _provider_name(provider: object, fallback: str) -> str:
    """Expose a stable capability label without serialising configuration or secrets."""
    name = getattr(provider, "name", None)
    return name if isinstance(name, str) and name else fallback


def _candidate_response(raw: object, provider_name: str) -> SearchCandidate:
    """Convert a provider's unverified candidate into canonical display-only data.

    A candidate cannot become evidence through this route.  The client must still
    show it to the user and submit a separately hashed EvidenceSubmissionRequest.
    """
    from .research_discovery import RedirectLead, normalize_search_lead
    try:
        lead = normalize_search_lead(raw)
    except RedirectLead:
        raise
    except (ProviderFailure, ValueError):
        raise ProviderFailure("search_response_invalid", "Search provider returned an invalid candidate.", retryable=False) from None
    title, url, excerpt = lead.title, lead.url, lead.excerpt
    publisher, published_at, independently_reviewable = lead.publisher, lead.published_at, lead.independently_reviewable
    if excerpt is None or independently_reviewable is None:
        raise ProviderFailure("search_response_invalid", "Search provider returned an invalid candidate.", retryable=False)
    retrieved_at = lifecycle_clock.now()
    hash_payload = {
        "search_provider": provider_name,
        "title": title,
        "url": url,
        "excerpt": excerpt,
        "publisher": publisher,
        "published_at": published_at.isoformat() if published_at else None,
        "retrieved_at": retrieved_at.isoformat(),
        "independently_reviewable": independently_reviewable,
    }
    return SearchCandidate(
        search_result_hash=content_hash(hash_payload),
        search_provider=provider_name,
        title=title,
        url=url,
        excerpt=excerpt,
        **({"publisher": publisher} if publisher is not None else {}),
        **({"published_at": published_at} if published_at is not None else {}),
        retrieved_at=retrieved_at,
        independently_reviewable=independently_reviewable,
    )


def _search_candidates(query: str, limit: int, request: Request) -> SearchCandidatesResponse:
    """Discover safe source candidates or return the explicit client fallback.

    Provider failures are intentionally surfaced as capability unavailability,
    not as fabricated citations and not as raw provider diagnostics.  Discovery
    is stateless and never fetches, stores, or promotes a selected URL.
    """
    provider_name = _provider_name(evidence_provider, "client-evidence-bundle")
    search = getattr(evidence_provider, "search", None)
    if not getattr(evidence_provider, "supports_project_search", False) or not callable(search):
        return SearchCandidatesResponse(
            schema_version="v1", provider=provider_name, project_search_available=False,
            fallback="client_bundle", candidates=[],
        )
    from .research_discovery import RedirectLead
    _reserve_search_call(request)
    try:
        candidates = []
        for item in search(query, limit=limit):
            try:
                candidates.append(_candidate_response(item, provider_name))
            except RedirectLead:
                continue
    except ProviderFailure:
        record_provider_failure(provider=provider_name, endpoint="/v1/search/candidates")
        return SearchCandidatesResponse(
            schema_version="v1", provider=provider_name, project_search_available=False,
            fallback="client_bundle", candidates=[],
        )
    return SearchCandidatesResponse(
        schema_version="v1", provider=provider_name, project_search_available=True,
        fallback="client_bundle", candidates=candidates,
    )


def _validate_provider_worldline_bundle(
    bundle: WorldlineBundle,
    *,
    challenge_id: str,
    expected_premise: str,
    expected_baseline_date: date,
    expected_horizon_end: date,
) -> None:
    """Fail closed before a typed provider result can cross into API state.

    Pydantic's ``model_copy`` deliberately permits unvalidated updates, so an
    ``isinstance`` check alone is not a provider boundary.  Re-run the
    canonical schema and every Phase 4 semantic gate before persisting any
    nested worldline, impact, reveal schedule, or probability assessment.
    """
    try:
        validate_payload(bundle, "WorldlineBundle")
        if bundle.challenge_id != challenge_id:
            raise ContractViolation("WorldlineBundle", ["bundle challenge_id must match the requested challenge"])
        for worldline in bundle.worldlines:
            validate_payload(worldline, "Worldline")
            if worldline.bundle_id != bundle.bundle_id:
                raise ContractViolation("WorldlineBundle", ["every worldline bundle_id must match the bundle_id"])
            if worldline.premise != expected_premise:
                raise ContractViolation("WorldlineBundle", ["every worldline premise must match the retained thesis"])
            if worldline.baseline_date != expected_baseline_date:
                raise ContractViolation("WorldlineBundle", ["every worldline baseline_date must match the requested API baseline"])
            if worldline.horizon_end != expected_horizon_end:
                raise ContractViolation("WorldlineBundle", ["every worldline horizon_end must match the requested horizon"])
        validate_worldline_bundle_semantics(bundle)
        validate_branch_probability_consistency(bundle.probability_assessments, bundle.worldlines)
    except Exception as error:
        # Do not let a typed-but-invalid result bypass the operation terminal
        # path or disclose provider/schema diagnostics to a client.
        raise ProviderFailure(
            "invalid_provider_output",
            "Worldline provider returned a result outside the accepted boundary.",
            retryable=False,
        ) from error


def _validate_provider_probability_assessment(
    assessment: ProbabilityAssessment,
    *,
    expected_worldline_id: str,
) -> None:
    """Re-validate typed probability output at the route boundary."""
    try:
        validate_payload(assessment, "ProbabilityAssessment")
        if assessment.worldline_id != expected_worldline_id:
            raise ContractViolation("ProbabilityAssessment", ["assessment worldline_id must match the requested worldline"])
        validate_probability_semantics(assessment)
    except Exception as error:
        raise ProviderFailure(
            "invalid_provider_output",
            "Probability provider returned a result outside the accepted boundary.",
            retryable=False,
        ) from error


def _mark_replay(response: Response, replayed: bool) -> None:
    response.headers["Idempotency-Replayed"] = "true" if replayed else "false"
    response.headers["Cache-Control"] = "no-store"


def _challenge_from_draft(
    draft: ChallengeDraft,
    *,
    operation_id: str,
    challenge_id: str,
    thesis_id: str,
    turn: int,
    status: str,
    private_evidence_declared: bool,
    provider: LlmProvider | None = None,
    personal_provider: bool = False,
) -> ChallengeRecord:
    payload = {
        "turn_id": deterministic_id("turn", f"{challenge_id}:{turn}"),
        "challenge_id": challenge_id,
        "thesis_id": thesis_id,
        "claims": list(draft.claims),
        "objections": list(draft.objections),
        "missing_evidence": list(draft.missing_evidence),
        "questions": list(draft.questions),
        "rubric_scores": [score.model_dump(mode="json", exclude_none=True) for score in draft.rubric_scores],
        "unresolved_issues": list(draft.unresolved_issues),
        "citation_ids": list(draft.citation_ids),
        "public_fact_citation_ids": list(draft.public_fact_citation_ids),
        "native_search_used": draft.native_search_used,
        "provenance": draft.provenance,
        "user_confirmation": "pending",
        "private_evidence_declared": private_evidence_declared,
        "status": status,
    }
    selected_provider = provider or challenge_provider
    source_id = "provider:account-openai-compatible" if personal_provider else f"provider:{selected_provider.name}"
    source_label = "Validated account-scoped OpenAI-compatible challenge draft" if personal_provider else "Validated adversarial challenge draft"
    result = ChallengeRecord(
        **_metadata(payload, source_id, source_label),
        **payload,
    )
    validate_payload(result, "ChallengeRecord")
    return result


def _raise_if_operation_cancelled(operation_id: str) -> None:
    if operations.cancel_event(operation_id).is_set():
        raise ProviderFailure("provider_cancelled", "Provider request was cancelled before state was committed.", retryable=True)


def _untrusted_evidence_text(items: tuple[EvidenceItem, ...]) -> tuple[str, ...]:
    """Every user/model-controlled evidence string is prompt-control checked."""
    return tuple(text for item in items for text in (item.title, item.excerpt, item.user_note, item.publisher or ""))


def _challenge_status(draft: ChallengeDraft) -> str:
    return "EVIDENCE_REQUIRED" if draft.missing_evidence or draft.unresolved_issues else "CHALLENGING"


def _error(status_code: int, error_code: str, message: str, request: Request, *, retryable: bool = False, details: list[ErrorDetail] | None = None, retry_after: int | None = None) -> JSONResponse:
    request_id = deterministic_id("request", f"{request.method}:{request.url.path}:{error_code}")
    payload = ErrorResponse(
        schema_version="v1",
        error_code=error_code,
        message=message,
        request_id=request_id,
        retryable=retryable,
        details=details or [],
    )
    validate_payload(payload, "ErrorResponse")
    response = JSONResponse(status_code=status_code, content=payload.model_dump(mode="json"))
    if status_code in {403, 429, 503}:
        response.headers["Retry-After"] = str(max(1, retry_after or 60))
    return response


@app.exception_handler(ApiProblem)
async def api_problem_handler(request: Request, error: ApiProblem) -> JSONResponse:
    # Provider reservations are created before the operation layer converts a
    # provider failure into ApiProblem. Releasing here is idempotent and avoids
    # failed requests holding account quota indefinitely.
    _release_model_call(request)
    return _error(
        error.status_code,
        error.error_code,
        error.message,
        request,
        retryable=error.retryable,
        details=error.details,
        retry_after=error.retry_after,
    )


@app.exception_handler(RequestValidationError)
async def request_validation_handler(request: Request, error: RequestValidationError) -> JSONResponse:
    if request.url.path.startswith("/v1/auth/") and any(item["loc"] == ("path", "provider") for item in error.errors()):
        return _error(400, "bad_request", "OAuth authorization request is unavailable.", request)
    details = [
        ErrorDetail(location="/".join(str(part) for part in item["loc"]), message=item["msg"])
        for item in error.errors()
    ]
    return _error(422, "validation_error", "Request failed strict contract validation.", request, details=details)


@app.exception_handler(ContractViolation)
async def contract_violation_handler(request: Request, error: ContractViolation) -> JSONResponse:
    _release_model_call(request)
    details = [ErrorDetail(location=error.contract, message=item) for item in error.errors]
    return _error(500, "contract_violation", "Generated response violated the canonical contract.", request, details=details)


@app.exception_handler(ProviderFailure)
async def provider_failure_handler(request: Request, error: ProviderFailure) -> JSONResponse:
    # Raw CLI/model diagnostics are intentionally not exposed or stored.
    _release_model_call(request)
    if error.code == "provider_request_rejected":
        from .research_diagnostics import log_provider_rejection

        log_provider_rejection("http_endpoint", error)
    return _error(
        503 if error.retryable else 400,
        "internal_error" if error.retryable else "bad_request",
        "Provider request could not produce an accepted result.",
        request,
        retryable=error.retryable,
        retry_after=15 if error.retryable else None,
    )


@app.exception_handler(Exception)
async def unhandled_error_handler(request: Request, error: Exception) -> JSONResponse:
    _release_model_call(request)
    return _error(500, "internal_error", "Internal operation failed without exposing sensitive detail.", request, retryable=True)


@app.get("/health", response_model=HealthResponse, response_model_exclude_none=True, responses=ERROR_RESPONSES, operation_id="health")
def health() -> HealthResponse:
    return HealthResponse(
        status="ok",
        provider=_provider_name(challenge_provider, "deterministic_mock"),
        search_provider=_provider_name(evidence_provider, "client-evidence-bundle"),
        project_search_available=bool(getattr(evidence_provider, "supports_project_search", False)),
        schema_version="v1",
        clock=clock.now(),
    )


@app.get("/readyz", include_in_schema=False)
def readyz(request: Request) -> JSONResponse:
    """Dependency readiness probe for the supervisor and deployment monitor."""
    try:
        _assert_runtime_ready()
    except Exception:
        return _error(503, "internal_error", "Required runtime dependencies are not ready.", request, retryable=True)
    return JSONResponse({"status": "ready"}, headers={"Cache-Control": "no-store"})


@app.get("/metrics", include_in_schema=False)
def metrics(request: Request) -> Response:
    """Expose fixed redacted counters only when local scraping is enabled."""
    if os.getenv("FORESIGHTNINE_METRICS_ENABLED", "false").strip().lower() not in {"1", "true", "yes"}:
        return _error(404, "not_found", "Not found.", request)
    return PlainTextResponse(
        telemetry.prometheus_text(),
        media_type="text/plain; version=0.0.4",
        headers={"Cache-Control": "no-store"},
    )


ANDROID_CERT_FINGERPRINT_PATTERN = __import__("re").compile(r"^(?:[0-9a-f]{2}:){31}[0-9a-f]{2}$", __import__("re").IGNORECASE)


@app.get("/.well-known/assetlinks.json", include_in_schema=False, response_model=None)
def android_asset_links() -> Response:
    """Serve the Android App Link declaration from deployment-owned values.

    An empty list is served when no release fingerprint is configured so a
    SPA fallback cannot masquerade as an App Link declaration; production
    values are injected only through the process environment.
    """
    import re as _re

    package = os.getenv("FORESIGHTNINE_ANDROID_APP_LINK_PACKAGE", "").strip()
    fingerprints = [
        value.strip().upper()
        for value in os.getenv("FORESIGHTNINE_ANDROID_APP_LINK_SHA256_CERT_FINGERPRINTS", "").split(",")
        if value.strip() and _re.fullmatch(r"(?:[0-9a-fA-F]{2}:){31}[0-9a-fA-F]{2}", value.strip())
    ]
    statements = (
        [
            {
                "relation": ["delegate_permission/common.handle_all_urls"],
                "target": {
                    "namespace": "android_app",
                    "package_name": package,
                    "sha256_cert_fingerprints": fingerprints,
                },
            }
        ]
        if package and fingerprints
        else []
    )
    return Response(
        content=json.dumps(statements, indent=2) + "\n",
        media_type="application/json",
        headers={"Cache-Control": "public, max-age=3600"},
    )


@app.post("/snapshots", include_in_schema=False)
def market_snapshots(
    request: MarketSnapshotRequest,
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> JSONResponse:
    """Serve the bounded client market runtime without exposing a vendor API."""
    provider_order = None
    provider_credentials: Mapping[str, str] = {}
    if authorization:
        account = _authenticated_account(authorization)
        try:
            provider_order, provider_credentials = market_data_settings.runtime(account.account_id)
        except MarketCredentialError as error:
            raise ApiProblem(error.status_code, error.code, error.message, retryable=error.status_code == 503, retry_after=30) from error
    return JSONResponse(build_snapshot_response(
        request,
        provider_order=provider_order,
        provider_credentials=provider_credentials,
    ))


def _local_auth_available() -> bool:
    return (
        os.getenv("FORESIGHTNINE_LOCAL_AUTH_MODE", "disabled").strip().lower() == "mock"
        and os.getenv("FORESIGHTNINE_ENV", "development").strip().lower() != "production"
    )


def _local_auth_problem(error: LocalAuthError) -> ApiProblem:
    return ApiProblem(error.status_code, error.error_code, error.message)


def _local_auth_unavailable() -> None:
    if not _local_auth_available():
        raise ApiProblem(503, "internal_error", "Local staging authentication is not enabled.", retryable=False)


@app.post("/v1/auth/local/register", include_in_schema=False, status_code=201)
def local_register(request: LocalRegisterRequest) -> JSONResponse:
    _local_auth_unavailable()
    try:
        result = register_local(
            ACCOUNTS,
            AUTH_SESSIONS,
            email=request.email,
            password=request.password,
            now=lifecycle_clock.now(),
        )
    except LocalAuthError as error:
        raise _local_auth_problem(error) from error
    return JSONResponse(result, status_code=201, headers={"Cache-Control": "no-store"})


@app.post("/v1/auth/local/login", include_in_schema=False)
def local_login(request: LocalRegisterRequest) -> JSONResponse:
    _local_auth_unavailable()
    try:
        result = login_local(
            ACCOUNTS,
            AUTH_SESSIONS,
            email=request.email,
            password=request.password,
            now=lifecycle_clock.now(),
        )
    except LocalAuthError as error:
        raise _local_auth_problem(error) from error
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


@app.post("/v1/auth/local/logout", include_in_schema=False)
def local_logout(authorization: str | None = Header(default=None, alias="Authorization")) -> JSONResponse:
    _local_auth_unavailable()
    try:
        _account, session = authenticate_local(ACCOUNTS, AUTH_SESSIONS, authorization, now=lifecycle_clock.now())
        logout_local(AUTH_SESSIONS, session)
    except LocalAuthError as error:
        raise _local_auth_problem(error) from error
    return JSONResponse({"logged_out": True}, headers={"Cache-Control": "no-store"})


@app.post("/v1/auth/logout", include_in_schema=False)
def logout_authenticated_session(authorization: str | None = Header(default=None, alias="Authorization")) -> JSONResponse:
    """Revoke any server-issued session, including an OAuth session."""

    try:
        _account, session = authenticate_local(ACCOUNTS, AUTH_SESSIONS, authorization, now=lifecycle_clock.now())
        logout_local(AUTH_SESSIONS, session)
    except LocalAuthError as error:
        raise _local_auth_problem(error) from error
    return JSONResponse({"logged_out": True}, headers={"Cache-Control": "no-store"})


@app.delete("/v1/auth/local/account", include_in_schema=False)
def local_delete_account(authorization: str | None = Header(default=None, alias="Authorization")) -> JSONResponse:
    _local_auth_unavailable()
    return delete_authenticated_account(authorization)


@app.delete("/v1/auth/account", include_in_schema=False)
def delete_authenticated_account(authorization: str | None = Header(default=None, alias="Authorization")) -> JSONResponse:
    """Delete a local or OAuth account and revoke every related session."""

    account = _authenticated_account(authorization)
    research_topics.delete_owner(account.account_id)
    research_sources.delete_owner(account.account_id)
    _delete_research_run_inputs(account.account_id)

    def remove_account():
        CAPITAL_STORE.delete_account(account.account_id)
        CAPITAL_PREVIEWS.delete(account.account_id)
        delete_local_account(ACCOUNTS, AUTH_SESSIONS, account, now=lifecycle_clock.now(), identities=OAUTH_IDENTITIES)
        market_data_settings.delete(account.account_id)
        model_settings.delete(account.account_id)

    try:
        CAPITAL_STORE.repository.with_advisory_lock("account_lifecycle:" + account.account_id, remove_account)
    except LocalAuthError as error:
        raise _local_auth_problem(error) from error
    return JSONResponse({"deleted": True}, headers={"Cache-Control": "no-store"})


def _delete_research_run_inputs(owner_id: str) -> None:
    for key, _ in owner_items(TURN_STATUS, owner_id):
        TURN_STATUS.delete(key)
    for repo in (RESEARCH_WORK, TURN_RECORDS, EARNINGS_SQUAD_STATES, EARNINGS_SQUAD_CHECKPOINTS,
                 THESIS_LEDGERS, WATCH_SUBSCRIPTIONS, CHANGE_INBOX_ITEMS, PEER_COMPARE_CACHE,
                 PEER_QUOTE_CACHE, CONTINUOUS_RESEARCH_SNAPSHOTS, CONTINUOUS_RESEARCH_EVENTS,
                 PORTFOLIO_SNAPSHOTS, PORTFOLIO_DIAGNOSTICS):
        for key, _record in list(account_items(repo, owner_id)):
            repo.delete(key)
    for key, _record in list(owner_items(RESEARCH_RUN_INPUTS, owner_id)):
        RESEARCH_RUN_INPUTS.delete(key)
    with _ACTIVE_SQUAD_LOCK:
        for key in [k for k in _ACTIVE_SQUAD_RUNS if k[0] == owner_id]:
            entry = _ACTIVE_SQUAD_RUNS.pop(key, None)
            if entry and entry.get("orchestrator") is not None:
                entry["orchestrator"].cancel()
    # V3a O(K) zero-residue account deletion under advisory lock + cancel active call audits
    with _ACTIVE_CALL_AUDIT_LOCK:
        for op_id in [oid for oid, info in _ACTIVE_CALL_AUDIT_RUNS.items() if info.get("account_id") == owner_id]:
            info = _ACTIVE_CALL_AUDIT_RUNS.pop(op_id, None)
            ev = info.get("cancel_event") if isinstance(info, Mapping) else None
            if ev is not None and callable(getattr(ev, "set", None)):
                ev.set()
        for sf_key in [k for k in _V3A_SINGLEFLIGHT_MAP if k[0] == owner_id]:
            _V3A_SINGLEFLIGHT_MAP.pop(sf_key, None)
    v3a_repo_map = {
        "v3a_doc_parsed_facts": V3A_DOC_PARSED_FACTS,
        "v3a_call_l2_extractions": V3A_CALL_L2_EXTRACTIONS,
        "v3a_sellside_extractions": V3A_SELLSIDE_EXTRACTIONS,
        "v3a_verbal_commitment_ledger": V3A_VERBAL_COMMITMENT_LEDGER,
        "v3a_account_company_index": V3A_ACCOUNT_COMPANY_INDEX,
        "v3a_entity_aliases": V3A_ENTITY_ALIASES,
        "v3a_call_audit_states": V3A_CALL_AUDIT_STATES,
    }
    m_key = f"v3a_man:{owner_id}"

    def _delete_v3a_manifest_keys() -> None:
        man = V3A_ACCOUNT_MANIFEST.get(m_key)
        if isinstance(man, Mapping) and isinstance(man.get("keys_by_collection"), Mapping):
            for coll, keys in man["keys_by_collection"].items():
                repo_obj = v3a_repo_map.get(str(coll))
                if repo_obj is not None and isinstance(keys, list):
                    for k in keys:
                        repo_obj.delete(str(k))
        V3A_ACCOUNT_MANIFEST.delete(m_key)
        V3A_ENTITY_ALIASES.delete(f"v3a_alias:{owner_id}")
        for repo_obj in v3a_repo_map.values():
            for k, _v in list(account_items(repo_obj, owner_id)):
                repo_obj.delete(k)

    V3A_ACCOUNT_MANIFEST.with_advisory_lock(m_key, _delete_v3a_manifest_keys)


@app.get(
    "/v1/auth/providers",
    response_model=OAuthProvidersResponse,
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
    operation_id="getOAuthProviders",
)
def oauth_providers() -> OAuthProvidersResponse:
    """Return only server-validated OAuth readiness metadata."""

    configured = oauth_foundation
    enabled = set(configured.supported_providers) if configured is not None else set()
    return OAuthProvidersResponse(
        providers=tuple(
            OAuthProviderReadiness(provider=provider, enabled=provider in enabled)
            for provider in SUPPORTED_PROVIDERS
        )
    )


@app.post(
    "/v1/auth/{provider}/start",
    response_model=OAuthAuthorizationResponse,
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
    operation_id="startOAuthAuthorization",
)
def start_oauth(provider: OAuthProviderName, request: OAuthStartRequest) -> OAuthAuthorizationResponse:
    """Create a short-lived PKCE authorization request without contacting a provider."""

    foundation = oauth_foundation
    if foundation is None:
        raise ApiProblem(400, "bad_request", "OAuth authorization is not available.")
    try:
        authorization = foundation.create_transaction(provider, request.return_uri)
    except (OAuthConfigurationError, OAuthTransactionError) as error:
        # The foundation messages are intentionally generic, but the route also
        # uses one fixed public message so configuration details never cross the API boundary.
        raise ApiProblem(400, "bad_request", "OAuth authorization request is unavailable.") from error
    return OAuthAuthorizationResponse(
        provider=authorization.provider,
        client_id=authorization.client_id,
        redirect_uri=authorization.redirect_uri,
        return_uri=authorization.return_uri,
        state=authorization.state,
        code_challenge=authorization.code_challenge,
        code_challenge_method="S256",
    )


def _oauth_identity_key(provider: str, subject: str) -> str:
    return f"oauth_identity_{sha256(f'{provider}\0{subject}'.encode('utf-8')).hexdigest()}"


def _oauth_account(identity: Any) -> LocalAccount:
    """Find or create an account for a provider-verified identity."""

    identity_key = _oauth_identity_key(identity.provider, identity.subject)
    existing_identity = OAUTH_IDENTITIES.get(identity_key)
    now = lifecycle_clock.now()
    if existing_identity is not None:
        account = ACCOUNTS.get(existing_identity.account_id)
        if account is None or account.deleted_at is not None:
            raise OAuthProviderError("OAuth identity account is unavailable")
        if existing_identity.email != identity.email:
            OAUTH_IDENTITIES.put(
                identity_key,
                existing_identity.model_copy(update={"email": identity.email, "updated_at": now}),
            )
        return account

    password_account = next(
        (
            account
            for _, account in ACCOUNTS.items()
            if account.email == identity.email and account.deleted_at is None
        ),
        None
    )
    if password_account is not None:
        # The provider has already verified control of this email address, so
        # the OAuth identity joins the existing password account instead of
        # creating a duplicate.  The link is recorded as its own identity row
        # and both credentials continue to authenticate the same account.
        record = OAuthIdentity(
            identity_id=identity_key,
            provider=identity.provider,
            subject=identity.subject,
            account_id=password_account.account_id,
            email=identity.email,
            created_at=now,
            updated_at=now,
        )
        OAUTH_IDENTITIES.put(identity_key, record)
        return password_account

    account = LocalAccount(
        account_id=f"account_{uuid4().hex}",
        email=identity.email,
        # This is an unusable sentinel, not a password hash. OAuth accounts
        # can only authenticate through the bound provider identity.
        password_digest=f"oauth_identity${secrets.token_urlsafe(48)}",
        created_at=now,
    )
    record = OAuthIdentity(
        identity_id=identity_key,
        provider=identity.provider,
        subject=identity.subject,
        account_id=account.account_id,
        email=identity.email,
        created_at=now,
        updated_at=now,
    )
    try:
        ACCOUNTS.put(account.account_id, account)
        OAUTH_IDENTITIES.put(identity_key, record)
    except Exception:
        ACCOUNTS.delete(account.account_id)
        OAUTH_IDENTITIES.delete(identity_key)
        raise
    return account


@app.get("/oauth/{provider}/start", include_in_schema=False)
def browser_oauth_start(
    provider: OAuthProviderName,
    return_uri: Annotated[str, Query(min_length=1, max_length=2048)],
) -> RedirectResponse:
    """Start a browser OAuth redirect using the same server-held PKCE state."""

    foundation = oauth_foundation
    if foundation is None:
        raise ApiProblem(400, "bad_request", "OAuth authorization is not available.")
    try:
        authorization = foundation.create_transaction(provider, return_uri)
        transaction = foundation.transaction_for_state(authorization.state)
    except (OAuthConfigurationError, OAuthTransactionError) as error:
        raise ApiProblem(400, "bad_request", "OAuth authorization request is unavailable.") from error
    return RedirectResponse(
        OAuthProviderClient.authorization_url(transaction),
        status_code=307,
        headers={"Cache-Control": "no-store"},
    )


@app.get("/oauth/callback", include_in_schema=False, response_model=None)
@app.get("/api/auth/callback/google", include_in_schema=False, response_model=None)
@app.get("/api/auth/callback/github", include_in_schema=False, response_model=None)
def browser_oauth_callback(
    code: Annotated[str | None, Query(max_length=4096)] = None,
    state: Annotated[str | None, Query(max_length=512)] = None,
    error: Annotated[str | None, Query(max_length=256)] = None,
) -> RedirectResponse | JSONResponse:
    """Complete a provider callback and redirect with a one-time opaque ticket."""

    def callback_redirect(return_uri: str, *, ticket: str | None = None) -> RedirectResponse:
        # The return URI came from the server-held transaction and was checked
        # against the allowlist before the provider redirect was constructed.
        # Remove reserved values if a deployment's allowlisted URI already has
        # them, then append only the fixed ticket/error result.
        parsed = urlsplit(return_uri)
        query = [(key, value) for key, value in parse_qsl(parsed.query, keep_blank_values=True) if key not in {"ticket", "error"}]
        query.append(("ticket", ticket) if ticket is not None else ("error", "oauth_callback_failed"))
        location = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode(query), ""))
        return RedirectResponse(
            location,
            status_code=303,
            headers={"Cache-Control": "no-store", "Pragma": "no-cache", "Referrer-Policy": "no-referrer"},
        )

    foundation = oauth_foundation
    if foundation is None:
        raise ApiProblem(400, "bad_request", "OAuth callback is not available.")
    if state is None:
        raise ApiProblem(400, "bad_request", "OAuth callback is unavailable.")
    transaction = None
    stage = "consume_state"
    try:
        transaction = foundation.consume_state(state)
        if error is not None or code is None:
            oauth_trace_logger.info(
                "oauth_callback_provider_result provider=%s has_error=%s has_code=%s",
                transaction.provider,
                error is not None,
                code is not None,
            )
            return callback_redirect(transaction.return_uri)
        stage = "token_exchange"
        access_token = oauth_provider_client.exchange_code(transaction, code)
        stage = "identity"
        provider_identity = oauth_provider_client.identity(transaction.provider, access_token)
        stage = "provider_match"
        if provider_identity.provider != transaction.provider:
            raise OAuthProviderError("OAuth provider identity mismatch")
        stage = "account"
        account = _oauth_account(provider_identity)
        stage = "ticket"
        ticket = foundation.issue_exchange_ticket(
            provider=provider_identity.provider,
            account_id=account.account_id,
            return_uri=transaction.return_uri,
        )
    except (OAuthTransactionError, OAuthProviderError, OAuthExchangeTicketError) as exception:
        oauth_trace_logger.warning(
            "oauth_callback_failed provider=%s stage=%s error_type=%s",
            transaction.provider if transaction is not None else "unknown",
            stage,
            type(exception).__name__,
        )
        if transaction is not None:
            return callback_redirect(transaction.return_uri)
        raise ApiProblem(400, "bad_request", "OAuth callback is unavailable.") from exception
    oauth_trace_logger.info("oauth_callback_ticket_issued provider=%s", provider_identity.provider)
    return callback_redirect(transaction.return_uri, ticket=ticket)


@app.post(
    "/v1/auth/oauth/exchange",
    response_model=OAuthSessionResponse,
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
    operation_id="exchangeOAuthTicket",
)
def exchange_oauth_ticket(request: OAuthTicketExchangeRequest, response: Response) -> OAuthSessionResponse:
    """Consume a callback ticket before issuing a local bearer session."""

    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    foundation = oauth_foundation
    if foundation is None:
        raise ApiProblem(400, "bad_request", "OAuth exchange is unavailable.")
    try:
        ticket = foundation.consume_exchange_ticket(request.ticket)
        account = ACCOUNTS.get(ticket.account_id)
        if account is None or account.deleted_at is not None:
            raise OAuthExchangeTicketError("OAuth exchange ticket is unavailable")
        if not any(
            identity.account_id == ticket.account_id and identity.provider == ticket.provider
            for _, identity in OAUTH_IDENTITIES.items()
        ):
            raise OAuthExchangeTicketError("OAuth exchange ticket is unavailable")
        session = issue_local_session(
            AUTH_SESSIONS,
            account,
            now=lifecycle_clock.now(),
            auth_mode="oauth",
            auth_provider=ticket.provider,
        )
        return OAuthSessionResponse(**{**session, "provider": ticket.provider})
    except OAuthExchangeTicketError as exception:
        raise ApiProblem(400, "bad_request", "OAuth exchange is unavailable.") from exception


def _authenticated_account_session(authorization: str | None) -> tuple[LocalAccount, LocalSession]:
    try:
        return authenticate_local(
            ACCOUNTS,
            AUTH_SESSIONS,
            authorization,
            now=lifecycle_clock.now(),
        )
    except LocalAuthError as error:
        raise _local_auth_problem(error) from error


def _authenticated_account(authorization: str | None) -> LocalAccount:
    account, _session = _authenticated_account_session(authorization)
    return account


register_capital_routes(
    app, authenticate=_authenticated_account, store=CAPITAL_STORE, previews=CAPITAL_PREVIEWS, errors=ERROR_RESPONSES,
)


app.include_router(
    create_admin_router(
        admin_gate,
        platform_secret_store,
        _authenticated_account_session,
        ApiProblem,
    ),
    include_in_schema=False,
)


@app.post("/v2/research/topics", response_model=ResearchTopic, status_code=201, include_in_schema=False)
def create_research_topic(request: ResearchInput, authorization: str | None = Header(default=None)) -> ResearchTopic:
    account = _authenticated_account(authorization)
    try:
        for source_id in request.source_ids:
            research_sources.get(account.account_id, source_id)
    except SourceNotFound as error:
        raise ApiProblem(404, "not_found", "Research source not found.") from error
    return research_topics.create(account.account_id, request)


def _fact_review_flags(fact: ResearchFact) -> dict[str, bool]:
    """Narrow lexical cues about a monetary fact's currency and scale; not source verification."""
    data = fact.model_dump(mode="json")
    flags: dict[str, bool] = {}
    if monetary_currency_unspecified(data):
        flags["currency_unspecified"] = True
    if monetary_currency_not_in_quotation(data):
        flags["currency_quote_missing"] = True
    if monetary_scale_not_in_quotation(data):
        flags["scale_quote_missing"] = True
    return flags


def _legacy_calculation_diagnostics(version):
    """Annotate a copy on read; never rewrite an immutable saved version."""
    flagged = {fact.fact_id: flags for fact in version.content.facts if (flags := _fact_review_flags(fact))}
    legacy = [legacy_percentage_difference_unit(item.model_dump(mode="json")) for item in version.content.calculations]
    if not flagged and not any(legacy):
        return version
    version = version.model_copy(deep=True)
    for fact in version.content.facts:
        for name, value in flagged.get(fact.fact_id, {}).items():
            setattr(fact, name, value)
    for item, is_legacy in zip(version.content.calculations, legacy):
        if is_legacy:
            item.legacy_unit_warning = "percentage_difference_requires_recalculation"
        if any(input_fact.fact_id in flagged for input_fact in item.inputs):
            item.input_status = "unverifiable"
    return version


def _version_source_hashes(version) -> dict[str, str]:
    content = version.content
    # Attached, unread sources have no historical citation to resolve. For used
    # sources a missing or ambiguous version binding cannot authorize old offsets.
    used = {f.source_id for f in content.facts}
    used.update(c.source_id for claim in content.claims for c in claim.citations)
    used.update(r.source_id for turn in content.turns for r in turn.read_ranges)
    used.update(sid for turn in content.turns for analysis in turn.market_analyses for sid in analysis.result["source_ids"])
    used.update(sid for artifact in [*content.charts, *content.tables] for sid in artifact.source_ids)
    hashes: dict[str, str] = {}
    for row in content.sources:
        sid, digest = row.get("source_id"), row.get("content_sha256")
        if isinstance(sid, str):
            hashes[sid] = digest if isinstance(digest, str) and hashes.get(sid, digest) == digest else ""
    for turn in content.turns:
        for review in turn.semantic_reviews:
            for item in review.evidence:
                if item.kind != 'source':
                    continue
                used.add(item.source_id)
                if hashes.get(item.source_id) != item.content_sha256:
                    hashes[item.source_id] = ""
    return {**dict.fromkeys(used, ""), **hashes}


def _can_read_version_source(source, cutoff, expected_hash: str | None) -> bool:
    return bool(source and source.permissions.display and not source.is_simulated
                and (expected_hash is None or expected_hash == source.content_sha256)
                and (cutoff is None or source.published_at is not None and source.published_at <= cutoff
                     and (source.revised_at is None or source.revised_at <= cutoff)))


def _version_reader(topic: ResearchTopic):
    # Different versions can bind different hashes of the same source.
    current = {}

    def read(version):
        hashes = _version_source_hashes(version)
        def can_display(source_id: str) -> bool:
            if source_id not in current:
                try:
                    current[source_id] = research_sources.get(topic.owner_id, source_id)
                except SourceNotFound:
                    current[source_id] = None
            return _can_read_version_source(current[source_id], topic.request.as_of, hashes.get(source_id))

        content = visible_answer_content(version.content, can_display)
        if content is not version.content:
            version = version.model_copy(update={"content": content})
        return _legacy_calculation_diagnostics(version)

    return read


def _topic_squad_metadata(owner_id: str, topic_id: str) -> dict[str, Any]:
    row = EARNINGS_SQUAD_STATES.get(_squad_state_key(owner_id, topic_id))
    if not isinstance(row, Mapping):
        return {}
    dossier_raw = row.get("dossier") if isinstance(row.get("dossier"), Mapping) else {}
    return {
        "run_mode": row.get("run_mode") or "earnings_squad",
        "squad_run_id": row.get("run_id"),
        "ticker": row.get("ticker") or dossier_raw.get("symbol"),
        "cik": row.get("cik") or dossier_raw.get("cik"),
    }


def _visible_topic(topic: ResearchTopic) -> ResearchTopic:
    read = _version_reader(topic)
    updates: dict[str, Any] = {"versions": [read(version) for version in topic.versions]}
    squad_meta = _topic_squad_metadata(topic.owner_id, topic.topic_id)
    if squad_meta:
        updates.update(squad_meta)
    return topic.model_copy(update=updates)


@app.get("/v2/research/topics", response_model=list[ResearchTopic], include_in_schema=False)
def list_research_topics(authorization: str | None = Header(default=None)) -> list[ResearchTopic]:
    account = _authenticated_account(authorization)
    return [_visible_topic(topic) for topic in research_topics.list(account.account_id)]


@app.get("/v2/research/topics/{topic_id}", response_model=ResearchTopic, include_in_schema=False)
def get_research_topic(topic_id: str, authorization: str | None = Header(default=None)) -> ResearchTopic:
    account = _authenticated_account(authorization)
    try:
        return _visible_topic(research_topics.get(account.account_id, topic_id))
    except TopicNotFound as error:
        raise ApiProblem(404, "not_found", "Research topic not found.") from error


@app.get("/v2/research/topics/{topic_id}/versions/{version_id}", include_in_schema=False)
def get_research_version(topic_id: str, version_id: str, authorization: str | None = Header(default=None)) -> dict:
    account = _authenticated_account(authorization)
    try:
        topic = research_topics.get(account.account_id, topic_id)
    except TopicNotFound as error:
        raise ApiProblem(404, "not_found", "Research topic not found.") from error
    version = next((v for v in topic.versions if v.version_id == version_id), None)
    if version is None:
        raise ApiProblem(404, "not_found", "Research version not found.")
    return _version_reader(topic)(version).model_dump(mode="json")


@app.get("/v2/research/topics/{topic_id}/versions/{version_id}/sources", include_in_schema=False)
def list_research_version_sources(topic_id: str, version_id: str, authorization: str | None = Header(default=None)) -> list[dict]:
    account = _authenticated_account(authorization)
    try:
        topic = research_topics.get(account.account_id, topic_id)
    except TopicNotFound as error:
        raise ApiProblem(404, "not_found", "Research topic not found.") from error
    version = next((item for item in topic.versions if item.version_id == version_id), None)
    if version is None:
        raise ApiProblem(404, "not_found", "Research version not found.")
    hashes = _version_source_hashes(version)
    result = []
    for source_id in version.source_ids:
        try:
            source = research_sources.get(account.account_id, source_id)
        except SourceNotFound:
            result.append({"source_id": source_id, "status": "unavailable"})
            continue
        if not _can_read_version_source(source, topic.request.as_of, hashes.get(source_id)):
            result.append({"source_id": source_id, "status": "unavailable"})
            continue
        metadata = source.model_dump(mode="json", exclude={"text", "owner_id", "url", "original_pdf_base64", "original_html_base64"})
        is_html = source.retrieval_method in _HTML_RETRIEVAL_METHODS
        has_orig = _has_retained_original(source)
        if source.retrieval_method in _PDF_RETRIEVAL_METHODS:
            metadata["original_pdf_available"] = has_orig
        if is_html:
            metadata["original_html_available"] = has_orig
        if source.retrieval_method in _BINARY_DOC_RETRIEVAL_METHODS:
            metadata["original_document_available"] = has_orig
        if pdf_text_spacing_suspect(source):
            metadata["pdf_text_spacing_warning"] = True
        if source.url:
            parts = urlsplit(str(source.url))
            metadata["url"] = urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
        metadata["status"] = "available"
        metadata["verification"] = "user_declared_not_verified"
        if is_html:
            metadata["extraction_disclosure"] = HTML_EXTRACTION_DISCLOSURE
        result.append(metadata)
    return result


@app.get("/v2/research/topics/{topic_id}/versions/{version_id}/sources/{source_id}/text", include_in_schema=False)
def get_research_version_source_text(topic_id: str, version_id: str, source_id: str,
                                     authorization: str | None = Header(default=None)) -> dict:
    """Read attached source text only when display and research cutoff permit it."""
    account = _authenticated_account(authorization)
    try:
        topic = research_topics.get(account.account_id, topic_id)
    except TopicNotFound as error:
        raise ApiProblem(404, "not_found", "Research topic not found.") from error
    version = next((item for item in topic.versions if item.version_id == version_id), None)
    if version is None:
        raise ApiProblem(404, "not_found", "Research version not found.")
    if source_id not in version.source_ids:
        raise ApiProblem(404, "not_found", "Research source not found.")
    try:
        source = research_sources.get(account.account_id, source_id)
    except SourceNotFound as error:
        raise ApiProblem(404, "not_found", "Research source not found.") from error
    if not _can_read_version_source(source, topic.request.as_of, _version_source_hashes(version).get(source_id)):
        raise ApiProblem(403, "invalid_request", "Source text is not available for this research version.")
    return {"source_id": source.source_id, "text": source.text, "content_sha256": source.content_sha256}


@app.get("/v2/research/sources/{source_id}/text", include_in_schema=False)
def get_research_source_text_owner_scoped(
    source_id: str,
    topic_id: str | None = Query(default=None),
    authorization: str | None = Header(default=None),
) -> dict:
    """Owner-scoped source text fallback for locked Topics, cross-Topic/cross-quarter ReaderPanel inspection."""
    account = _authenticated_account(authorization)
    try:
        source = research_sources.get(account.account_id, source_id)
    except SourceNotFound as error:
        raise ApiProblem(404, "not_found", "Research source not found.") from error
    if not source.permissions.display:
        raise ApiProblem(403, "invalid_request", "Source text is not permitted for display.")
    if topic_id:
        try:
            topic = research_topics.get(account.account_id, topic_id)
        except TopicNotFound as error:
            raise ApiProblem(404, "not_found", "Research topic not found.") from error
        if not _can_read_version_source(source, topic.request.as_of, None):
            raise ApiProblem(403, "invalid_request", "Source text is outside this topic's as-of cutoff or display rules.")
    prov = source.provenance if isinstance(source.provenance, Mapping) else {}
    doc_pages = prov.get("document_pages") if isinstance(prov.get("document_pages"), Mapping) else None
    return {
        "source_id": source.source_id,
        "title": source.title,
        "retrieval_method": source.retrieval_method,
        "permissions": source.permissions.model_dump(mode="json"),
        "obtained_at": source.obtained_at.isoformat(),
        "original_available": _has_retained_original(source),
        "text": source.text,
        "content_sha256": source.content_sha256,
        "document_pages": doc_pages,
    }


@app.get("/v2/research/topics/{topic_id}/versions/{version_id}/export", response_model=ResearchFullExport, include_in_schema=False)
def export_research_version(topic_id: str, version_id: str, authorization: str | None = Header(default=None)) -> ResearchFullExport:
    account = _authenticated_account(authorization)
    try:
        topic = research_topics.get(account.account_id, topic_id)
    except TopicNotFound as error:
        raise ApiProblem(404, "not_found", "Research topic not found.") from error
    version = next((v for v in topic.versions if v.version_id == version_id), None)
    if version is None:
        raise ApiProblem(404, "not_found", "Research version not found.")
    source_ids = set(topic.request.source_ids) | set(version.source_ids)
    # All source references in stored content must be authorized. A reference
    # to a missing or another account's source fails closed.
    for row in version.content.sources:
        if isinstance(row, dict) and isinstance(row.get("source_id"), str):
            source_ids.add(row["source_id"])
    source_ids.update(fact.source_id for fact in version.content.facts)
    source_ids.update(citation.source_id for claim in version.content.claims for citation in claim.citations)
    source_ids.update(item.source_id for turn in version.content.turns for item in turn.read_ranges)
    evidence = AnswerEvidence(version.content)
    answer_sources = {sid for analysis in evidence.analyses.values() for sid in analysis.result["source_ids"]}
    try:
        for turn in version.content.turns:
            for part in turn.question_parts:
                for ref in part_references(part):
                    answer_sources.update(evidence.source_ids(ref))
    except KeyError as error:
        raise ApiProblem(403, "invalid_request", "A research answer references unavailable evidence.") from error
    answer_sources.update(item.source_id for turn in version.content.turns
                          for review in turn.semantic_reviews for item in review.evidence if item.kind == 'source')
    source_ids.update(answer_sources)
    chart_source_ids: set[str] = set()
    for chart in version.content.charts:
        chart_source_ids.update(chart.source_ids)
        for chart_series in chart.series:
            for point in chart_series.points:
                chart_source_ids.add(point.provenance.source_id)
    source_ids.update(chart_source_ids)
    table_source_ids = {source_id for table in version.content.tables for source_id in table.source_ids}
    table_source_ids.update(cell.provenance.source_id for table in version.content.tables
                            for row in table.rows for cell in row.cells.values() if cell.provenance)
    source_ids.update(table_source_ids)
    sources = []
    hashes = _version_source_hashes(version)
    try:
        for source_id in sorted(source_ids):
            source = research_sources.get(account.account_id, source_id)
            if not source.permissions.export:
                raise ApiProblem(403, "invalid_request", "A research source is not permitted for export.")
            if not _can_read_version_source(source, topic.request.as_of, hashes.get(source_id)):
                if source_id in hashes or source_id in answer_sources | table_source_ids | chart_source_ids:
                    raise ApiProblem(403, "invalid_request", "A research source is unavailable for display in this version.")
                # An attached but unused source contributes no text or findings.
                sources.append({"source_id": source_id, "status": "unavailable"})
                continue
            metadata = source.model_dump(mode="json", exclude={"text", "owner_id", "url", "original_pdf_base64", "original_html_base64"})
            if pdf_text_spacing_suspect(source):
                metadata["pdf_text_spacing_warning"] = True
            if source.url:
                parts = urlsplit(str(source.url))
                metadata["url"] = urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
            metadata["verification"] = "user_declared_not_verified"
            if source.retrieval_method in _HTML_RETRIEVAL_METHODS:
                metadata["extraction_disclosure"] = HTML_EXTRACTION_DISCLOSURE
            sources.append(metadata)
    except SourceNotFound as error:
        raise ApiProblem(403, "invalid_request", "A research source is unavailable for export.") from error
    return ResearchFullExport(topic_id=topic_id, generated_at=lifecycle_clock.now(), request=topic.request,
                              version=_legacy_calculation_diagnostics(version), source_provenance=sources)


@app.get("/v2/research/topics/{topic_id}/versions/{version_id}/export/metadata",
         response_model=ResearchMetadataExport, include_in_schema=False)
def export_research_metadata(topic_id: str, version_id: str,
                             authorization: str | None = Header(default=None)) -> ResearchMetadataExport:
    account = _authenticated_account(authorization)
    try:
        topic = research_topics.get(account.account_id, topic_id)
    except TopicNotFound as error:
        raise ApiProblem(404, "not_found", "Research version not found.") from error
    version = next((item for item in topic.versions if item.version_id == version_id), None)
    if version is None:
        raise ApiProblem(404, "not_found", "Research version not found.")
    return ResearchMetadataExport(topic_id=topic.topic_id, version_id=version.version_id,
        parent_version_id=version.parent_version_id, version_created_at=version.created_at,
        generated_at=lifecycle_clock.now(), as_of=topic.request.as_of, review=version.review,
        created_by=version.created_by, tracked_source_count=len(set(topic.request.source_ids) | set(version.source_ids)),
        fact_count=len(version.content.facts), claim_count=len(version.content.claims),
        calculation_count=len(version.content.calculations), gap_count=len(version.content.gaps),
        turn_count=len(version.content.turns))


_CALCULATION_COMPUTED_FIELDS = {"input_status", "legacy_unit_warning", "result_status"}
_FACT_COMPUTED_FIELDS = {"currency_quote_missing", "scale_quote_missing", "currency_unspecified"}


def _fact_identity(fact: ResearchFact) -> dict:
    return fact.model_dump(mode="json", exclude=_FACT_COMPUTED_FIELDS)


def _calculation_identity(calculation: ResearchCalculation) -> dict:
    return calculation.model_dump(mode="json", exclude=_CALCULATION_COMPUTED_FIELDS)


@app.post("/v2/research/topics/{topic_id}/versions/{version_id}/restore", response_model=ResearchTopic, status_code=201, include_in_schema=False)
def restore_research_version(topic_id: str, version_id: str, request: VersionRestoreInput,
                             authorization: str | None = Header(default=None)) -> ResearchTopic:
    """Append a copy of an earlier version (for example a replaced answer) as the newest version.

    The server copies the stored content, so verification records survive; history only grows.
    """
    account = _authenticated_account(authorization)
    try:
        topic = research_topics.get(account.account_id, topic_id)
    except TopicNotFound as error:
        raise ApiProblem(404, "not_found", "Research topic not found.") from error
    source = next((item for item in topic.versions if item.version_id == version_id), None)
    if source is None:
        raise ApiProblem(404, "not_found", "Research version not found.")
    if _topic_has_active_run(account.account_id, topic_id):
        raise ApiProblem(409, "lifecycle_conflict", "Stop the running research before restoring a version.")
    head = topic.versions[-1]
    if head.version_id != request.parent_version_id:
        raise ApiProblem(409, "lifecycle_conflict", "Research changed; reload before restoring.")
    number = topic.versions.index(source) + 1
    try:
        updated = research_topics.add_version(account.account_id, topic_id, VersionInput(
            parent_version_id=head.version_id, content=source.content, review="draft", note=f"恢复为 v{number} 的内容"),
            created_by="user")
    except TopicVersionConflict as error:
        raise ApiProblem(409, "lifecycle_conflict", "Research changed; reload before restoring.") from error
    return _visible_topic(updated)


@app.post("/v2/research/topics/{topic_id}/versions", response_model=ResearchTopic, status_code=201, include_in_schema=False)
def create_research_version(topic_id: str, request: VersionInput, authorization: str | None = Header(default=None)) -> ResearchTopic:
    account = _authenticated_account(authorization)
    try:
        topic = research_topics.get(account.account_id, topic_id)
        previous = topic.versions[-1]
        if previous.version_id != request.parent_version_id:
            raise TopicVersionConflict()
        # A user may change findings, facts, and calculations, but an edited
        # item must not masquerade as an untouched model extraction. Turns,
        # source inventory, leads and gaps are server-produced records.
        content = request.content.model_copy(deep=True)
        before = previous.content
        if "sources" not in request.content.model_fields_set:
            content.sources = deepcopy(before.sources)
        if (content.turns != before.turns or content.sources != before.sources or
                content.source_candidates != before.source_candidates or content.gaps != before.gaps or
                content.charts != before.charts or content.tables != before.tables):
            raise ApiProblem(422, "invalid_request", "Server-produced research records cannot be edited.")
        allowed_sources = set(previous.source_ids)
        loaded: dict[str, ResearchSource] = {}

        def usable_source(source_id: str, message: str) -> ResearchSource:
            if source_id not in allowed_sources:
                raise ApiProblem(422, "invalid_request", message)
            try:
                if source_id not in loaded:
                    loaded[source_id] = research_sources.get(account.account_id, source_id)
                source = loaded[source_id]
                if (source.is_simulated or not source.permissions.display or topic.request.as_of is not None and
                        (source.published_at is None or source.published_at > topic.request.as_of or
                         (source.revised_at is not None and source.revised_at > topic.request.as_of))):
                    raise ValueError("Source availability at the research cutoff is not established.")
            except (SourceNotFound, ValueError) as error:
                raise ApiProblem(422, "invalid_request", message) from error
            return source

        def check_span(source_id: str, quotation: str, start: int, end: int, message: str) -> None:
            source = usable_source(source_id, message)
            if not quotation.strip() or end > len(source.text) or source.text[start:end] != quotation:
                raise ApiProblem(422, "invalid_request", message)

        # Findings: unchanged claims pass untouched; changed ones are rechecked and marked.
        claim_ids = [claim.claim_id for claim in content.claims]
        if len(claim_ids) != len(set(claim_ids)):
            raise ApiProblem(422, "invalid_request", "Research findings or their citations are invalid.")
        parent_claims = {claim.claim_id: claim for claim in before.claims}
        id_map: dict[str, str] = {}
        claims = []
        changed_claims = []
        for claim in content.claims:
            original = parent_claims.get(claim.claim_id)
            if original is not None and claim == original:
                claims.append(original.model_copy(deep=True))
                continue
            for citation in claim.citations:
                check_span(citation.source_id, citation.quotation, citation.location.character_start,
                           citation.location.character_end, "Citation must match an attached, displayable, time-eligible source.")
            if original is None:
                id_map[claim.claim_id] = "claim-" + uuid4().hex
            saved = claim.model_copy(update={"claim_id": id_map.get(claim.claim_id, claim.claim_id),
                                             "turn_id": original.turn_id if original is not None else None,
                                             "edited_by_user": True, "scenario_calculation": None})
            claims.append(saved)
            changed_claims.append(saved)
        final_ids = {claim.claim_id for claim in claims}
        for claim in changed_claims:
            claim.challenges_claim_ids = [id_map.get(item, item) for item in claim.challenges_claim_ids]
            if any(item not in final_ids or item == claim.claim_id for item in claim.challenges_claim_ids):
                raise ApiProblem(422, "invalid_request", "A challenged finding must be another existing finding.")
        content.claims = claims

        fact_ids = [fact.fact_id.strip() for fact in content.facts]
        if len(fact_ids) != len(set(fact_ids)):
            raise ApiProblem(422, "invalid_request", "Research fact identifiers must be unique.")
        parent_facts = {fact.fact_id: fact for fact in before.facts}
        facts = []
        for fact in content.facts:
            original = parent_facts.get(fact.fact_id)
            if original is not None and _fact_identity(fact) == _fact_identity(original):
                facts.append(original.model_copy(deep=True))
                continue
            try:
                numeric = NumericFact.model_validate({"fact_id": fact.fact_id, "value": fact.value, "unit": fact.unit,
                                                      "currency": fact.currency, "period": fact.period})
            except ValidationError as error:
                raise ApiProblem(422, "invalid_request", "Research fact value, unit, currency, or period is invalid.") from error
            if len(fact.label) > 300 or len(fact.quotation) > 1000 or len(fact.source_id) > 100:
                raise ApiProblem(422, "invalid_request", "Research fact provenance is invalid.")
            if (fact.location.character_start != fact.character_start or fact.location.character_end != fact.character_end):
                raise ApiProblem(422, "invalid_request", "Research fact location is inconsistent.")
            check_span(fact.source_id, fact.quotation, fact.character_start, fact.character_end,
                       "Research fact must use an attached, displayable, time-eligible real source.")
            quote_has_value = (numeric.value in _quoted_numbers(fact.quotation) or
                               _directional_negative_percent(numeric.value, numeric.unit, fact.quotation) or
                               _directional_negative_amount(numeric.value, numeric.unit, fact.quotation, numeric.currency))
            saved = fact.model_copy(update={
                "turn_id": original.turn_id if original is not None else None,
                # Consistency records are server-derived and must never survive
                # an edit or be accepted from a newly supplied fact.
                "quotation_match": original.quotation_match if original is not None else None,
                "table_alignment_unverified": original.table_alignment_unverified if original is not None else None,
                "table_structure_alignment": None,
                "xbrl_source_consistency": None,
                "verification": ("user_edited_not_independently_verified" if quote_has_value
                                 else "user_edited_value_not_in_quotation")})
            data = saved.model_dump(mode="json")
            saved.currency_unspecified = True if monetary_currency_unspecified(data) else None
            saved.currency_quote_missing = True if (
                (not is_percent_unit(saved.unit) and table_currency_quote_missing(saved.currency, saved.quotation)) or
                monetary_currency_not_in_quotation(data)) else None
            saved.scale_quote_missing = True if monetary_scale_not_in_quotation(data) else None
            facts.append(saved)
        content.facts = facts

        calculation_ids = [item.calculation_id for item in content.calculations]
        if len(calculation_ids) != len(set(calculation_ids)):
            raise ApiProblem(422, "invalid_request", "Research calculation identifiers must be unique.")
        parent_calculations = {item.calculation_id: item for item in before.calculations}
        calculations = []
        for calculation in content.calculations:
            original = parent_calculations.get(calculation.calculation_id)
            if original is not None and _calculation_identity(calculation) == _calculation_identity(original):
                calculations.append(original.model_copy(deep=True))
                continue
            calculations.append(calculation.model_copy(update={
                "turn_id": original.turn_id if original is not None else None, "legacy_unit_warning": None,
                "authorship": "user", "verification": "user_edited_not_independently_verified"}))
        fact_rows = [fact.model_dump(mode="json") for fact in content.facts]
        for entry in calculations:
            entry.input_status = calculation_input_status(entry.model_dump(mode="json"), fact_rows)
        content.calculations = calculations
        invalidate_edited_answers(before, content)
        existing = {row.get("source_id") for row in content.sources}
        for sid, source in loaded.items():
            if sid not in existing:
                content.sources.append({"source_id": sid, "content_sha256": source.content_sha256})
        return _visible_topic(research_topics.add_version(account.account_id, topic_id, request.model_copy(update={"content": content})))
    except TopicNotFound as error:
        raise ApiProblem(404, "not_found", "Research topic not found.") from error
    except TopicVersionConflict as error:
        raise ApiProblem(409, "lifecycle_conflict", "Research topic has changed; reload before saving.") from error


@app.post("/v2/research/topics/{topic_id}/sources", response_model=ResearchTopic, status_code=201, include_in_schema=False)
def attach_research_sources(topic_id: str, request: AttachSourcesInput, authorization: str | None = Header(default=None)) -> ResearchTopic:
    account = _authenticated_account(authorization)
    try:
        topic = research_topics.get(account.account_id, topic_id)
        for source_id in request.source_ids:
            research_sources.get(account.account_id, source_id)
        previous = topic.versions[-1]
        return _visible_topic(research_topics.add_version(account.account_id, topic_id, VersionInput(
            parent_version_id=request.parent_version_id, content=previous.content,
            review="draft", note=previous.note), source_ids=request.source_ids))
    except (TopicNotFound, SourceNotFound) as error:
        raise ApiProblem(404, "not_found", "Research topic or source not found.") from error
    except TopicVersionConflict as error:
        raise ApiProblem(409, "lifecycle_conflict", "Research topic has changed; reload before saving.") from error
    except ValueError as error:
        raise ApiProblem(422, "invalid_request", str(error)) from error


def _reject_unconfirmable_fact(topic_id: str, request: ConfirmDirectionRequest, authorization: str | None) -> ResearchTopic:
    """Direction and table confirmation need legacy table metadata that native facts never carry."""
    account = _authenticated_account(authorization)
    try:
        topic = research_topics.get(account.account_id, topic_id)
    except TopicNotFound as error:
        raise ApiProblem(404, "not_found", "Research topic not found.") from error
    if topic.versions[-1].version_id != request.parent_version_id:
        raise ApiProblem(409, "lifecycle_conflict", "Research topic has changed; reload before saving.")
    raise ApiProblem(422, "invalid_request", "This figure has no table metadata to confirm.")


@app.post("/v2/research/topics/{topic_id}/facts/confirm-direction", response_model=ResearchTopic,
          status_code=201, include_in_schema=False)
def confirm_research_direction(topic_id: str, request: ConfirmDirectionRequest,
                               authorization: str | None = Header(default=None)) -> ResearchTopic:
    return _reject_unconfirmable_fact(topic_id, request, authorization)


@app.post("/v2/research/topics/{topic_id}/facts/confirm-table", response_model=ResearchTopic,
          status_code=201, include_in_schema=False)
def confirm_research_table(topic_id: str, request: ConfirmDirectionRequest,
                           authorization: str | None = Header(default=None)) -> ResearchTopic:
    return _reject_unconfirmable_fact(topic_id, request, authorization)


def _research_calculation_inputs(content: ResearchContent, fact_ids: list[str]) -> list[dict]:
    """Resolve version-owned inputs and apply the same checks for both actions."""
    facts = []
    for fact_id in fact_ids:
        candidates = [fact for fact in content.facts if fact.fact_id == fact_id]
        if len(candidates) != 1:
            raise ApiProblem(422, "invalid_request", "Calculation input facts are missing or ambiguous.")
        fact = candidates[0].model_dump(mode="json")
        if fact.get("verification") == "user_edited_value_not_in_quotation":
            raise ApiProblem(422, "invalid_request", "The fact's source quotation requires review before calculation.")
        if currency_value_conflict(fact.get("currency"), fact.get("value"), fact.get("quotation")):
            raise ApiProblem(422, "invalid_request", "Currency and quoted value require review before calculation.")
        if monetary_currency_unspecified(fact):
            raise ApiProblem(422, "invalid_request", "The monetary fact's currency is unspecified; review it before calculation.")
        if monetary_currency_not_in_quotation(fact):
            raise ApiProblem(422, "invalid_request", "The monetary fact's currency is not identified in its quotation; review it before calculation.")
        if monetary_scale_not_in_quotation(fact):
            raise ApiProblem(422, "invalid_request", "The monetary fact's unit scale is not identified in its quotation; review it before calculation.")
        if is_percent_unit(str(fact.get("unit", ""))) and fact.get("currency") is not None:
            raise ApiProblem(422, "invalid_request", "Percentage currency context requires review before calculation.")
        facts.append({key: fact[key] for key in ("fact_id", "value", "unit", "currency", "period")})
    return facts


@app.post("/v2/research/topics/{topic_id}/calculations", response_model=ResearchTopic,
          status_code=201, include_in_schema=False)
def create_research_calculation(topic_id: str, request: CreateResearchCalculationRequest,
                                authorization: str | None = Header(default=None)) -> ResearchTopic:
    account = _authenticated_account(authorization)
    try:
        topic = research_topics.get(account.account_id, topic_id)
        previous = topic.versions[-1]
        if previous.version_id != request.parent_version_id:
            raise TopicVersionConflict()
        if len(previous.content.calculations) >= 2000:
            raise ApiProblem(422, "invalid_request", "The research calculation limit has been reached.")
        facts = _research_calculation_inputs(previous.content, [request.first_fact_id, request.second_fact_id])
        spec = CalculationRequest.model_validate({"formula": request.formula, "first": facts[0], "second": facts[1],
                                                  "decimal_places": request.decimal_places})
        result = calculate(spec)
        if calculation_input_status(result, [fact.model_dump(mode="json") for fact in previous.content.facts]) != "matched":
            raise ApiProblem(422, "invalid_request", "Calculation input evidence requires review.")
        result.update({"calculation_id": "calc-" + uuid4().hex, "turn_id": None,
                       "input_status": "matched", "authorship": "calculation_engine"})
        content = previous.content.model_copy(deep=True)
        content.calculations.append(ResearchCalculation.model_validate(result))
        return _visible_topic(research_topics.add_version(account.account_id, topic_id, VersionInput(
            parent_version_id=previous.version_id, content=content, note=previous.note)))
    except TopicNotFound as error:
        raise ApiProblem(404, "not_found", "Research topic not found.") from error
    except TopicVersionConflict as error:
        raise ApiProblem(409, "lifecycle_conflict", "Research topic has changed; reload before calculating.") from error
    except (ValidationError, CalculationError) as error:
        raise ApiProblem(422, "invalid_request", "Calculation cannot be performed with the current facts.") from error


@app.post("/v2/research/topics/{topic_id}/calculations/recalculate", response_model=ResearchTopic,
          status_code=201, include_in_schema=False)
def recalculate_research(topic_id: str, request: RecalculateRequest,
                         authorization: str | None = Header(default=None)) -> ResearchTopic:
    account = _authenticated_account(authorization)
    try:
        topic = research_topics.get(account.account_id, topic_id)
        previous = topic.versions[-1]
        if previous.version_id != request.parent_version_id:
            raise TopicVersionConflict()
        if request.calculation_index >= len(previous.content.calculations):
            raise ApiProblem(422, "invalid_request", "Calculation does not exist in this version.")
        old = previous.content.calculations[request.calculation_index]
        if old.formula_id == 'contribution_to_change_percent':
            raise ApiProblem(422, 'invalid_request', 'This calculation must be repeated through the research evidence tool.')
        if old.formula_version not in {"1", "2"}:
            raise ApiProblem(422, "invalid_request", "Calculation inputs or formula version are unavailable.")
        if old.formula_id in BINARY_FORMULAS:
            if len(old.inputs) != 2:
                raise ApiProblem(422, "invalid_request", "Calculation inputs or formula version are unavailable.")
        elif old.formula_id in MULTI_FACT_FORMULAS:
            if not (2 <= len(old.inputs) <= 50):
                raise ApiProblem(422, "invalid_request", "Calculation inputs or formula version are unavailable.")
        else:
            raise ApiProblem(422, "invalid_request", "Calculation inputs or formula version are unavailable.")
        facts = _research_calculation_inputs(previous.content, [item.fact_id for item in old.inputs])
        spec_payload: dict[str, Any] = {
            "formula": old.formula_id,
            "decimal_places": old.decimal_places,
        }
        if old.formula_id in BINARY_FORMULAS:
            spec_payload["first"] = facts[0]
            spec_payload["second"] = facts[1]
        else:
            spec_payload["facts"] = facts
        if old.periods is not None:
            spec_payload["periods"] = old.periods
        if old.weights is not None:
            spec_payload["weights"] = old.weights
        spec = CalculationRequest.model_validate(spec_payload)
        result = calculate(spec)
        if calculation_input_status(result, [fact.model_dump(mode="json") for fact in previous.content.facts]) != "matched":
            raise ApiProblem(422, "invalid_request", "Calculation input evidence requires review.")
        result.update({"calculation_id": old.calculation_id, "turn_id": old.turn_id,
                       "input_status": "matched", "authorship": "calculation_engine"})
        content = previous.content.model_copy(deep=True)
        content.calculations[request.calculation_index] = ResearchCalculation.model_validate(result)
        return _visible_topic(research_topics.add_version(account.account_id, topic_id, VersionInput(
            parent_version_id=previous.version_id, content=content, note=previous.note)))
    except TopicNotFound as error:
        raise ApiProblem(404, "not_found", "Research topic not found.") from error
    except TopicVersionConflict as error:
        raise ApiProblem(409, "lifecycle_conflict", "Research topic has changed; reload before calculating.") from error
    except (ValidationError, CalculationError) as error:
        raise ApiProblem(422, "invalid_request", "Calculation cannot be performed with the current facts.") from error


@app.post("/v2/research/calculations", include_in_schema=False)
def calculate_research(request: PublicCalculationRequest, authorization: str | None = Header(default=None)) -> dict:
    _authenticated_account(authorization)
    if request.formula == 'contribution_to_change_percent':
        raise ApiProblem(422, 'invalid_request', 'This calculation requires the research evidence tool.')
    try:
        return calculate(request)
    except CalculationError as error:
        raise ApiProblem(422, "invalid_request", str(error)) from error


def _visible_research_source(source: ResearchSource) -> dict:
    result = source.model_dump(mode="json", exclude={"original_pdf_base64", "original_html_base64"})
    is_html = source.retrieval_method in _HTML_RETRIEVAL_METHODS
    has_orig = _has_retained_original(source)
    if source.retrieval_method in _PDF_RETRIEVAL_METHODS:
        result["original_pdf_available"] = has_orig
    if is_html:
        result["original_html_available"] = has_orig
    if source.retrieval_method in _BINARY_DOC_RETRIEVAL_METHODS:
        result["original_document_available"] = has_orig
    if pdf_text_spacing_suspect(source):
        result["pdf_text_spacing_warning"] = True
    if not source.permissions.display:
        result.pop("text", None)
    # User-supplied provenance and permissions are declarations, not proof.
    result["verification"] = "user_declared_not_verified"
    if is_html:
        result["extraction_disclosure"] = HTML_EXTRACTION_DISCLOSURE
    return result


@app.post("/v2/research/sources", status_code=201, include_in_schema=False)
def create_research_source(request: SourceInput, authorization: str | None = Header(default=None)) -> dict:
    account = _authenticated_account(authorization)
    try:
        return _visible_research_source(research_sources.create(account.account_id, request))
    except SourcePermissionError as error:
        raise ApiProblem(422, "invalid_request", str(error)) from error


@app.post("/v2/research/sources/pdf", status_code=201, include_in_schema=False)
def upload_research_pdf(request: PdfUploadRequest, authorization: str | None = Header(default=None)) -> dict:
    account = _authenticated_account(authorization)
    try:
        document = extract_pdf(request)
        source = research_sources.create(account.account_id, SourceInput(title=request.title, text=document.text,
            published_at=request.published_at, event_at=request.event_at, revised_at=request.revised_at,
            is_simulated=request.is_simulated,
            permissions=request.permissions), retrieval_method="user_pdf",
            response_sha256=document.original_sha256, response_content_type="application/pdf",
            original_pdf_base64=document.original_base64, pdf_text_order=request.text_order)
        metadata = _visible_research_source(source)
        metadata.pop("text", None)
        return metadata
    except PdfFailure as error:
        if error.code in {"pdf_extractor_unavailable", "pdf_timeout", "pdf_busy"}:
            raise ApiProblem(503, "internal_error", "PDF extraction is unavailable or timed out.", retryable=True) from error
        raise ApiProblem(422, "invalid_request", "PDF is invalid, too large, encrypted, or has no extractable text.") from error


@app.post("/v2/research/sources/html", status_code=201, include_in_schema=False)
def upload_research_html(request: HtmlUploadRequest, authorization: str | None = Header(default=None)) -> dict:
    account = _authenticated_account(authorization)
    try:
        text, raw_hash = extract_uploaded_html(request)
        source = research_sources.create(account.account_id, SourceInput(title=request.title, text=text,
            published_at=request.published_at, event_at=request.event_at, revised_at=request.revised_at,
            is_simulated=request.is_simulated, permissions=request.permissions), retrieval_method="user_html",
            response_sha256=raw_hash, response_content_type="text/html", original_html_base64=request.html_base64)
        metadata = _visible_research_source(source)
        metadata.pop("text", None)
        return metadata
    except PdfFailure as error:
        if error.code == "html_busy":
            raise ApiProblem(503, "internal_error", "HTML extraction is busy.", retryable=True) from error
        raise ApiProblem(422, "invalid_request", "HTML is invalid, too large, not UTF-8, or has no extractable text.") from error
    except SourcePermissionError as error:
        raise ApiProblem(422, "invalid_request", "HTML is invalid, too large, not UTF-8, or has no extractable text.") from error


@app.post("/v2/research/sources/upload", status_code=201, include_in_schema=False)
async def upload_research_document_stream(request: Request, authorization: str | None = Header(default=None)) -> dict:
    """Stream a large PDF, HTML or text document (multipart) to disk and ingest it with the paged pipeline."""
    from starlette.concurrency import run_in_threadpool
    from .research_fetch import large_document_max_bytes
    from .research_upload_stream import (
        MAX_FIELD_BYTES, MAX_FORM_FIELDS, UPLOAD_WORKERS, HashingFileSink, UploadFormError, check_form_items,
        ingest_uploaded_file, parse_stream_fields, sniff_upload_kind,
    )
    account = _authenticated_account(authorization)  # before reading any body bytes
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "multipart/form-data":
        raise ApiProblem(415, "unsupported_media_type", "Multipart form data is required.")
    cap = large_document_max_bytes()
    # Starlette spools file parts to disk but does not cap their size, so count the receive stream: an oversized
    # chunked upload stops here without being buffered.
    original_receive = request._receive
    received = 0

    async def limited_receive() -> Any:
        nonlocal received
        message = await original_receive()
        if message.get("type") == "http.request":
            received += len(message.get("body", b""))
            if received > cap + 1_048_576:
                raise BodyTooLarge
        return message

    request._receive = limited_receive
    try:
        form = await request.form(max_files=1, max_fields=MAX_FORM_FIELDS, max_part_size=MAX_FIELD_BYTES)
    except BodyTooLarge as error:
        raise ApiProblem(413, "request_too_large", "The document exceeds the upload size limit.") from error
    except StarletteHTTPException as error:
        raise ApiProblem(422, "invalid_request", "The upload form is invalid or incomplete.") from error
    except Exception as error:
        if type(error).__name__ in {"MultiPartException", "MalformedMultipartError"}:
            raise ApiProblem(422, "invalid_request", "The upload form is invalid or incomplete.") from error
        raise
    try:
        try:
            raw_fields, upload = check_form_items(list(form.multi_items()))
            fields = parse_stream_fields(raw_fields)
        except UploadFormError as error:
            raise ApiProblem(422, "invalid_request", "The upload form is invalid or incomplete.") from error
        filename = getattr(upload, "filename", None)
        with tempfile.TemporaryDirectory(prefix="foresight-upload-") as directory:
            def spool_to_disk() -> HashingFileSink:
                sink = HashingFileSink(Path(directory) / "upload.bin")
                try:
                    upload.file.seek(0)
                    while True:
                        block = upload.file.read(1 << 20)
                        if not block:
                            break
                        sink.write(block)
                finally:
                    sink.close()
                return sink

            sink = await run_in_threadpool(spool_to_disk)
            if sink.size > cap:
                raise ApiProblem(413, "request_too_large", "The document exceeds the upload size limit.")
            path, digest, size = sink.path, sink.hexdigest(), sink.size

            def ingest() -> dict:
                kind = sniff_upload_kind(path, filename)
                # Vision OCR needs a research run to reserve and settle usage; an upload outside a run has
                # no billing hooks to bind, so only local OCR engines run here.
                ingested = ingest_uploaded_file(path, kind=kind, title=fields.title, permissions=fields.permissions,
                                                sha256_hex=digest, size=size, ocr_usage=None,
                                                text_order=fields.text_order)
                doc = ingested.document
                provenance = {"document_pages": doc.pages} if doc.pages else {}
                if kind == "pdf":
                    created = research_sources.create(account.account_id, SourceInput(title=fields.title, text=doc.text,
                        published_at=fields.published_at, event_at=fields.event_at, revised_at=fields.revised_at,
                        is_simulated=fields.is_simulated, permissions=fields.permissions), retrieval_method="user_pdf",
                        response_sha256=digest, response_content_type="application/pdf",
                        original_pdf_base64=ingested.original_base64, pdf_text_order=fields.text_order,
                        provenance=provenance)
                elif kind in ("pptx", "docx"):
                    rm_bin: RetrievalMethod = "user_pptx" if kind == "pptx" else "user_docx"
                    created = research_sources.create(account.account_id, SourceInput(title=fields.title, text=doc.text,
                        published_at=fields.published_at, event_at=fields.event_at, revised_at=fields.revised_at,
                        is_simulated=fields.is_simulated, permissions=fields.permissions), retrieval_method=rm_bin,
                        response_sha256=digest, response_content_type=doc.content_type,
                        provenance=provenance)
                elif kind == "text":
                    created = research_sources.create(account.account_id, SourceInput(title=fields.title, text=doc.text,
                        published_at=fields.published_at, event_at=fields.event_at, revised_at=fields.revised_at,
                        is_simulated=fields.is_simulated, permissions=fields.permissions), retrieval_method="user_text",
                        response_sha256=digest, response_content_type=doc.content_type,
                        original_html_base64=ingested.original_base64, provenance=provenance)
                else:
                    created = research_sources.create(account.account_id, SourceInput(title=fields.title, text=doc.text,
                        published_at=fields.published_at, event_at=fields.event_at, revised_at=fields.revised_at,
                        is_simulated=fields.is_simulated, permissions=fields.permissions), retrieval_method="user_html",
                        response_sha256=digest, response_content_type=doc.content_type,
                        original_html_base64=ingested.original_base64, provenance=provenance)
                metadata = _visible_research_source(created)
                metadata.pop("text", None)
                return metadata

            if not UPLOAD_WORKERS.acquire(blocking=False):
                raise ApiProblem(503, "internal_error", "Document extraction is busy.", retryable=True, retry_after=5)
            try:
                return await run_in_threadpool(ingest)
            except FetchFailure as error:
                if error.code == "source_unavailable":
                    raise ApiProblem(503, "internal_error", "Document extraction is unavailable.", retryable=True) from error
                if error.code == "ocr_required":
                    raise ApiProblem(422, "invalid_request", "The PDF has no usable text layer and no OCR engine produced text for it.") from error
                if error.code == "source_too_large":
                    raise ApiProblem(422, "invalid_request", "The document text exceeds the supported size.") from error
                if error.code == "source_format_unsupported":
                    raise ApiProblem(422, "invalid_request", "Only PDF, HTML or plain text files are supported.") from error
                raise ApiProblem(422, "invalid_request", "The document is invalid, encrypted, or has no extractable text.") from error
            except SourcePermissionError as error:
                raise ApiProblem(422, "invalid_request", "Source storage permission is required.") from error
            finally:
                UPLOAD_WORKERS.release()
    finally:
        await form.close()


@app.post("/v2/research/sources/{source_id}/reextract", status_code=201, include_in_schema=False)
def reextract_research_pdf(source_id: str, request: PdfReextractRequest, response: Response,
                           authorization: str | None = Header(default=None),
                           idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key", min_length=8, max_length=128)] = None) -> dict:
    """Create a separate source from the owner's retained PDF and its original permissions."""
    account = _authenticated_account(authorization)
    try:
        original = research_sources.get(account.account_id, source_id)
    except SourceNotFound as error:
        raise ApiProblem(404, "not_found", "Research source not found.") from error
    raw_pdf_bytes = _read_retained_original_bytes(original) if original.retrieval_method == "user_pdf" else None
    if original.retrieval_method != "user_pdf" or not raw_pdf_bytes:
        raise ApiProblem(422, "invalid_request", "The retained original PDF is unavailable.")
    import base64 as _b64
    raw_pdf_b64 = original.original_pdf_base64 or _b64.b64encode(raw_pdf_bytes).decode("ascii")
    title = original.title[:470] + (" — layout" if request.text_order == "layout" else " — reading")
    stable_id = ("source_" + sha256(f"pdf-reextract-v1\0{account.account_id}\0{idempotency_key}".encode()).hexdigest()[:32]
                 if idempotency_key is not None else None)

    def create_or_replay() -> tuple[str, Any]:
        if stable_id:
            existing = research_sources.repository.get(stable_id)
            if existing is not None:
                if (existing.owner_id == account.account_id and existing.derived_from_source_id == original.source_id and
                        existing.pdf_text_order == request.text_order and
                        (original.response_sha256 is None or existing.response_sha256 == original.response_sha256)):
                    return "replayed", existing
                return "conflict", None
        try:
            document = extract_pdf(PdfUploadRequest(title=title, pdf_base64=raw_pdf_b64,
                text_order=request.text_order, permissions=original.permissions))
            if original.response_sha256 and original.response_sha256 != document.original_sha256:
                return "invalid_hash", None
            orig_blob_sha = _original_blob_sha256(original)
            re_prov = {"document_pages": {"original_retained": True, "original_blob_sha256": orig_blob_sha}} if orig_blob_sha else {}
            keep_b64 = None if (orig_blob_sha and configured_blob_store() is not None) else document.original_base64
            source = research_sources.create(account.account_id, SourceInput(title=title, text=document.text,
                url=original.url, kind=original.kind, is_simulated=original.is_simulated,
                published_at=original.published_at, event_at=original.event_at, revised_at=original.revised_at,
                permissions=original.permissions), retrieval_method="user_pdf", response_sha256=document.original_sha256,
                response_content_type="application/pdf", original_pdf_base64=keep_b64,
                pdf_text_order=request.text_order, derived_from_source_id=original.source_id, source_id=stable_id,
                provenance=re_prov)
            return "created", source
        except (PdfFailure, SourcePermissionError, ValidationError) as error:
            # Return expected failures through the storage lock so PostgreSQL
            # does not wrap a user-facing error as a storage failure.
            return "error", error

    outcome, result = (research_sources.repository.with_advisory_lock("pdf-reextract:" + stable_id, create_or_replay)
                       if stable_id else create_or_replay())
    if outcome == "conflict":
        raise ApiProblem(409, "idempotency_conflict", "This key was used for a different PDF extraction.")
    if outcome == "invalid_hash":
        raise ApiProblem(422, "invalid_request", "The retained original PDF does not match its recorded hash.")
    if outcome == "error":
        if isinstance(result, PdfFailure) and result.code in {"pdf_extractor_unavailable", "pdf_timeout", "pdf_busy"}:
            raise ApiProblem(503, "internal_error", "PDF extraction is unavailable or timed out.", retryable=True) from result
        raise ApiProblem(422, "invalid_request", "The retained PDF could not be extracted.") from result
    _mark_replay(response, outcome == "replayed")
    metadata = _visible_research_source(result)
    metadata.pop("text", None)
    return metadata


@app.get("/v2/research/sources/{source_id}/original", include_in_schema=False)
def get_research_source_original(source_id: str, authorization: str | None = Header(default=None)) -> Response:
    account = _authenticated_account(authorization)
    try:
        source = research_sources.get(account.account_id, source_id)
    except SourceNotFound as error:
        raise ApiProblem(404, "not_found", "Research source not found.") from error
    raw_bytes = _read_retained_original_bytes(source)
    is_html = source.retrieval_method in _HTML_RETRIEVAL_METHODS
    is_pdf = source.retrieval_method in _PDF_RETRIEVAL_METHODS
    is_pptx = source.retrieval_method == "user_pptx"
    is_docx = source.retrieval_method == "user_docx"
    is_text = source.retrieval_method == "user_text"
    if not raw_bytes or not source.permissions.display or not source.permissions.export or not (is_html or is_pdf or is_pptx or is_docx or is_text):
        raise ApiProblem(403, "invalid_request", "The original document is not available for download.")
    if is_pdf:
        media, fname = "application/pdf", "source.pdf"
    elif is_pptx:
        media, fname = "application/vnd.openxmlformats-officedocument.presentationml.presentation", "source.pptx"
    elif is_docx:
        media, fname = "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "source.docx"
    elif is_text:
        media, fname = "text/plain; charset=utf-8", "source.txt"
    else:
        media, fname = "application/octet-stream", "source.html"
    return Response(content=raw_bytes, media_type=media,
                    headers={"Content-Disposition": f'attachment; filename="{fname}"',
                             "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


@app.get("/v2/research/sources/{source_id}/context", include_in_schema=False)
def get_research_source_context(source_id: str, start: Annotated[int, Query(ge=0, le=2_000_000)],
                                end: Annotated[int, Query(ge=1, le=2_000_000)],
                                authorization: str | None = Header(default=None)) -> dict:
    account = _authenticated_account(authorization)
    try:
        source = research_sources.get(account.account_id, source_id)
    except SourceNotFound as error:
        raise ApiProblem(404, "not_found", "Research source not found.") from error
    if not source.permissions.display:
        raise ApiProblem(403, "invalid_request", "Source text is not permitted for display.")
    if end <= start or end > len(source.text) or end - start > 1000:
        raise ApiProblem(422, "invalid_request", "Source text location is invalid.")
    left, right = max(0, start - 300), min(len(source.text), end + 300)
    is_paged = source.retrieval_method in PAGED_RETRIEVAL_METHODS
    if is_paged:
        # Context stays on the relevant page(s), while retaining an exact
        # quote that itself crosses a page boundary.
        left = max(left, source.text.rfind("\f", 0, start) + 1)
        next_page = source.text.find("\f", end)
        if next_page >= 0:
            right = min(right, next_page)
    table_context = table_context_window(source.text, start, end) if source.retrieval_method in _HTML_RETRIEVAL_METHODS else None
    return {"source_id": source.source_id, "title": source.title, "content_sha256": source.content_sha256,
            "start": start, "end": end, "context_start": left, "context_end": right,
            "before": source.text[left:start], "selected": source.text[start:end], "after": source.text[end:right],
            **({"table_context": table_context} if table_context else {}),
            "page_start": source.text[:start].count("\f") + 1 if is_paged else None,
            "page_end": source.text[:end].count("\f") + 1 if is_paged else None}


@app.get("/v2/research/sources/{source_id}/table-structure", include_in_schema=False)
def get_research_table_structure(source_id: str, start: Annotated[int, Query(ge=0, le=2_000_000)],
                                 end: Annotated[int, Query(ge=1, le=2_000_000)],
                                 authorization: str | None = Header(default=None)) -> dict:
    account = _authenticated_account(authorization)
    try:
        source = research_sources.get(account.account_id, source_id)
    except SourceNotFound as error:
        raise ApiProblem(404, "not_found", "Research source not found.") from error
    if not source.permissions.display:
        raise ApiProblem(403, "invalid_request", "Source text is not permitted for display.")
    if end <= start or end > len(source.text) or end - start > 1000:
        raise ApiProblem(422, "invalid_request", "Source text location is invalid.")
    return bounded_table_trace(source, start, end)


@app.post("/v2/research/sources/fetch", status_code=201, include_in_schema=False)
def fetch_research_source(request: FetchSourceRequest, http_request: Request) -> dict:
    account = _authenticated_account(http_request.headers.get("Authorization"))
    if not request.permissions.store:
        raise ApiProblem(422, "invalid_request", "Source storage permission is required.")
    try:
        fetch_host = validate_public_https_url(str(request.url), allow_fragment=False, check_sec_path=False)
    except ValueError as error:
        raise ApiProblem(422, "invalid_request", "Only supported public HTTPS sources are available.") from error
    if is_sec_host(fetch_host):
        if fetch_host != "www.sec.gov":
            raise ApiProblem(422, "invalid_request", "Only direct www.sec.gov SEC filing URLs are supported by fetch.")
        parts = urlsplit(str(request.url))
        sec_url = urlunsplit(("https", "www.sec.gov", parts.path, parts.query, ""))
        try:
            validate_public_https_url(sec_url, allow_fragment=False, check_sec_path=True)
        except ValueError as error:
            raise ApiProblem(422, "invalid_request", "Only direct www.sec.gov SEC filing URLs are supported by fetch.") from error
        sec_request = request if str(request.url) == sec_url else request.model_copy(update={"url": HttpUrl(sec_url)})
        try:
            agent = validate_user_agent(os.environ.get("FORESIGHTNINE_SEC_USER_AGENT") or os.environ.get("SEC_USER_AGENT"))
            _reserve_search_call(http_request)
            if not reserve_sec_request(SOURCE_RATE_LIMITS):
                raise ApiProblem(429, "rate_limited", "SEC request limit reached; retry later.", retryable=True, retry_after=1)
            data = fetch_sec_filing(sec_request, agent)
            source = research_sources.create(account.account_id, SourceInput(title=sec_request.title, text=data.text,
                url=sec_request.url, kind="official", permissions=sec_request.permissions, published_at=sec_request.published_at,
                event_at=sec_request.event_at, revised_at=sec_request.revised_at, is_simulated=sec_request.is_simulated),
                retrieval_method="sec_filing_html", response_sha256=data.response_sha256, response_content_type="text/html",
                original_html_base64=data.original_base64)
            result = _visible_research_source(source)
            result.pop("text", None)
            return result
        except SecFailure as error:
            if error.code == "sec_contact_unconfigured":
                raise ApiProblem(503, "internal_error", "SEC source contact is not configured.", retryable=False) from error
            if error.code == "source_rate_limited":
                raise ApiProblem(429, "rate_limited", "SEC source rate limited.", retryable=True, retry_after=1) from error
            if error.code in {"source_timeout", "source_unavailable"}:
                raise ApiProblem(503, "internal_error", "SEC source unavailable or timed out.", retryable=True) from error
            raise ApiProblem(422, "invalid_request", "SEC filing data could not be used.") from error
    _reserve_search_call(http_request)
    try:
        requested_url = canonical_source_url(str(request.url))
        requested_host = (urlsplit(requested_url).hostname or "").lower().rstrip(".")
        # The user pasted this URL: a personal-mode host (terms 'user_initiated_only') may be fetched as this single document.
        with user_initiated_scope(requested_url):
            if fetch_official_text is not _DEFAULT_FETCH_OFFICIAL_TEXT:
                fetched = fetch_official_text(request)
                final_url = requested_url
                redirect_count = 0
            else:
                fetched = fetch_source_document(request)
                final_url = canonical_source_url(fetched.final_url)
                redirect_count = fetched.redirect_count
        final_host = (urlsplit(final_url).hostname or "").lower().rstrip(".")
        is_official = requested_host in PUBLIC_DOMAIN_OFFICIAL_HOSTS and final_host in PUBLIC_DOMAIN_OFFICIAL_HOSTS
        content_type = fetched.content_type
        if content_type == "application/pdf":
            retrieval_kwargs: dict[str, Any] = {
                "retrieval_method": "user_pdf" if is_official else "web_pdf",
                "original_pdf_base64": getattr(fetched, "original_pdf_base64", None),
                "pdf_text_order": "layout",
            }
        else:
            retrieval_kwargs = {
                "retrieval_method": "official_html" if is_official else "web_html",
                "original_html_base64": getattr(fetched, "original_html_base64", None),
            }
        provenance: dict[str, Any] = {}
        if not is_official:
            provenance = {
                "final_url": final_url,
                "web_retrieval": {
                    "requested_url": requested_url,
                    "final_url": final_url,
                    "redirect_count": redirect_count,
                    "content_type": content_type,
                },
            }
        elif final_url != requested_url:
            provenance = {"final_url": final_url}
        initiated = user_initiated_basis(requested_url, "user")
        if initiated is not None:
            provenance = {**provenance, **initiated}
        source = research_sources.create(
            account.account_id,
            SourceInput(
                title=request.title,
                text=fetched.text,
                url=final_url if getattr(fetched, "final_url", None) else request.url,
                kind="official" if is_official else "user_supplied",
                permissions=request.permissions,
                published_at=request.published_at,
                event_at=request.event_at,
                revised_at=request.revised_at,
                is_simulated=request.is_simulated,
            ),
            **retrieval_kwargs,
            **({"provenance": provenance} if provenance else {}),
            response_sha256=fetched.response_sha256,
            response_content_type=content_type,
        )
        return _visible_research_source(source)
    except FetchFailure as error:
        if error.code == "source_rate_limited":
            raise ApiProblem(429, "rate_limited", "Source temporarily rate limited.", retryable=True) from error
        if error.code in {"source_timeout", "source_unavailable"}:
            raise ApiProblem(503, "internal_error", "Source unavailable or timed out.", retryable=True) from error
        if error.code == "source_blocked_terms":
            raise ApiProblem(422, "invalid_request", "This site's terms do not permit automated access; upload the document instead.") from error
        if error.code == "source_blocked_policy":
            raise ApiProblem(422, "invalid_request", "Source host or target is blocked by fetch policy.") from error
        if error.code == "http_forbidden_or_challenge":
            raise ApiProblem(422, "invalid_request", "Upstream site rejected the request (401/403 or challenge).") from error
        if error.code == "not_found":
            raise ApiProblem(422, "invalid_request", "Source URL was not found (404/410).") from error
        if error.code == "source_too_large":
            raise ApiProblem(422, "invalid_request", "Source exceeded the 5 MB download or text size limit.") from error
        raise ApiProblem(422, "invalid_request", "Source could not be used in the requested format.") from error


@app.get("/v2/research/capabilities", include_in_schema=False)
def get_research_capabilities(authorization: str | None = Header(default=None)) -> dict:
    """Which source capabilities this deployment has configured; no configuration values or secrets."""
    from .research_fin_tools import FinDataToolbox
    account = _authenticated_account(authorization)
    _, sec_available = _configured_sec_user_agent()
    search_available = bool(getattr(evidence_provider, "supports_project_search", False)) or bool(default_news_providers(None))
    allowed_hosts = fetch_allowed_hosts()
    _market = _resolve_market_key(account.account_id)
    _tushare = _resolve_tushare_key(account.account_id)
    _fmp = _resolve_fmp_key(account.account_id)
    _fin_box = FinDataToolbox(
        account_id=account.account_id, market_key=_market[0], credential_owner=_market[1] or 'user_byok',
        sec_user_agent=os.environ.get("FORESIGHTNINE_SEC_USER_AGENT") or os.environ.get("SEC_USER_AGENT"),
        tushare_key=_tushare[0], tushare_owner=_tushare[1] or 'user_byok',
        fmp_key=_fmp[0], fmp_owner=_fmp[1] or 'user_byok',
        persist=lambda *_a, **_k: None,
    )
    return {
        "schema_version": "v1",
        "search_available": search_available,
        "web_fetch_enabled": not bool(allowed_hosts),
        "sec_available": sec_available,
        # Structured data tools for this account: market_data uses the account's own Twelve Data key, or the
        # platform key only when the fin_data policy allows it; SEC tools follow the configured SEC contact.
        **_fin_box.capabilities(),
        **_fin_box.earnings_capabilities(),
        "sources": [asdict(item) for item in source_capabilities(search_available=search_available, sec_available=sec_available)],
    }


@app.post("/v2/research/identities/sec-search", include_in_schema=False)
def search_research_sec_identities(request: SecIdentityRequest, http_request: Request) -> dict:
    _authenticated_account(http_request.headers.get("Authorization"))
    try:
        agent = validate_user_agent(os.environ.get("FORESIGHTNINE_SEC_USER_AGENT") or os.environ.get("SEC_USER_AGENT"))
        _reserve_search_call(http_request)
        if not reserve_sec_request(SOURCE_RATE_LIMITS):
            raise ApiProblem(429, "rate_limited", "SEC request limit reached; retry later.", retryable=True, retry_after=1)
        return search_sec_identities(request, agent)
    except SecFailure as error:
        if error.code == "sec_contact_unconfigured":
            raise ApiProblem(503, "internal_error", "SEC source contact is not configured.", retryable=False) from error
        if error.code == "source_rate_limited":
            raise ApiProblem(429, "rate_limited", "SEC source rate limited.", retryable=True, retry_after=1) from error
        raise ApiProblem(503, "internal_error", "SEC identity search is unavailable.", retryable=True) from error


@app.post("/v2/research/sources/sec-concept", status_code=201, include_in_schema=False)
def fetch_research_sec_concept(request: SecConceptRequest, http_request: Request) -> dict:
    account = _authenticated_account(http_request.headers.get("Authorization"))
    try:
        agent = validate_user_agent(os.environ.get("FORESIGHTNINE_SEC_USER_AGENT") or os.environ.get("SEC_USER_AGENT"))
        if not request.permissions.store:
            raise SecFailure("source_permission_unknown")
        _reserve_search_call(http_request)
        if not reserve_sec_request(SOURCE_RATE_LIMITS):
            raise ApiProblem(429, "rate_limited", "SEC request limit reached; retry later.", retryable=True, retry_after=1)
        data = fetch_sec_concept(request, agent)
        source = research_sources.create(account.account_id, SourceInput(title=data.title, text=data.text,
            url=data.url, kind="official", permissions=request.permissions), retrieval_method="sec_companyconcept",
            response_sha256=data.response_sha256, response_content_type="application/json")
        return _visible_research_source(source)
    except SecFailure as error:
        if error.code == "sec_contact_unconfigured":
            raise ApiProblem(503, "internal_error", "SEC source contact is not configured.", retryable=False) from error
        if error.code == "source_rate_limited":
            raise ApiProblem(429, "rate_limited", "SEC source rate limited.", retryable=True, retry_after=1) from error
        if error.code in {"source_timeout", "source_unavailable"}:
            raise ApiProblem(503, "internal_error", "SEC source unavailable or timed out.", retryable=True) from error
        raise ApiProblem(422, "invalid_request", "SEC source data could not be used.") from error


@app.get("/v2/research/sources/{source_id}", include_in_schema=False)
def get_research_source(source_id: str, authorization: str | None = Header(default=None)) -> dict:
    account = _authenticated_account(authorization)
    try:
        return _visible_research_source(research_sources.get(account.account_id, source_id))
    except SourceNotFound as error:
        raise ApiProblem(404, "not_found", "Research source not found.") from error


def _stored_form(value: Any) -> Any:
    """Normalize a value the way the PostgreSQL repository returns it (null fields dropped).

    Saved run inputs come back without null-valued keys, so comparing them with freshly built
    values must normalize both sides; otherwise every continuation looks changed (363/364).
    """
    return _drop_legacy_null_fields(value)


def _research_source_fingerprints(sources: list[ResearchSource]) -> list[dict[str, Any]]:
    return [{"source_id": item.source_id, "content_sha256": item.content_sha256,
             "pdf_text_order": item.pdf_text_order, "derived_from_source_id": item.derived_from_source_id,
             "event_at": item.event_at.isoformat() if item.event_at else None,
             "published_at": item.published_at.isoformat() if item.published_at else None,
             "obtained_at": item.obtained_at.isoformat(),
             "revised_at": item.revised_at.isoformat() if item.revised_at else None,
             "is_simulated": item.is_simulated, "permissions": item.permissions.model_dump(mode="json")}
            for item in sources]


def _runtime_provider_binding(provider: Any, request: Request) -> str:
    from .research_runtime import SYSTEM, TOOLS
    from dataclasses import asdict
    settings = getattr(provider, 'settings', None)
    profile = getattr(provider, 'research_capacity', lambda: None)()
    account = getattr(request.state, 'model_account', None)
    config = getattr(request.state, 'resolved_model_config', None) if account else None
    # A platform-mode record may retain an inactive personal configuration; only
    # an active personal configuration describes the provider actually bound.
    personal = config if getattr(config, 'mode', None) == 'personal' else None
    parameters = os.environ.get('FORESIGHTNINE_LLM_GENERATION_PARAMETERS')
    if personal:
        parameters = getattr(provider, 'generation_parameters_json', lambda: None)() or None
    elif os.environ.get('FORESIGHTNINE_LLM_CAPABILITY_PROFILES', '').strip():
        parameters = getattr(provider, 'generation_parameters_json', lambda: None)()
    payload = {'provider': getattr(provider, 'name', None), 'protocol': getattr(personal, 'protocol', None) or os.environ.get('FORESIGHTNINE_RESEARCH_MODEL_PROTOCOL', 'openai_chat_completions'), 'endpoint': getattr(settings, 'base_url', None),
               'model': getattr(settings, 'model', None), 'policy': repr(getattr(provider, 'policy', None)),
               'profile': repr(profile), 'adapter_binding': getattr(provider, 'research_capacity_key', lambda: None)(), 'protocol_version': getattr(provider, 'anthropic_version', None), 'auth_scheme': getattr(provider, 'auth_scheme', None), 'output_limit': getattr(provider, 'max_tokens', None), 'parameters': parameters,
               'account_model_mode': getattr(config, 'mode', None),
               'credential_revision': str(getattr(config, 'updated_at', None)),
               'credential_hint': getattr(personal, 'key_hint', None),
               'platform_credential_revision': None if personal else os.environ.get('FORESIGHTNINE_RESEARCH_LLM_CREDENTIAL_REVISION') if getattr(provider, 'name', None) == 'anthropic_messages' else os.environ.get('FORESIGHTNINE_LLM_CREDENTIAL_REVISION'),
               'system': SYSTEM, 'tools': [asdict(tool) for tool in TOOLS]}
    return sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


_OFFICIAL_FETCH_STATUS_PRIORITY = {
    "not_requested": 0,
    "no_eligible_source": 1,
    "empty": 1,
    "question_missing": 2,
    "empty_selection": 2,
    "historical_cutoff": 2,
    "cost_unknown": 2,
    "source_capacity": 2,
    "time_budget": 2,
    "restricted": 3,
    "unavailable": 3,
    "unconfigured": 3,
    "sec_contact_unconfigured": 3,
    "web_retrieved": 4,
    "unknown": 5,
    "failed": 6,
    "partial": 7,
    "retrieved": 8,
    "completed": 8,
}


def _merge_official_fetch_status(current: str, next_status: str | None, *, auto_fetch_official: bool) -> str:
    if not isinstance(next_status, str) or not next_status:
        return current
    if not auto_fetch_official and current == "not_requested" and next_status not in {"completed", "retrieved", "partial"}:
        return "not_requested"
    if next_status == "partial" and current in {"completed", "retrieved"}:
        return "partial"
    if _OFFICIAL_FETCH_STATUS_PRIORITY.get(next_status, 0) >= _OFFICIAL_FETCH_STATUS_PRIORITY.get(current, 0):
        return next_status
    return current


class ResearchStartResponse(OperationResponse):
    turn_id: str
    run_mode: Literal["earnings_squad", "legacy_single_loop"] = "legacy_single_loop"
    squad_run_id: str | None = None
    ticker: str | None = None
    cik: str | None = None
    entity_id: str | None = None
    company_name: str | None = None
    routing_reason: str | None = None


class ResearchRunListEntry(OperationResponse):
    turn_id: str | None = None
    current_operation_id: str | None = None
    logical_status: Literal["running", "awaiting_user", "completed", "stopped", "failed"] | None = None
    run_mode: Literal["earnings_squad", "legacy_single_loop"] | None = None
    squad_run_id: str | None = None
    ticker: str | None = None
    cik: str | None = None
    entity_id: str | None = None
    company_name: str | None = None


class ResearchTurnSummary(BaseModel):
    topic_id: str
    turn_id: str
    current_operation_id: str
    logical_status: Literal["running", "awaiting_user", "completed", "stopped", "failed"]
    version_id: str | None = None
    run_mode: Literal["earnings_squad", "legacy_single_loop"] | None = None
    squad_run_id: str | None = None
    ticker: str | None = None
    cik: str | None = None


class ResearchTurnStopped(BaseModel):
    turn_id: str
    status: Literal["stopped"]


class ResearchInstructionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=4000)


def _saved_instructions(doc: dict, state: Mapping, content: ResearchContent) -> list[SavedResearchInstruction]:
    reviews = {row['sequence']: row for row in (state.get('submission') or {}).get('instruction_reviews', [])}
    saved = []
    ids = {'claim_id': {item.claim_id for item in content.claims}, 'fact_id': {item.fact_id for item in content.facts},
           'calculation_id': {item.calculation_id for item in content.calculations}}
    instructions = _instruction_view(doc)
    instruction_text = {row['sequence']: row['text'] for row in instructions}
    turn = content.turns[-1]
    for item in instructions:
        review = reviews.get(item['sequence'], {})
        refs = [ref for ref in review.get('references', [])
                if ref and all(k in ids and value in ids[k] for k, value in ref.items())]
        status = review.get('status', 'unresolved')
        locations = []
        for ref in review.get('references', []):
            field = ref.get('field')
            text = (getattr(turn, field) if field in {'report', 'partial_notes'}
                    else instruction_text.get(ref.get('instruction_sequence')))
            start, end = ref.get('start'), ref.get('end')
            if (text and type(start) is int and type(end) is int and 0 <= start < end <= len(text)
                    and text[start:end] == ref.get('excerpt')):
                locations.append(ref)
        if status in {'linked_for_review', 'supersession_needs_review'} and not (refs or locations):
            status = 'unresolved'
        saved.append(SavedResearchInstruction(**item, delivery_status=status, text_locations=locations,
                                              reason=review.get('reason'), references=refs))
    return saved


def _update_turn_status(topic_id: str, operation_id: str, status: str, version_id: str | None = None) -> None:
    def update() -> None:
        summary = TURN_STATUS.get(topic_id)
        if summary and summary['current_operation_id'] == operation_id:
            TURN_STATUS.put(topic_id, {**summary, 'logical_status': status, 'version_id': version_id})
    TURN_STATUS.with_advisory_lock('turn-status:' + topic_id, update)


@app.get('/v2/research/turn-statuses', response_model=list[ResearchTurnSummary], response_model_exclude_none=True, include_in_schema=False)
def get_latest_turn_statuses(http_request: Request) -> list[dict]:
    account = _authenticated_account(http_request.headers.get('Authorization'))
    keys = ('topic_id', 'turn_id', 'current_operation_id', 'logical_status', 'version_id',
            'run_mode', 'squad_run_id', 'ticker', 'cik')
    return [{key: row.get(key) for key in keys}
            for _, row in owner_items(TURN_STATUS, account.account_id) if row['owner_id'] == account.account_id]


def _instruction_view(doc: dict) -> list[dict]:
    if not doc['sequence']:
        return []
    if 'instructions' not in doc:
        doc = turn_instructions.read(doc['account_id'], doc['topic_id'], doc['turn_id'])
    return [
        ResearchInstruction(**{k: row[k] for k in ("instruction_id", "turn_id", "operation_id", "sequence", "text", "received_at")},
                            status=("included" if row["sequence"] <= doc["acknowledged_sequence"] else
                                    "awaiting_receipt" if row["sequence"] <= doc.get("awaiting_sequence", 0) else
                                    "received")).model_dump(mode="json")
        for row in doc["instructions"]
    ]


@app.post("/v1/research/topics/{topic_id}/runs", response_model=OperationResponse, response_model_exclude_none=True, status_code=202, include_in_schema=False)
@app.post("/v2/research/topics/{topic_id}/runs", response_model=ResearchStartResponse, response_model_exclude_none=True, status_code=202, include_in_schema=False)
def start_research_run(topic_id: str, request: ResearchRunRequest, response: Response,
                       idempotency_key: IdempotencyKey, http_request: Request) -> OperationResponse:
    account = _authenticated_account(http_request.headers.get("Authorization"))
    return _start_research_for_account(topic_id, request, response, idempotency_key, http_request, account)


def _start_response_from_inputs(operation: Operation, stored: Mapping[str, Any]) -> ResearchStartResponse:
    turn_id = str((stored.get("turn") or {}).get("turn_id") or "")
    if stored.get("run_mode") == "earnings_squad":
        return ResearchStartResponse(
            operation=operation,
            turn_id=turn_id,
            run_mode="earnings_squad",
            squad_run_id=stored.get("squad_run_id"),
            ticker=stored.get("ticker"),
            cik=stored.get("cik"),
            entity_id=stored.get("entity_id"),
            company_name=stored.get("company_name"),
            routing_reason=stored.get("routing_reason"),
        )
    return ResearchStartResponse(operation=operation, turn_id=turn_id)


def _start_research_for_account(topic_id: str, request: ResearchRunRequest, response: Response,
                                idempotency_key: str, http_request: Request, account: LocalAccount,
                                *, background: bool = False) -> OperationResponse:
    continuation_input = getattr(http_request.state, 'research_continuation', None)
    resuming_checkpoint = continuation_input is not None and not continuation_input.get('unstarted')
    try:
        topic = research_topics.get(account.account_id, topic_id)
        requested_snapshot_sources: list[str] = []
        if request.pinned_snapshot_id:
            selected_snapshot = _get_continuous_snapshot_or_404(account.account_id, topic_id, request.pinned_snapshot_id)
            requested_snapshot_sources = sorted(pinned_snapshot_source_ids(selected_snapshot))
        available_ids = list(dict.fromkeys([*topic.request.source_ids, *topic.versions[-1].source_ids,
                                            *requested_snapshot_sources, *request.source_ids]))
        if request.selected_source_ids is not None and not set(request.selected_source_ids).issubset(available_ids):
            raise ApiProblem(422, "invalid_request", "Selected sources must belong to this research request.")
        source_ids = (list(continuation_input['source_ids']) if continuation_input is not None else
                      available_ids if request.selected_source_ids is None else list(request.selected_source_ids))
        # Additional IDs have always required account ownership, even if a
        # selection excludes them from this particular model input.
        for source_id in request.source_ids:
            research_sources.get(account.account_id, source_id)
        # SEC evidence keys identify disclosures in continuous snapshots; they
        # are not necessarily stored ResearchSource documents. Only tolerate a
        # missing key when it is actually referenced by this account's topic.
        external_sec_ids = {sid for snap in _topic_continuous_snapshots(account.account_id, topic_id)
                            for sid in pinned_snapshot_source_ids(snap) if sid.startswith("sec:")}
        sources = []
        stored_source_ids = []
        for source_id in source_ids:
            try:
                source = research_sources.get(account.account_id, source_id)
            except SourceNotFound:
                if source_id in external_sec_ids and source_id not in request.source_ids:
                    continue
                raise
            sources.append(source)
            stored_source_ids.append(source_id)
        source_ids = stored_source_ids
    except (TopicNotFound, SourceNotFound) as error:
        raise ApiProblem(404, "not_found", "Research topic or source not found.") from error
    user_question = request.question_override if request.question_override is not None else topic.request.question
    question_origin = 'user' if user_question else 'document_overview_default'
    effective_question = user_question or DOCUMENT_OVERVIEW_QUESTION
    from .research_runtime import SYSTEM as RUNTIME_SYSTEM
    # Presence is part of authorization: omitted controls may be resolved
    # automatically, while explicit false, zero, null, or [] are caller input.
    # Historical keys with a different payload fail closed rather than being
    # replayed under a potentially different permission policy.
    run_request_payload = request.model_dump(mode='json', exclude_unset=True)
    existing = operations.replay_async(endpoint=f"/v1/research/topics/{topic_id}/runs", idempotency_key=idempotency_key,
        owner_subject=f"account:{account.account_id}", request_payload=run_request_payload)
    if existing is not None:
        if continuation_input is not None:
            replay_inputs = RESEARCH_RUN_INPUTS.get(existing.operation.operation_id) or {}
            if (replay_inputs.get('owner_id') != account.account_id or replay_inputs.get('topic_id') != topic_id
                    or replay_inputs.get('runtime_previous_operation_id') != continuation_input['operation_id']):
                raise ApiProblem(409, 'idempotency_conflict', 'The idempotency key belongs to another research run.')
        _mark_replay(response, True)
        stored = RESEARCH_RUN_INPUTS[existing.operation.operation_id]
        return _start_response_from_inputs(existing.operation, stored)
    parent_version = next((item for item in topic.versions if item.version_id == request.parent_version_id), None)
    if parent_version is None:
        raise ApiProblem(409, "lifecycle_conflict", "Research changed before the run was admitted.")
    # Regenerate / edit-and-resend: the run reads the version before the replaced turn, while the
    # newest version stays the concurrency anchor and receives the result as a new version.
    rebase_base: ResearchVersion | None = None
    if request.replace_turn_id is not None and (continuation_input is None or background):
        head = topic.versions[-1]
        if head.version_id != request.parent_version_id:
            raise ApiProblem(409, "lifecycle_conflict", "Research changed before the run was admitted.")
        replaced = head.content.turns[-1] if head.content.turns else None
        if replaced is None or replaced.turn_id != request.replace_turn_id:
            raise ApiProblem(409, "lifecycle_conflict", "Only the latest answer can be regenerated.")
        base_index = next((index for index, item in enumerate(topic.versions) if item.version_id == replaced.parent_version_id), None)
        if base_index is None:
            raise ApiProblem(409, "lifecycle_conflict", "The version before this answer is unavailable.")
        if not request.discard_review_edits and _review_edits_after(topic.versions, base_index):
            raise ApiProblem(409, "lifecycle_conflict", "Review edits made after this answer would not carry over; confirm to discard them.")
        rebase_base = topic.versions[base_index]
        parent_version = rebase_base
        if request.question_override is None:
            user_question = replaced.question
            question_origin = replaced.question_origin
            effective_question = replaced.question
    # A turn is one question plus its run. A continuation keeps the original turn;
    # a new turn needs a new question once the topic already has an answer.
    if continuation_input is not None:
        turn_meta = deepcopy((RESEARCH_RUN_INPUTS.get(continuation_input['operation_id']) or {}).get('turn') or {})
        if not turn_meta:
            raise ApiProblem(409, 'lifecycle_conflict', 'The saved runtime inputs are unavailable.')
    else:
        if request.question_override is None and parent_version.content.turns and rebase_base is None:
            raise ApiProblem(422, "invalid_request", "A follow-up question is required.")
        turn_meta = {'turn_id': 'turn-' + uuid4().hex, 'index': len(parent_version.content.turns) + 1,
                     'replaces_turn_id': request.replace_turn_id if rebase_base is not None else None,
                     'question': effective_question, 'question_origin': question_origin,
                     'focus_citation': request.focus_citation.model_dump() if request.focus_citation else None,
                     'pinned_snapshot_id': request.pinned_snapshot_id,
                     'started_at': lifecycle_clock.now().isoformat(), 'parent_version_id': request.parent_version_id,
                     'operation_ids': []}
    pinned_snapshot: ContinuousResearchSnapshot | None = None
    # The saved request carries explicit pinning on continuation. A snapshot
    # recorded for an ordinary follow-up is provenance, not a new restriction.
    effective_pinned_id = request.pinned_snapshot_id
    if effective_pinned_id:
        snap_obj = CONTINUOUS_RESEARCH_SNAPSHOTS.get(effective_pinned_id)
        if (
            not isinstance(snap_obj, ContinuousResearchSnapshot)
            or snap_obj.account_id != account.account_id
            or snap_obj.topic_id != topic_id
        ):
            raise ApiProblem(404, "not_found", "Pinned continuous research snapshot not found.")
        pinned_snapshot = snap_obj
        turn_meta['pinned_snapshot_id'] = snap_obj.snapshot_id
        allowed_pinned_sids = pinned_snapshot_source_ids(snap_obj)
        source_ids = [sid for sid in source_ids if sid in allowed_pinned_sids]
        sources = [s for s in sources if s.source_id in allowed_pinned_sids]
    # Default follow-up uses the newest real comparison as additional context,
    # without imposing the historical snapshot's no-retrieval policy.
    context_snapshot = pinned_snapshot
    if context_snapshot is None and continuation_input is not None and isinstance(turn_meta.get('pinned_snapshot_id'), str):
        context_snapshot = _get_continuous_snapshot_or_404(account.account_id, topic_id, turn_meta['pinned_snapshot_id'])
    if context_snapshot is None and continuation_input is None and request.question_override is not None and request.replace_turn_id is None:
        real_snapshots = [snap for snap in _topic_continuous_snapshots(account.account_id, topic_id) if not snap.is_simulated]
        if real_snapshots:
            context_snapshot = real_snapshots[-1]
            turn_meta['pinned_snapshot_id'] = context_snapshot.snapshot_id

    def authorized_snapshot_context(snapshot: ContinuousResearchSnapshot) -> dict[str, Any]:
        data = build_pinned_snapshot_context(snapshot)
        try:
            snapshot_cutoff = datetime.fromisoformat(snapshot.as_of.replace("Z", "+00:00"))
            if snapshot_cutoff.tzinfo is None:
                snapshot_cutoff = snapshot_cutoff.replace(tzinfo=timezone.utc)
        except ValueError:
            snapshot_cutoff = topic.request.as_of
        if topic.request.as_of is not None and snapshot_cutoff is not None:
            snapshot_cutoff = min(topic.request.as_of, snapshot_cutoff)
        eligible_ids = {source.source_id for source in prepare_sources(sources, snapshot_cutoff)[0]}
        selected = None if request.selected_source_ids is None else set(request.selected_source_ids)
        hidden = False
        for candidate in data['candidates']:
            ids = set(candidate.get('source_ids') or [])
            allowed = all((sid in eligible_ids or (sid in external_sec_ids and selected is None))
                          and (selected is None or sid in selected) for sid in ids)
            if selected is not None and not ids:
                allowed = False
            if not allowed:
                symbol = candidate.get('symbol')
                candidate.clear()
                candidate.update({'symbol': symbol, 'unavailable': 'Source is not authorized for this run.'})
                hidden = True
        data["goal_results"] = [row for row in data["goal_results"]
            if all((sid in eligible_ids or (sid in external_sec_ids and selected is None))
                   and (selected is None or sid in selected) for sid in row["source_ids"])]
        if hidden or len(data["goal_results"]) != len(snapshot.goal_results):
            data["restricted_inputs"] = True
            data.update({'judgments': [], 'update_diff': None, 'goal_results': [], 'ranking_order': [], 'ranking_groups': [], 'ranking_scope': 'unavailable',
                         'comparison_status': 'pending', 'last_valid_comparison': None,
                         'comparison_issues': [], 'comparison_baseline_id': None,
                         'comparability_warnings': ['Some snapshot inputs are not authorized for this run.'],
                         'flip_conditions': []})
        return data

    # Default-entry deterministic auto-routing to Scheme 2 US Earnings Buy-Side Squad.
    should_check_auto_squad = (
        pinned_snapshot is None
        and (context_snapshot is None or request.allow_auto_squad is True)
        and continuation_input is None
        and request.replace_turn_id is None
        and request.focus_citation is None
        and request.max_model_calls != 0
        and request.max_total_tokens != 0
        and request.max_elapsed_seconds != 0
        and request.max_cost_usd is None
        and request.max_input_tokens_per_call is None
        and request.allow_auto_squad is not False
    )
    if should_check_auto_squad:
        sec_agent_raw, sec_ok = _configured_sec_user_agent()
        routing_sec = SecEdgarAdapter(user_agent=sec_agent_raw) if sec_ok and sec_agent_raw else None
        supplied_fields = request.model_fields_set
        sources_mode = derive_sources_mode(request, has_attached_sources=bool(source_ids))
        route_decision = detect_us_earnings_squad_route(
            effective_question,
            sources_mode=sources_mode,
            allow_auto_squad=request.allow_auto_squad is not False,
            sec_adapter=routing_sec,
            discover_sources=request.discover_sources if "discover_sources" in supplied_fields else None,
            auto_fetch_official=request.auto_fetch_official if "auto_fetch_official" in supplied_fields else None,
            selected_source_ids=request.selected_source_ids,
        )
        if route_decision.should_route:
            return _start_auto_routed_earnings_squad(
                topic_id=topic_id,
                topic=topic,
                request=request,
                run_request_payload=run_request_payload,
                response=response,
                idempotency_key=idempotency_key,
                http_request=http_request,
                account=account,
                effective_question=effective_question,
                question_origin=question_origin,
                turn_meta=turn_meta,
                route_decision=route_decision,
            )
    # Idempotency uses the caller's original request, while a newly admitted
    # operation persists the resolved policy. A continuation always retains
    # its original server-owned policy rather than applying today's defaults.
    # Structured data tools: the account's own market-data key (BYOK) and/or the SEC contact. The platform
    # price key is used only when the fin_data policy explicitly allows it (default policy denies it).
    market_key, market_owner = _resolve_market_key(account.account_id)
    tushare_key, tushare_owner = _resolve_tushare_key(account.account_id)
    fmp_key, fmp_owner = _resolve_fmp_key(account.account_id)
    historical_available = (market_key is not None or _configured_sec_user_agent()[1]
                            or _cn_data_possible(tushare_key)) and topic.request.as_of is None
    has_news_search = bool(getattr(evidence_provider, 'supports_project_search', False)) or bool(default_news_providers(None))
    if continuation_input is None:
        request = resolve_automatic_research_request(request,
            search_available=has_news_search,
            historical_prices_available=historical_available)
    provider, _personal = (_model_provider_for_account(account, http_request, research=True)
                           if background else _model_provider_for_request(http_request, research=True))
    identity = (account.account_id, topic_id, turn_meta['turn_id'])
    if isinstance(provider, OpenAICompatibleLlmProvider):
        try:
            provider = provider.for_research(request.max_input_tokens_per_call)
        except ValueError as error:
            raise ApiProblem(422, "invalid_request", "The input limit exceeds the configured research limit.") from error
    elif request.max_input_tokens_per_call is not None:
        if callable(getattr(provider, 'complete_turn', None)):
            from dataclasses import replace
            provider.policy = replace(provider.policy, max_input_tokens=request.max_input_tokens_per_call)
        else:
            raise ApiProblem(422, "invalid_request", "The selected provider does not support a per-run input limit.")
    generate_structured = getattr(provider, "generate_structured", None)
    version_chain = ResearchVersionChain(research_topics, account.account_id, topic_id, request.parent_version_id, source_ids)
    # A continuation restores the focus from its checkpoint; only a fresh turn resolves it.
    focus: dict[str, Any] | None = None
    if request.focus_citation is not None and not resuming_checkpoint:
        try:
            claim = next(c for c in parent_version.content.claims if c.claim_id == request.focus_citation.claim_id)
            citation = claim.citations[request.focus_citation.citation_index]
            source = next(s for s in sources if s.source_id == citation.source_id and
                          s.source_id in {*topic.request.source_ids, *parent_version.source_ids})
            eligible, _ = prepare_sources(sources, topic.request.as_of)
            start, end = citation.location.character_start, citation.location.character_end
            if source.source_id not in {s.source_id for s in eligible} or source.text[start:end] != citation.quotation:
                raise ValueError()
            focus = {'claim_id': claim.claim_id, 'source_id': source.source_id, 'quotation': citation.quotation,
                     'character_start': start, 'character_end': end}
        except (StopIteration, IndexError, KeyError, TypeError, ValueError) as error:
            raise ApiProblem(422, "invalid_request", "The selected quotation is unavailable for focused research.") from error

    # Bind this run's mutable source list to the shared, network-free policy.
    def source_summaries(analyzed_ids: list[str], segments: object) -> list[dict[str, Any]]:
        return summarize_sources(sources, analyzed_ids, segments)

    admitted_continuation: dict[str, Any] = {}
    last_runtime_state: dict[str, Any] = {}
    persister = ResearchTurnPersister(
        topic_id=topic_id,
        parent_version_id=request.parent_version_id,
        as_of=topic.request.as_of,
        sources=sources,
        version_chain=version_chain,
        turn_meta=turn_meta,
        merge_turn_fn=lambda *args, **kwargs: merge_turn(*args, **kwargs),
        source_summaries_fn=source_summaries,
        record_failure_fn=lambda op_id, state: _record_failed_checkpoint_version(op_id, state),
    )

    def build(operation_id: str) -> tuple[ResearchRunResult, str]:
        started = monotonic()
        deadline = started + request.max_elapsed_seconds if request.max_elapsed_seconds is not None else float('inf')
        budget = ResearchExecutionBudget(request.max_model_calls, request.max_search_calls,
                                         request.max_total_tokens, deadline)
        calls = 0
        search_calls = 0
        official_fetch_calls = 0
        official_fetch_status = "not_requested" if not request.auto_fetch_official else "no_eligible_source"
        if continuation_input is not None and parent_version.content.turns and parent_version.content.turns[-1].turn_id == turn_meta.get('turn_id'):
            official_fetch_status = _merge_official_fetch_status(
                official_fetch_status,
                parent_version.content.turns[-1].official_fetch_status,
                auto_fetch_official=request.auto_fetch_official,
            )
        discovered: list[dict[str, Any]] = []
        search_receipts: list[dict[str, Any]] = []
        discovery_notes: list[str] = []
        search_status = "not_requested"
        if (request.discover_sources is not False and request.max_search_calls != 0
                and not has_news_search):
            search_status = 'unavailable'
            discovery_notes.append('Source discovery is unavailable because no search provider is configured.')
        usage: int | None = None
        unavailable_reason: str | None = None
        _raise_if_operation_cancelled(operation_id)
        if research_topics.get(account.account_id, topic_id).versions[-1].version_id != request.parent_version_id:
            raise ApiProblem(409, "lifecycle_conflict", "Research topic has changed; reload before running.")
        def remaining_entitlement() -> int | None:
            model_account = getattr(http_request.state, 'model_account', None)
            if model_account is None or getattr(http_request.state, 'personal_model', False):
                return None
            return billing_ledger.snapshot(model_account.account_id, now=lifecycle_clock.now())['quota_remaining']

        def settle_research_call(call_id: str, tokens: int | None) -> None:
            if not getattr(http_request.state, 'personal_model', False):
                http_request.state.billing_account_id = account.account_id
                http_request.state.billing_reservation_id = f'model:{call_id}'
            _settle_model_call(http_request, call_id, tokens)
        context = ResearchExecutionContext(
            budget=budget, cost_limited=request.max_cost_usd is not None,
            ensure_running=lambda: _raise_if_operation_cancelled(operation_id),
            cancel_event=lambda: operations.cancel_event(operation_id),
            reserve=lambda call_id, tokens: _reserve_model_call(http_request, call_id, token_budget=tokens,
                provider_model=getattr(getattr(provider, 'settings', None), 'model', None)),
            settle=settle_research_call,
            reserve_search=lambda: _reserve_search_call(http_request), entitlement_remaining=remaining_entitlement)
        if continuation_input is not None:
            saved = admitted_continuation.get('runtime') or {}
            accounting = saved.get('_accounting') or {}
            context.calls = accounting.get('calls', 0)
            context.search_calls = accounting.get('search_calls', 0)
            context.usage = accounting.get('usage')
            context.accounted_tokens = accounting.get('accounted_tokens')
            context.model_call_receipts = dict(accounting.get('model_call_receipts') or {})
            if request.max_elapsed_seconds is not None:
                elapsed = (lifecycle_clock.now() - datetime.fromisoformat(continuation_input['captured_at'])).total_seconds()
                context.budget = ResearchExecutionBudget(request.max_model_calls, request.max_search_calls,
                    request.max_total_tokens, started + max(0, request.max_elapsed_seconds - elapsed))
        context.diagnostic_context = {'operation_id': operation_id, 'request_id': operation_id,
            'model': getattr(getattr(provider, 'settings', None), 'model', None),
            'provider': getattr(provider, 'name', 'unknown')}
        workflow = ResearchWorkflow(context)
        journal = RecoveryJournal(RESEARCH_RUN_INPUTS, operation_id, account.account_id)
        context.persist_private_diagnostics = journal.record_private_diagnostics

        # The native tool loop is the default research execution path. Its
        # private checkpoint is persisted before each external request.
        from .research_fin_tools import FinDataToolbox
        from .research_runtime import run_research_agent
        search = getattr(evidence_provider, 'search', None)
        discover = None
        if request.discover_sources and callable(search) and getattr(evidence_provider, 'supports_project_search', False):
            discover = lambda query: search(query, limit=10, deadline=context.budget.deadline,
                                             cancel_event=context.cancel_event())
        run_news_providers = default_news_providers(discover) if request.discover_sources else []
        sec_agent_raw = os.environ.get('FORESIGHTNINE_SEC_USER_AGENT') or os.environ.get('SEC_USER_AGENT')
        _, sec_configured = _configured_sec_user_agent()
        retrieval_permitted = bool(request.auto_fetch_official and request.selected_source_ids != [])
        def reserve_sec_for_run() -> bool:
            if reserve_sec_request is not _DEFAULT_RESERVE_SEC_REQUEST:
                return reserve_sec_request(SOURCE_RATE_LIMITS)
            return pace_sec_request(
                SOURCE_RATE_LIMITS,
                cancel_event=context.cancel_event(),
                deadline=context.budget.deadline,
            )
        # Vision-model OCR is billed like any research model call: each page call is reserved and settled
        # through this run's context (budget, abuse control, account ledger or personal model), keyed by a
        # deterministic call id. Without a configured vision engine only local OCR runs.
        ocr_vision_model = os.environ.get('FORESIGHTNINE_OCR_VISION_MODEL', '').strip() or None
        ocr_before: dict[str, Any] = {}
        def ocr_reserve(call_id: str, max_tokens: int) -> None:
            saved_reserve = context.reserve
            context.reserve = lambda cid, tokens: _reserve_model_call(
                http_request, cid, token_budget=tokens, provider_model=ocr_vision_model)
            try:
                ocr_before[call_id] = context.start_model(call_id, max_tokens)
            finally:
                context.reserve = saved_reserve
        def ocr_settle(call_id: str, tokens: int | None) -> None:
            receipt = context.model_call_receipts.get(call_id)
            if receipt is not None:
                receipt['provider'] = 'returned' if tokens is not None else 'unknown'
            context.finish_model(call_id, tokens, ocr_before.pop(call_id))
        ocr_usage = OcrUsageHooks(ocr_reserve, ocr_settle) if vision_engine_configured() else None
        def acquire(url: str, title: str):
            nonlocal official_fetch_calls, official_fetch_status
            acquire_ocr = dataclass_replace(ocr_usage, events=[]) if ocr_usage is not None else None
            result = execute_official_retrieval(request=request, question=user_question, as_of=topic.request.as_of,
                available_count=len(sources), candidates=[{'url': url, 'title': title}], sources=sources,
                owner_id=account.account_id, operation_id=operation_id, store=research_sources,
                sec_agent_config=sec_agent_raw,
                reserve_sec=reserve_sec_for_run, context=context,
                batch_id=uuid4().hex, **({'ocr_usage': acquire_ocr} if acquire_ocr is not None else {}))
            official_fetch_calls += result.calls
            has_official = any(getattr(item, 'kind', None) == 'official' for item, _ in result.retrieved)
            merged_status: str | None = result.status
            if result.retrieved and not has_official:
                merged_status = 'web_retrieved'
            elif not result.retrieved and result.status == 'failed':
                target_host = (urlsplit(url).hostname or '').lower().rstrip('.')
                if target_host not in PUBLIC_DOMAIN_OFFICIAL_HOSTS and not is_sec_host(target_host):
                    merged_status = None
            official_fetch_status = _merge_official_fetch_status(
                official_fetch_status,
                merged_status,
                auto_fetch_official=request.auto_fetch_official,
            )
            return result.source, {'status': result.status, 'notes': result.notes, 'outcomes': result.outcomes,
                                   'ocr_events': list(acquire_ocr.events) if acquire_ocr is not None else []}
        def persist_ocr_version(old: ResearchSource, new_source_id: str, text: str, provenance: dict) -> ResearchSource:
            return research_sources.create(
                account.account_id,
                SourceInput(title=old.title, text=text, url=str(old.url) if old.url is not None else None, kind=old.kind,
                            is_simulated=old.is_simulated, published_at=old.published_at, event_at=old.event_at,
                            revised_at=old.revised_at, permissions=old.permissions),
                retrieval_method=old.retrieval_method, response_sha256=old.response_sha256,
                response_content_type=old.response_content_type, original_pdf_base64=old.original_pdf_base64,
                pdf_text_order=old.pdf_text_order, derived_from_source_id=old.source_id,
                source_id=new_source_id, provenance=provenance)
        ocr_pages_callback = build_ocr_pages_callback(
            operation_id=operation_id, persist_version=persist_ocr_version, usage=ocr_usage)
        allowed_hosts = fetch_allowed_hosts()
        retrieval_active = retrieval_permitted and topic.request.as_of is None and request.max_cost_usd is None
        capabilities: dict[str, Any] = {
            'source_only_text': (
                request.discover_sources is False and not retrieval_permitted
                and request.max_search_calls == 0 and bool(sources)
                and all(len(s.text) <= 16_000 and s.response_content_type != 'application/pdf' for s in sources)
            ),
            'search_available': bool(run_news_providers),
            'news_search_available': bool(run_news_providers),
            'search_library_available': True,
            'acquire_available': retrieval_active,
            'web_fetch_enabled': retrieval_active and allowed_hosts is None,
            'sec_available': sec_configured and retrieval_active,
            'max_fetch_bytes': int(os.environ.get('FORESIGHTNINE_LARGE_DOCUMENT_MAX_BYTES', '200000000') or 200_000_000),
            'pdf_paged_reading': True,
            'supported_fetch_content_types': ['text/html', 'text/plain', 'application/pdf'],
        }
        if allowed_hosts is not None:
            capabilities['fetch_allowed_hosts'] = sorted(allowed_hosts)
        fin_disabled_reason = ('historical_cutoff' if topic.request.as_of is not None
                               else 'cost_unknown' if request.max_cost_usd is not None
                               else None if retrieval_permitted else 'permission_denied')
        fin_data = FinDataToolbox(
            account_id=account.account_id, market_key=market_key, credential_owner=market_owner or 'user_byok',
            tushare_key=tushare_key, tushare_owner=tushare_owner or 'user_byok',
            fmp_key=fmp_key, fmp_owner=fmp_owner or 'user_byok',
            sec_user_agent=sec_agent_raw,
            persist=lambda item, **kwargs: research_sources.create(account.account_id, item, **kwargs),
            reserve_call=context.reserve_search, reserve_sec=reserve_sec_for_run,
            remaining_seconds=lambda: context.budget.deadline - context.now(), ensure_running=context.ensure_running,
            now=lifecycle_clock.now, disabled_reason=fin_disabled_reason, cancel_event=context.cancel_event(),
            l1_cache=SEC_EVENTS_L1_RAW,
            peer_snapshot_cache=PEER_COMPANY_SNAPSHOTS,
            def14a_snapshot_cache=DEF14A_FACT_SNAPSHOTS,
            guidance_ledger_cache=GUIDANCE_CREDIBILITY_LEDGER,
            bank_disclosure_cache=BANK_DISCLOSURE_SNAPSHOTS,
            v3a_report_loader=lambda ek, sym, ao: _load_v3a_report_for_tool(
                account.account_id, entity_key=ek, symbol=sym, as_of=ao or (topic.request.as_of.date() if isinstance(topic.request.as_of, datetime) else topic.request.as_of)
            ))
        fin_data._external_source_loader = lambda sids: {
            s.source_id: s for s in research_sources.get_many(account.account_id, list(sids))
        }
        capabilities.update(fin_data.capabilities())
        capabilities.update(fin_data.earnings_capabilities())
        def note_fin_result(name: str, result: dict[str, Any]) -> None:
            # SEC based tools count as official retrieval for the turn's official_fetch_status, like the old SEC tool.
            nonlocal official_fetch_calls, official_fetch_status
            if name not in (
                'company_financials', 'filings', 'sec_earnings_release',
                'sec_filing_tables', 'sec_filing_sections', 'sec_redline_diff', 'sec_fulltext_search',
                'sec_material_events', 'bank_fundamentals_diagnostics', 'bank_valuation_and_peer_compare',
            ):
                return
            # A-share structured financials come from third-party aggregators (Tushare/BaoStock), not the issuer's
            # filed report: they are structured data, so they neither count as an official fetch nor change its status.
            if result.get('provider') in ('tushare', 'baostock'):
                return
            cost = result.get('cost') if isinstance(result.get('cost'), dict) else {}
            official_fetch_calls += int(cost.get('provider_calls') or 0)
            raw = result.get('status')
            mapped = {'ok': 'completed', 'partial': 'completed', 'empty': 'unknown', 'failed': 'failed',
                      'rate_limited': 'failed', 'unknown': 'unknown', 'denied': 'restricted'}.get(raw, raw)
            official_fetch_status = _merge_official_fetch_status(
                official_fetch_status, mapped, auto_fetch_official=request.auto_fetch_official)
        fin_data.on_result = note_fin_result
        last_runtime_state.clear()
        def persist_snapshot(state: dict) -> None:
            snapshot = deepcopy(state)
            if snapshot.get('checkpoint_schema_version') is None:
                snapshot['checkpoint_schema_version'] = RUNTIME_CHECKPOINT_SCHEMA_VERSION
            snapshot['_accounting'] = {'calls': context.calls, 'search_calls': context.search_calls,
                'usage': context.usage, 'accounted_tokens': context.accounted_tokens,
                'model_call_receipts': deepcopy(context.model_call_receipts)}
            snapshot['_sources'] = _research_source_fingerprints(sources)
            snapshot['_saved_at'] = lifecycle_clock.now().isoformat()
            journal.record_runtime_checkpoint(snapshot)
            last_runtime_state.clear()
            last_runtime_state.update(snapshot)
            op_record = operations.store.get_operation(operation_id) or {}
            if str(op_record.get('status') or 'running') == 'running':
                inputs_now = RESEARCH_RUN_INPUTS.get(operation_id) or {
                    'turn': turn_meta,
                    'question': effective_question,
                    'captured_at': turn_meta.get('started_at'),
                }
                live_progress = build_progress(
                    operation_id=operation_id,
                    operation_status='running',
                    inputs=inputs_now,
                    checkpoint=snapshot,
                    saved_turn=None,
                    version_id=None,
                    after=0,
                )
                doc = TURN_RECORDS.get(turn_meta['turn_id'])
                if doc:
                    live_progress.update(_turn_progress_fields(doc, 'running', None))
                research_live_broker.publish_progress(operation_id, live_progress)
        def save_runtime(state: dict) -> None:
            # Old workers must not update a checkpoint after another attempt has taken over.
            def save() -> None:
                constructed = state.get('_context_input_records') or []
                if constructed and constructed[-1].get('instruction_sequence'):
                    attempt = constructed[-1]
                    if attempt.get('submission_state') == 'not_started':
                        turn_instructions.awaiting_receipt(*identity, operation_id, 0)
                    elif (state.get('pending') or {}).get('kind') == 'model':
                        turn_instructions.awaiting_receipt(*identity, operation_id, attempt['instruction_sequence'])
                seen = state.get("acknowledged_instruction_sequence", 0)
                if seen and seen > last_runtime_state.get("acknowledged_instruction_sequence", 0):
                    turn_instructions.ack(*identity, operation_id, seen)
                persist_snapshot(state)
            turn_instructions.fenced(*identity, operation_id, save, allow_sealed=True)

        def sync_instructions(state: dict, boundary: str) -> bool:
            doc = TURN_RECORDS[identity[-1]]
            if doc['status'] == 'stopped' or doc['operation_id'] != operation_id:
                raise ProviderFailure('provider_cancelled', 'Research stopped or superseded.', retryable=False)
            previous = state.get('user_instructions') or []
            if not previous or previous[-1]['sequence'] != doc['sequence']:
                state['user_instructions'] = _instruction_view(doc)
            expected = state.get('model_instruction_sequence', 0)
            if boundary == 'submit':
                return not turn_instructions.seal(*identity, expected, operation_id=operation_id,
                                                   persist=lambda: persist_snapshot(state))
            if boundary == 'tool':
                pending = state.get('pending') or {}
                action = f"{pending.get('call_id')}:{pending.get('cursor', 0)}"
                cursor = pending.get('cursor', 0)
                calls = pending.get('calls', [])
                tool_name = calls[cursor].get('name') if 0 <= cursor < len(calls) else None
                if tool_name == 'submit_research' and state.get('_semantic_replay_action') == action:
                    if doc['sequence'] != expected:
                        state['user_instructions'] = _instruction_view(turn_instructions.read(*identity))
                        return True
                    return False
                local_read = tool_name in {'read_sources', 'outline_source', 'search_source', 'read_pages'}
                if turn_instructions.claim_action(*identity, operation_id, action, expected, local_read=local_read):
                    return False
                disposition = turn_instructions.action_status(*identity, operation_id, action, expected)
                if disposition == 'claimed_unknown':
                    raise ApiProblem(409, 'lifecycle_conflict', 'A tool start was recorded without a result.')
                if disposition != 'instruction_changed':
                    raise ProviderFailure('provider_cancelled', 'Research stopped or superseded.', retryable=False)
                state['user_instructions'] = _instruction_view(turn_instructions.read(*identity))
                return True
            return doc['sequence'] > expected

        def publish_stream_event(event: dict[str, Any]) -> None:
            kind = event.get('type')
            if kind == 'delta':
                research_live_broker.publish_delta(
                    operation_id,
                    call_seq=int(event['call_seq']),
                    channel=event['channel'],
                    delta=str(event['delta']),
                    seq=int(event['seq']),
                )
            elif kind == 'reset':
                research_live_broker.publish_reset(
                    operation_id,
                    call_seq=int(event['call_seq']),
                    reason=str(event['reason']),
                )
        def _prior_with_failed_sources(version_obj: Any) -> dict | None:
            if pinned_snapshot is not None:
                # The historical snapshot itself is the isolated context;
                # version prose could contain later or unauthorized sources.
                return {'pinned_continuous_snapshot': authorized_snapshot_context(pinned_snapshot)}
            snapshot_context = authorized_snapshot_context(context_snapshot) if context_snapshot is not None else None
            restricted_snapshot = bool(snapshot_context and snapshot_context.get('restricted_inputs'))
            prior_data = {} if restricted_snapshot else prior_research_input(version_obj)
            # R2-D5: Inject <=2,500-char verified V3a call digest on Turn 1 AND all follow-up turns
            v3a_digest = None if restricted_snapshot else _build_topic_v3a_digest_for_account(
                account_id=account.account_id,
                topic_id=topic_id,
                topic_source_ids={s.source_id for s in sources},
                as_of=topic.request.as_of,
            )
            if prior_data is None:
                if v3a_digest is None and context_snapshot is None:
                    return None
                prior_data = {}
            if v3a_digest is not None:
                prior_data['call_verification_digest'] = v3a_digest
            if context_snapshot is not None:
                prior_data['pinned_continuous_snapshot'] = snapshot_context
            if version_obj is None:
                return prior_data
            failed_records: list[dict[str, Any]] = []
            seen_hosts: set[str] = set()
            for prior_turn in version_obj.content.turns:
                for op_id in getattr(prior_turn, 'operation_ids', ()) or ():
                    op_inputs = RESEARCH_RUN_INPUTS.get(op_id) or {}
                    cp = op_inputs.get('runtime_checkpoint') if isinstance(op_inputs, Mapping) else None
                    for row in (cp.get('failed_source_accesses') or []) if isinstance(cp, Mapping) else []:
                        if isinstance(row, Mapping) and row not in failed_records:
                            failed_records.append(dict(row))
                            if isinstance(row.get('host'), str) and row['host']:
                                seen_hosts.add(row['host'])
                for ev in getattr(prior_turn, 'events', ()) or ():
                    if not isinstance(ev, Mapping) or ev.get('kind') != 'tool' or ev.get('name') != 'acquire_sources':
                        continue
                    summary = ev.get('summary')
                    for item in (summary.get('items') or []) if isinstance(summary, Mapping) else []:
                        if not isinstance(item, Mapping) or item.get('status') in ('acquired', 'completed'):
                            continue
                        host = item.get('host')
                        if isinstance(host, str) and host in seen_hosts:
                            continue
                        rec = {k: item.get(k) for k in ('host', 'status', 'reason') if item.get(k)}
                        if rec and rec not in failed_records:
                            failed_records.append(rec)
            if failed_records:
                prior_data['failed_source_accesses'] = failed_records[-50:]
            return prior_data

        if admitted_continuation.get('runtime') is not None:
            resumed = admitted_continuation['runtime']
            resumed.pop('clarification', None)
            if not resumed.get('submission'):
                resumed['prior_parent_version_id'] = request.parent_version_id
            if (resumed.get('stopped') == 'no_progress'
                    and TURN_RECORDS[identity[-1]]['sequence'] > resumed.get('model_instruction_sequence', 0)):
                resumed.pop('stopped', None)
            save_runtime(admitted_continuation['runtime'])
        try:
            latest_topic = research_topics.get(account.account_id, topic_id)
            parent_now = latest_topic.versions[-1]
            if rebase_base is not None:
                # Build on the version before the replaced turn; the head check above still guards the append.
                parent_now = next(item for item in latest_topic.versions if item.version_id == rebase_base.version_id)
            research_clock = build_research_clock(lifecycle_clock.now())
            # The first question names the topic unless the user already did; an edited first
            # question renames a topic whose title was summarised.
            title_question = None
            renaming = bool(turn_meta.get('replaces_turn_id'))
            if turn_meta.get('index') == 1 and turn_meta.get('question_origin') == 'user':
                current_title, generated = research_topics.title_state(account.account_id, topic_id)
                if not current_title or (generated and renaming):
                    title_question = str(turn_meta.get('question') or '') or None
            pinned_as_of = topic.request.as_of
            if pinned_snapshot is not None:
                try:
                    snap_dt = datetime.fromisoformat(pinned_snapshot.as_of.replace("Z", "+00:00"))
                    if snap_dt.tzinfo is None:
                        snap_dt = snap_dt.replace(tzinfo=timezone.utc)
                    pinned_as_of = min(topic.request.as_of, snap_dt) if topic.request.as_of is not None else snap_dt
                except ValueError:
                    raise ApiProblem(422, "invalid_request", "Pinned snapshot cutoff is invalid.")
            outcome = run_research_agent(question=effective_question, sources=sources, model=provider,
                title_question=title_question,
                on_title=lambda title: research_topics.set_generated_title(
                    account.account_id, topic_id, title, replace_generated=renaming),
                context=context,
                discover=False if pinned_snapshot is not None else discover,
                acquire=acquire if (retrieval_permitted and pinned_snapshot is None) else None,
                fin_data=fin_data if pinned_snapshot is None else None, capabilities=capabilities,
                news_providers=run_news_providers if pinned_snapshot is None else None,
                issuer_docs=(IssuerDocuments(remaining_seconds=lambda: context.budget.deadline - context.now(),
                                             ensure_running=context.ensure_running, reserve_call=context.reserve_search,
                                             now=lifecycle_clock.now) if (retrieval_active and pinned_snapshot is None) else None),
                checkpoint=save_runtime, sync_instructions=sync_instructions, initial_state=admitted_continuation.get('runtime'),
                on_submission=lambda: setattr(http_request.state, 'model_submission_started', True),
                on_stream_event=publish_stream_event,
                as_of=pinned_as_of,
                clock=None if resuming_checkpoint else research_clock,
                now=lifecycle_clock.now, ocr_pages=ocr_pages_callback,
                prior=None if resuming_checkpoint else _prior_with_failed_sources(parent_now), focus=focus)
            _raise_if_operation_cancelled(operation_id)
            job = RESEARCH_WORK[operation_id]
            pending = last_runtime_state.get('pending') or {}
            last_failure = next((event for event in reversed(last_runtime_state.get('events', []))
                                 if event.get('kind') == 'model_failure'), {})
            retryable_outcome = outcome.reason in {
                'incomplete_model_response', 'provider_timeout', 'provider_rate_limited', 'provider_output_truncated',
                'provider_transport_error', 'provider_context_limit'}
            settled = (not pending and last_failure.get('external_state') != 'unknown'
                       and not (RESEARCH_RUN_INPUTS.get(operation_id) or {}).get('recovery_pending'))
            new_guidance = (outcome.reason in {'no_submission', 'no_progress'}
                            and TURN_RECORDS[identity[-1]]['sequence'] > last_runtime_state.get('model_instruction_sequence', 0))
            if (retryable_outcome or new_guidance) and settled:
                signature = content_hash({'reason': outcome.reason, 'reads': last_runtime_state.get('read_ranges'),
                                          'facts': last_runtime_state.get('facts'),
                                          'sequence': last_runtime_state.get('model_instruction_sequence', 0)})
                if signature != job.get('retry_signature') and not any(guard(last_runtime_state) for guard in (
                        runtime_timeout_loop_blocked, runtime_interruption_no_progress_blocked, runtime_truncation_loop_blocked)):
                    RESEARCH_WORK.put(operation_id, {**job, 'retry_signature': signature,
                                      'resume_after': (lifecycle_clock.now() + timedelta(seconds=0 if new_guidance else 5)).isoformat()})
                    raise ApiProblem(503, 'internal_error', 'Research will resume from its settled checkpoint.',
                                     retryable=True)
            result = persister.finalize_turn(
                operation_id=operation_id,
                parent_version=parent_now,
                operation_started_at=(operations.store.get_operation(operation_id) or {}).get('created_at'),
                outcome=outcome,
                runtime_state=last_runtime_state,
                context=context,
                finished_at=lifecycle_clock.now(),
                default_search_status=search_status,
                official_fetch_status=official_fetch_status,
            )
            doc = turn_instructions.read(*identity)
            result.content.turns[-1].lifecycle_status = 'completed'
            result.content.turns[-1].user_instructions = _saved_instructions(doc, last_runtime_state, result.content)
            if rebase_base is not None and result.content.turns[-1].reason != 'submitted':
                # A regeneration only replaces the answer when the model submitted research; a
                # provider failure, timeout or exhausted budget leaves the previous answer current.
                raise ApiProblem(409, 'lifecycle_conflict', 'The regenerated answer did not finish; the previous answer is unchanged.')
            job = RESEARCH_WORK[operation_id]
            # The validated candidate permits local delivery after a failed version write.
            def stage_delivery() -> None:
                RESEARCH_WORK.put(operation_id, {**job, 'result': result.model_dump(mode='json')})
            if outcome.reason == 'awaiting_user' and isinstance(last_runtime_state.get('clarification'), dict):
                if not turn_instructions.wait_for_user(*identity, operation_id,
                        last_runtime_state.get('model_instruction_sequence', 0), last_runtime_state['clarification'],
                        persist=stage_delivery):
                    raise ApiProblem(503, 'internal_error', 'Research changed while requesting clarification.', retryable=True)
            elif doc['status'] == 'sealed':
                turn_instructions.fenced(*identity, operation_id, stage_delivery, allow_sealed=True)
            else:
                # Budget and terminal provider failures may prevent another model call.
                # Finalize the instruction receipts under the same fence as the candidate.
                def finish_with_limits() -> None:
                    latest = turn_instructions.read(*identity)
                    result.content.turns[-1].user_instructions = _saved_instructions(latest, last_runtime_state, result.content)
                    stage_delivery()
                closing_sequence = (last_runtime_state.get('model_instruction_sequence', 0)
                                    if outcome.reason in {'no_submission', 'no_progress'} else doc['sequence'])
                if not turn_instructions.seal(*identity, closing_sequence, operation_id=operation_id,
                                              persist=finish_with_limits):
                    raise ApiProblem(409, 'lifecycle_conflict', 'The research task changed during finalization.',
                                     retryable=True)
            return result, topic_id
        except (ProviderFailure, ApiProblem):
            raise
        except Exception:
            persister.record_failed_checkpoint(operation_id, last_runtime_state)
            raise

    def commit(_operation_id: str, result: BaseModel) -> None:
        assert isinstance(result, ResearchRunResult)
        saved = turn_instructions.fenced(*identity, _operation_id, lambda: persister.commit_result(
            operation_id=_operation_id, result=result, runtime_state=last_runtime_state,
        ), allow_sealed=True, allow_waiting=True)

        turn_doc = turn_instructions.read(*identity)
        _update_turn_status(topic_id, _operation_id,
                            'awaiting_user' if turn_doc['status'] == 'awaiting_user' else 'completed', saved.version_id)
        RESEARCH_WORK.delete(_operation_id)

    def record_inputs(operation_id: str) -> None:
        current_status = TURN_STATUS.get(topic_id)
        if continuation_input is None and current_status and current_status.get('owner_id') == account.account_id and current_status.get('logical_status') == 'awaiting_user':
            raise ApiProblem(409, 'lifecycle_conflict', 'Answer or stop the waiting research turn first.')
        for job_id, job in RESEARCH_WORK.items():
            if (job['account_id'] == account.account_id and job['topic_id'] == topic_id
                    and job_id != (continuation_input or {}).get('operation_id')):
                raise ApiProblem(409, 'lifecycle_conflict', 'The existing research turn is still active.')
        # Write before any external call, within operation admission. Replays do
        # not replace the original snapshot or send the provider another request.
        # The shared topic lock remains held through PostgreSQL admission; the
        # memory operation store serializes admissions with its condition lock.
        # Thus different keys cannot start concurrent runs for the same topic.
        def has_running_research() -> bool:
            endpoint = f"/v1/research/topics/{topic_id}/runs"
            owner = f"account:{account.account_id}"
            for other_id, session in operations.store.session_ids().items():
                if session != topic_id or other_id == operation_id:
                    continue
                record = operations.store.get_operation(other_id)
                if (record and record.get('owner_subject') == owner and record.get('endpoint') == endpoint and
                        record.get('status') in {'pending', 'running'}):
                    return True
            return False
        if research_topics.get(account.account_id, topic_id).versions[-1].version_id != request.parent_version_id:
            raise ApiProblem(409, 'lifecycle_conflict', 'Research changed before the run was admitted.')
        if has_running_research():
            raise ApiProblem(409, 'lifecycle_conflict', 'Another research run is already active for this topic.')
        if continuation_input is not None:
            prior_id = continuation_input['operation_id']
            original = RESEARCH_RUN_INPUTS.get(prior_id) or {}
            prior_operation = operations.store.get_operation(prior_id) or {}
            snapshot = original.get('runtime_checkpoint') or {}
            unstarted = bool(background and continuation_input.get('unstarted') and not snapshot
                             and not original.get('recovery_pending'))
            if prior_operation.get('status') in {'pending', 'running'}:
                raise ApiProblem(409, 'lifecycle_conflict', 'The original run is still active.')
            if (original.get('owner_id') != account.account_id or original.get('topic_id') != topic_id
                    or continuation_input.get('parent_version_id') != request.parent_version_id
                    or original.get('runtime_binding') != _runtime_provider_binding(provider, http_request)
                    or original.get('question_sha256') != sha256(effective_question.encode('utf-8')).hexdigest()
                    or original.get('as_of') != (topic.request.as_of.isoformat() if topic.request.as_of else None)
                    or original.get('scope_sha256') != (sha256(topic.request.scope.encode('utf-8')).hexdigest() if topic.request.scope else None)
                    or _stored_form(original.get('sources') if unstarted else snapshot.get('_sources')) != _stored_form(_research_source_fingerprints(sources))
                    or _stored_form({k: v for k, v in (original.get('runtime_request') or {}).items() if k != 'parent_version_id'}) !=
                       _stored_form({k: v for k, v in request.model_dump(mode='json').items() if k != 'parent_version_id'})):
                raise ApiProblem(409, 'lifecycle_conflict', 'Research inputs or provider configuration changed.')
            max_history_chars: int | None = None
            policy_input_limit = getattr(getattr(provider, 'policy', None), 'max_input_tokens', None)
            if type(policy_input_limit) is int and policy_input_limit > 0:
                max_history_chars = max(2_000, policy_input_limit * 2)
            if not unstarted:
                admitted_continuation['runtime'] = RecoveryJournal(
                    RESEARCH_RUN_INPUTS, prior_id, account.account_id,
                ).claim_runtime_continuation(operation_id, max_history_chars=max_history_chars,
                                             saved_turn=_agent_turn_for(parent_version, prior_id))
        previous = continuation_input['operation_id'] if continuation_input else None
        old_turn = TURN_RECORDS.get(turn_meta['turn_id'])
        TURN_RECORDS.put(operation_id, {'account_id': account.account_id, 'topic_id': topic_id,
                                        'turn_id': turn_meta['turn_id']})
        try:
            turn_instructions.begin(*identity, operation_id, previous_operation_id=previous if old_turn else None,
                                    allow_reopen=not background and bool(previous),
                                    require_waiting=bool(continuation_input and not background and snapshot.get('clarification')))
        except (InstructionNotFound, InstructionConflict, InstructionInvalid) as error:
            raise _turn_http_error(error) from error
        TURN_STATUS.put(topic_id, {'owner_id': account.account_id, 'topic_id': topic_id,
                                   'turn_id': turn_meta['turn_id'], 'current_operation_id': operation_id,
                                   'logical_status': 'running'})
        RESEARCH_WORK.put(operation_id, {
            'account_id': account.account_id, 'topic_id': topic_id, 'turn_id': turn_meta['turn_id'],
            'client_ip': getattr(http_request.state, 'client_ip', '0.0.0.0'),
            'session_id': getattr(http_request.state, 'session_id', None),
            'retry_signature': (RESEARCH_WORK.get(previous) or {}).get('retry_signature') if previous else None,
        })
        if previous:
            RESEARCH_WORK.delete(previous)
        policy = getattr(provider, "policy", None)
        RESEARCH_RUN_INPUTS.put(operation_id, {
            "schema_version": "1", "operation_id": operation_id, "owner_id": account.account_id,
            "runtime_binding": _runtime_provider_binding(provider, http_request),
            "runtime_request": request.model_dump(mode="json"),
            "runtime_origin_captured_at": continuation_input["captured_at"] if continuation_input else lifecycle_clock.now().isoformat(),
            "runtime_previous_operation_id": continuation_input['operation_id'] if continuation_input else None,
            "topic_id": topic_id, "parent_version_id": request.parent_version_id,
            "captured_at": lifecycle_clock.now().isoformat(),
            "question_origin": question_origin,
            "question": effective_question,
            "turn": {**turn_meta, "operation_ids": [*turn_meta["operation_ids"], operation_id]},
            **({"default_task": DOCUMENT_OVERVIEW_QUESTION} if question_origin == "document_overview_default" else {}),
            "question_sha256": sha256(effective_question.encode("utf-8")).hexdigest(),
            **({"scope_sha256": sha256(topic.request.scope.encode("utf-8")).hexdigest()} if topic.request.scope else {}),
            "as_of": topic.request.as_of.isoformat() if topic.request.as_of else None,
            "sources": _research_source_fingerprints(sources),
            "budget": {key: value for key, value in _request_payload(request).items() if key != "question_override"},
            **({"planned_official_source_id": official_source_id(operation_id)}
               if request.auto_fetch_official else {}),
            "model": getattr(getattr(provider, "settings", None), "model", None),
            "provider": getattr(provider, "name", None),
            "provider_limits": {key: getattr(policy, key, None) for key in
                                ("max_input_tokens", "max_output_tokens", "timeout_seconds")},
            "system_prompt_sha256": sha256(RUNTIME_SYSTEM.encode("utf-8")).hexdigest(),
            "selection_method": RESEARCH_SELECTION_METHOD,
            "method_packs": ((RESEARCH_RUN_INPUTS.get(continuation_input['operation_id']) or {}).get('method_packs', [])
                             if continuation_input is not None else method_pack_records(effective_question)),
        })

    # Existing operation receipts have a v1 endpoint constraint. The v1 alias
    # above is a real route and keeps old receipt readers compatible.
    result, replayed = operations.submit_async(endpoint=f"/v1/research/topics/{topic_id}/runs",
        idempotency_key=idempotency_key, owner_subject=f"account:{account.account_id}",
        request_payload=run_request_payload, result_field="research", build_result=build,
        session_id=topic_id, before_accept=record_inputs, commit_result=commit)
    _mark_replay(response, replayed)
    stored = RESEARCH_RUN_INPUTS[result.operation.operation_id]
    return ResearchStartResponse(operation=result.operation, turn_id=stored["turn"]["turn_id"])


def _agent_turn_for(version: Any, operation_id: str) -> ResearchTurn | None:
    """The agent-saved turn whose latest operation is this one, if the version still ends with it."""
    if version.created_by != 'agent' or not version.content.turns:
        return None
    turn = version.content.turns[-1]
    return turn if turn.operation_ids[-1] == operation_id else None


def _record_failed_checkpoint_version(operation_id: str, runtime_state: Mapping[str, Any]) -> None:
    """Record the checkpoint version that failed locally so recovery requires explicit migration."""
    record_failed_checkpoint_version(RESEARCH_RUN_INPUTS, operation_id, runtime_state)


@app.get("/v2/research/topics/{topic_id}/runs/{operation_id}/recovery-status", include_in_schema=False)
def get_research_recovery_status(topic_id: str, operation_id: str, http_request: Request) -> dict:
    """Read eligibility without consuming the checkpoint; admission rechecks it."""
    account = _authenticated_account(http_request.headers.get('Authorization'))
    operations.require_owner(operation_id, f'account:{account.account_id}')
    try:
        topic = research_topics.get(account.account_id, topic_id)
    except TopicNotFound as error:
        raise ApiProblem(404, 'not_found', 'Research topic not found.') from error
    inputs = RESEARCH_RUN_INPUTS.get(operation_id)
    operation = operations.store.get_operation(operation_id) or {}
    if inputs and inputs.get('owner_id') == account.account_id and inputs.get('topic_id') == topic_id and _replaces_turn(inputs):
        return {'can_continue': False, 'can_deliver': False,
                'reason': 'running' if operation.get('status') in {'pending', 'running'} else 'replaced_turn_run',
                'checkpoint': None, 'version_id': None}
    if inputs and inputs.get('owner_id') == account.account_id and inputs.get('topic_id') == topic_id and inputs.get('runtime_checkpoint'):
        checkpoint = inputs['runtime_checkpoint']
        pending = checkpoint.get('pending') or {}
        unknown = pending.get('kind') not in (None, 'tool_batch', 'model_returned')
        latest = topic.versions[-1]
        reason = None
        try:
            saved_request = ResearchRunRequest.model_validate(inputs['runtime_request'])
            provider, _ = _model_provider_for_request(http_request, research=True)
            if isinstance(provider, OpenAICompatibleLlmProvider):
                provider = provider.for_research(saved_request.max_input_tokens_per_call)
            elif saved_request.max_input_tokens_per_call is not None and callable(getattr(provider, 'complete_turn', None)):
                from dataclasses import replace
                provider.policy = replace(provider.policy, max_input_tokens=saved_request.max_input_tokens_per_call)
            sources = [research_sources.get(account.account_id, row['source_id']) for row in checkpoint['_sources']]
            question = saved_request.question_override or topic.request.question or DOCUMENT_OVERVIEW_QUESTION
            from .research_historical_calculations import saved_historical_binding_valid
            submission = checkpoint.get('submission') or {}
            if (inputs.get('runtime_binding') != _runtime_provider_binding(provider, http_request)
                or _stored_form(checkpoint['_sources']) != _stored_form(_research_source_fingerprints(sources))
                or inputs.get('question_sha256') != sha256(question.encode('utf-8')).hexdigest()
                or inputs.get('scope_sha256') != (sha256(topic.request.scope.encode('utf-8')).hexdigest() if topic.request.scope else None)
                or inputs.get('as_of') != (topic.request.as_of.isoformat() if topic.request.as_of else None)
                or (submission.get('status') == 'completed' and not saved_historical_binding_valid(
                    question, checkpoint, {s.source_id: s for s in sources}, topic.request.as_of,
                    parent_version_id=inputs['parent_version_id']))
                or (latest.version_id != inputs['parent_version_id'] and
                    (latest.review != 'draft' or _agent_turn_for(latest, operation_id) is None))):
                reason = 'changed'
        except (ValueError, TypeError, KeyError, SourceNotFound, ApiProblem):
            reason = 'unavailable'
        saved_turn = _agent_turn_for(latest, operation_id)
        if operation.get('status') in {'pending', 'running'}: reason = 'running'
        elif inputs.get('runtime_continuation_operation_id'): reason = 'already_used'
        elif unknown: reason = 'unknown_external'
        elif checkpoint.get('submission') and getattr(saved_turn, 'status', None) == 'completed': reason = 'unavailable'
        elif reason is None and runtime_poison_pill_blocked(
            checkpoint,
            operation=operation,
            operation_events=operations.store.get_events(operation_id),
            inputs=inputs,
        ):
            reason = 'non_retryable_local_error'
        elif reason is None and runtime_truncation_loop_blocked(checkpoint, saved_turn=saved_turn): reason = 'repeated_truncation'
        elif reason is None and runtime_interruption_no_progress_blocked(checkpoint): reason = 'repeated_interruption_no_progress'
        elif reason is None and runtime_timeout_loop_blocked(checkpoint, saved_turn=saved_turn): reason = 'repeated_timeout'
        payload: dict[str, Any] = {
            'can_continue': reason is None and not checkpoint.get('submission'),
            'can_deliver': reason is None and bool(checkpoint.get('submission')),
            'reason': reason,
            'checkpoint': pending.get('kind') or 'runtime',
            'version_id': latest.version_id,
        }
        if reason == 'non_retryable_local_error':
            payload['recoverable'] = False
        return payload
    # Only native runtime checkpoints can be continued or delivered.
    return {'can_continue': False, 'can_deliver': False,
            'reason': 'running' if operation.get('status') in {'pending', 'running'} else 'no_checkpoint',
            'checkpoint': None, 'version_id': None}


@app.post("/v2/research/topics/{topic_id}/runs/{operation_id}/continue", response_model=OperationResponse,
          response_model_exclude_none=True, status_code=202, include_in_schema=False)
def continue_research_run(topic_id: str, operation_id: str, response: Response,
                          idempotency_key: IdempotencyKey, http_request: Request) -> OperationResponse:
    """Continue from a server-owned, fully settled research stage checkpoint."""
    account = _authenticated_account(http_request.headers.get('Authorization'))
    return _continue_research_for_account(topic_id, operation_id, response, idempotency_key, http_request, account)


def _continue_research_for_account(topic_id: str, operation_id: str, response: Response,
                                   idempotency_key: str, http_request: Request, account: LocalAccount,
                                   *, background: bool = False) -> OperationResponse:
    operations.require_owner(operation_id, f'account:{account.account_id}')
    try:
        topic = research_topics.get(account.account_id, topic_id)
    except TopicNotFound as error:
        raise ApiProblem(404, 'not_found', 'Research topic not found.') from error
    inputs = RESEARCH_RUN_INPUTS.get(operation_id)
    if not inputs or inputs.get('owner_id') != account.account_id or inputs.get('topic_id') != topic_id:
        raise ApiProblem(404, 'not_found', 'Research run inputs not found.')
    if _replaces_turn(inputs) and not background:
        raise ApiProblem(409, 'lifecycle_conflict', 'A regenerated answer cannot be continued; regenerate it again.')
    # Resolve an already admitted continuation using its original, server-owned
    # request before checking today's version. A new key still goes through CAS.
    continuation_id = inputs.get('runtime_continuation_operation_id')
    if continuation_id:
        prior = RESEARCH_RUN_INPUTS.get(continuation_id) or {}
        if (prior.get('owner_id') == account.account_id and prior.get('topic_id') == topic_id
                and prior.get('runtime_previous_operation_id') == operation_id and prior.get('runtime_request')):
            try:
                replay_request = ResearchRunRequest.model_validate(prior['runtime_request'])
            except (ValueError, TypeError):
                replay_request = None
            if replay_request is not None:
                existing = operations.replay_async(
                    endpoint=f'/v1/research/topics/{topic_id}/runs', idempotency_key=idempotency_key,
                    owner_subject=f'account:{account.account_id}',
                    request_payload=replay_request.model_dump(mode='json', exclude_unset=True))
                if existing is not None:
                    if existing.operation.operation_id != continuation_id:
                        raise ApiProblem(409, 'idempotency_conflict', 'The idempotency key belongs to another research run.')
                    _mark_replay(response, True)
                    return existing
    checkpoint = inputs.get('runtime_checkpoint') or {}
    if not checkpoint or not inputs.get('runtime_request'):
        raise ApiProblem(409, 'lifecycle_conflict', 'No runtime checkpoint is available.')
    try:
        continuation_request = ResearchRunRequest.model_validate(inputs['runtime_request'])
        source_ids = [item['source_id'] for item in checkpoint['_sources']]
        source_by_id = {sid: research_sources.get(account.account_id, sid) for sid in source_ids}
    except (ValueError, TypeError, KeyError, SourceNotFound) as error:
        raise ApiProblem(409, 'lifecycle_conflict', 'The saved runtime inputs are unavailable.') from error
    parent = topic.versions[-1]
    from .research_historical_calculations import saved_historical_binding_valid
    if (checkpoint.get('submission') or {}).get('status') == 'completed' and not saved_historical_binding_valid(
        inputs['question'], checkpoint, source_by_id, topic.request.as_of, parent_version_id=inputs['parent_version_id'],
    ):
        raise ApiProblem(409, 'lifecycle_conflict', 'The saved historical calculation no longer matches the request or source.')
    saved_turn = _agent_turn_for(parent, operation_id)
    if checkpoint.get('submission') and saved_turn is not None and saved_turn.status == 'completed':
        raise ApiProblem(409, 'lifecycle_conflict', 'This research submission was already saved.')
    if runtime_poison_pill_blocked(
        checkpoint,
        operation=operations.store.get_operation(operation_id) or {},
        operation_events=operations.store.get_events(operation_id),
        inputs=inputs,
    ):
        raise ApiProblem(409, 'lifecycle_conflict', _POISON_PILL_MESSAGE)
    if runtime_truncation_loop_blocked(checkpoint, saved_turn=saved_turn):
        raise ApiProblem(409, 'lifecycle_conflict', _REPEATED_TRUNCATION_MESSAGE)
    if runtime_interruption_no_progress_blocked(checkpoint):
        raise ApiProblem(409, 'lifecycle_conflict', _REPEATED_INTERRUPTION_MESSAGE)
    if runtime_timeout_loop_blocked(checkpoint, saved_turn=saved_turn):
        raise ApiProblem(409, 'lifecycle_conflict', _REPEATED_TIMEOUT_MESSAGE)
    if parent.version_id != inputs['parent_version_id']:
        if parent.review != 'draft' or saved_turn is None:
            raise ApiProblem(409, 'lifecycle_conflict', 'Research changed after the checkpoint.')
        continuation_request = continuation_request.model_copy(update={'parent_version_id': parent.version_id})
    http_request.state.research_continuation = {'operation_id': operation_id, 'source_ids': source_ids,
        'captured_at': inputs.get('runtime_origin_captured_at', inputs['captured_at']), 'parent_version_id': parent.version_id}
    return _start_research_for_account(topic_id, continuation_request, response, idempotency_key,
                                       http_request, account, background=background)


@app.post("/v2/research/topics/{topic_id}/runs/{operation_id}/recover", response_model=OperationResponse,
          response_model_exclude_none=True, status_code=202, include_in_schema=False)
def recover_research_run(topic_id: str, operation_id: str, response: Response,
                         idempotency_key: IdempotencyKey, http_request: Request) -> OperationResponse:
    """Deliver a committed checkpoint without replaying uncertain external work."""
    account = _authenticated_account(http_request.headers.get('Authorization'))
    owner = f'account:{account.account_id}'
    operations.require_owner(operation_id, owner)
    runtime_inputs = RESEARCH_RUN_INPUTS.get(operation_id) or {}
    checkpoint = runtime_inputs.get('runtime_checkpoint')
    if not checkpoint or not checkpoint.get('submission'):
        raise ApiProblem(409, 'lifecycle_conflict', 'No completed runtime submission is available for recovery.')
    return continue_research_run(topic_id, operation_id, response, idempotency_key, http_request)


def _review_edits_after(versions: list[ResearchVersion], base_index: int) -> bool:
    """Whether a user-made version after ``base_index`` changed content (not just attached sources)."""
    for previous, version in zip(versions[base_index:], versions[base_index + 1:]):
        if version.created_by == "user" and version.content.model_dump(mode="json") != previous.content.model_dump(mode="json"):
            return True
    return False


def _replaces_turn(inputs: Mapping[str, Any] | None) -> bool:
    """Runs that regenerate an answer are not resumable: their partial state would land on the old head."""
    return bool(((inputs or {}).get("turn") or {}).get("replaces_turn_id"))


def _turn_http_error(error: Exception) -> ApiProblem:
    if isinstance(error, InstructionNotFound):
        return ApiProblem(404, 'not_found', 'Research turn not found.')
    if isinstance(error, InstructionInvalid):
        return ApiProblem(422, 'invalid_request', str(error))
    code = 'idempotency_conflict' if 'idempotency' in str(error) else 'lifecycle_conflict'
    return ApiProblem(409, code, str(error))


@app.post('/v2/research/topics/{topic_id}/turns/{turn_id}/instructions',
          status_code=201, response_model=ResearchInstruction, include_in_schema=False)
def append_research_instruction(topic_id: str, turn_id: str, request: ResearchInstructionInput,
                                http_request: Request, response: Response, idempotency_key: IdempotencyKey) -> dict:
    account = _authenticated_account(http_request.headers.get('Authorization'))
    try:
        research_topics.get(account.account_id, topic_id)
        identity = (account.account_id, topic_id, turn_id)
        item, created = turn_instructions.append(*identity, request.text, idempotency_key)
        doc = turn_instructions.read(*identity)
    except TopicNotFound as error:
        raise ApiProblem(404, 'not_found', 'Research topic not found.') from error
    except (InstructionNotFound, InstructionConflict, InstructionInvalid) as error:
        raise _turn_http_error(error) from error
    response.status_code = 201 if created else 200
    _mark_replay(response, not created)
    receipt = _instruction_view(doc)[item['sequence'] - 1]
    if created:
        run_id = doc['operation_id']
        record = RESEARCH_RUN_INPUTS.get(run_id)
        if record:
            progress = _build_research_run_progress_view(
                research_topics.get(account.account_id, topic_id), operations._cache_operation(run_id), record, after=0)
            research_live_broker.publish_progress(run_id, progress)
    return receipt


@app.post('/v2/research/topics/{topic_id}/turns/{turn_id}/stop', response_model=ResearchTurnStopped, include_in_schema=False)
def stop_research_turn(topic_id: str, turn_id: str, http_request: Request, idempotency_key: IdempotencyKey) -> dict:
    account = _authenticated_account(http_request.headers.get('Authorization'))
    try:
        research_topics.get(account.account_id, topic_id)
        doc = turn_instructions.stop(account.account_id, topic_id, turn_id, idempotency_key=idempotency_key)
    except TopicNotFound as error:
        raise ApiProblem(404, 'not_found', 'Research topic not found.') from error
    except (InstructionNotFound, InstructionConflict) as error:
        raise _turn_http_error(error) from error
    run_id = doc['operation_id']
    operation = operations._cache_operation(run_id)
    if operation.status in {'running', 'pending'}:
        operations.cancel(run_id, operation.cancel_token, idempotency_key, owner_subject=f'account:{account.account_id}')
    _deliver_cancelled_research(run_id, account.account_id)
    _update_turn_status(topic_id, run_id, 'stopped')
    RESEARCH_WORK.delete(run_id)
    return {'turn_id': turn_id, 'status': 'stopped'}


@app.post('/v2/research/topics/{topic_id}/turns/{turn_id}/accept-findings', include_in_schema=False)
def accept_research_findings(topic_id: str, turn_id: str, http_request: Request) -> dict:
    account = _authenticated_account(http_request.headers.get('Authorization'))
    try:
        topic = research_topics.get(account.account_id, topic_id)
        identity = (account.account_id, topic_id, turn_id)
        doc = turn_instructions.read(*identity)
        operation_id = doc['operation_id']
        version = next((v for v in reversed(topic.versions) if _agent_turn_for(v, operation_id)), None)
        operation = operations._cache_operation(operation_id)
        if version is None or operation.status in {'pending', 'running'}:
            raise InstructionConflict('findings are still being saved')
        turn = _agent_turn_for(version, operation_id)
        if turn is None or not (turn.report.strip() or (turn.partial_notes or '').strip() or any(p.answer.strip() for p in turn.question_parts)):
            raise InstructionConflict('no readable findings are available to accept')
        turn_instructions.accept_findings(*identity, operation_id, version.version_id)
    except TopicNotFound as error:
        raise ApiProblem(404, 'not_found', 'Research topic not found.') from error
    except (InstructionNotFound, InstructionConflict) as error:
        raise _turn_http_error(error) from error
    _update_turn_status(topic_id, operation_id, 'completed', version.version_id)
    return {'turn_id': turn_id, 'status': 'completed', 'version_id': version.version_id}


def _reconcile_research_work() -> None:
    """Only jobs admitted with automatic continuation are eligible for this sweep."""
    try:
        operations.recover_expired_leases()
    except Exception:
        logging.getLogger(__name__).exception("Unable to recover expired operation leases")
    try:
        _reconcile_orphaned_earnings_squads()
    except Exception:
        logging.getLogger(__name__).exception("Unable to reconcile orphaned earnings squad runs")
    if not RESEARCH_WORK:
        return
    for operation_id, work in list(RESEARCH_WORK.items()):
        try:
            _reconcile_research_attempt(operation_id, work)
        except Exception:
            # Storage/network outages on one topic must not starve other ready turns.
            logging.getLogger(__name__).exception('Unable to reconcile research attempt %s', operation_id)


def _reconcile_research_attempt(operation_id: str, work: dict, *, now: datetime | None = None) -> None:
    operation = operations.store.get_operation(operation_id) or {}
    if operation.get('status') in {'running', 'pending'}:
        return
    if work.get('resume_after') and datetime.fromisoformat(work['resume_after']) > (now or lifecycle_clock.now()):
        return
    account_id, topic_id, turn_id = (work[key] for key in ('account_id', 'topic_id', 'turn_id'))
    identity = (account_id, topic_id, turn_id)
    doc = TURN_RECORDS.get(turn_id) or {}
    if doc.get('operation_id') != operation_id or doc.get('account_id') != account_id:
        RESEARCH_WORK.delete(operation_id)
        return
    account = ACCOUNTS.get(account_id)
    if not account or account.deleted_at:
        RESEARCH_WORK.delete(operation_id)
        return
    try:
        topic = research_topics.get(account_id, topic_id)
    except TopicNotFound:
        RESEARCH_WORK.delete(operation_id)
        return
    if operation.get('status') == 'cancelled' or doc['status'] == 'stopped':
        if doc['status'] == 'open':
            turn_instructions.stop(*identity)
        _deliver_cancelled_research(operation_id, account_id)
        _update_turn_status(topic_id, operation_id, 'stopped')
        RESEARCH_WORK.delete(operation_id)
        return
    delivered = next((v for v in reversed(topic.versions) if _agent_turn_for(v, operation_id)), None)
    if delivered:
        _update_turn_status(topic_id, operation_id, 'awaiting_user' if doc['status'] == 'awaiting_user' else 'completed', delivered.version_id)
        RESEARCH_WORK.delete(operation_id)
        return
    inputs = RESEARCH_RUN_INPUTS.get(operation_id) or {}
    cp = inputs.get('runtime_checkpoint') or {}
    if topic.versions[-1].version_id != inputs.get('parent_version_id'):
        # A user edit supersedes the candidate. Never publish it over the new head.
        _update_turn_status(topic_id, operation_id, 'failed')
        RESEARCH_WORK.delete(operation_id)
        if doc['status'] == 'open':
            turn_instructions.seal(*identity, doc['sequence'], operation_id=operation_id)
        return
    if work.get('result') or (doc['status'] == 'sealed' and cp.get('submission')):
        def deliver() -> None:
            if RESEARCH_WORK.get(operation_id) is None:
                return
            if work.get('result'):
                source_records = cp.get('_sources', [])
                try:
                    current_sources = [research_sources.get(account_id, row['source_id']) for row in source_records]
                except SourceNotFound:
                    current_sources = []
                if _stored_form(source_records) != _stored_form(_research_source_fingerprints(current_sources)):
                    _update_turn_status(topic_id, operation_id, 'failed')
                    RESEARCH_WORK.delete(operation_id)
                    return
                from .research_historical_calculations import saved_historical_binding_valid
                if (cp.get('submission') or {}).get('status') == 'completed' and not saved_historical_binding_valid(
                    inputs['question'], cp, {s.source_id: s for s in current_sources}, topic.request.as_of,
                    parent_version_id=inputs['parent_version_id'],
                ):
                    _update_turn_status(topic_id, operation_id, 'failed')
                    RESEARCH_WORK.delete(operation_id)
                    return
                candidate = ResearchRunResult.model_validate(work['result'])
                sources = list(dict.fromkeys([*topic.versions[-1].source_ids,
                    *(row['source_id'] for row in cp.get('_sources', []))]))
                chain = ResearchVersionChain(research_topics, account_id, topic_id, candidate.parent_version_id, sources)
                saved = chain.save(chain.current(), candidate.content)
                _update_turn_status(topic_id, operation_id, 'awaiting_user' if doc['status'] == 'awaiting_user' else 'completed', saved.version_id)
            else:
                _deliver_saved_research(operation_id, account_id, reason=None)
            RESEARCH_WORK.delete(operation_id)
        turn_instructions.fenced(*identity, operation_id, deliver, allow_sealed=True, allow_waiting=True)
        return
    pending = cp.get('pending') or {}
    last_failure = next((e for e in reversed(cp.get('events', [])) if e.get('kind') == 'model_failure'), {})
    cursor = pending.get('cursor', 0)
    calls = pending.get('calls', [])
    action = f"{pending.get('call_id')}:{cursor}"
    review_pending = cp.get('_semantic_pending') or {}
    returned_review = (pending.get('kind') == 'tool_batch' and type(cursor) is int and 0 <= cursor < len(calls)
                       and calls[cursor].get('name') == 'submit_research'
                       and (review_pending.get('phase') == 'returned' or cp.get('_semantic_replay_action') == action))
    claimed = (pending.get('kind') == 'tool_batch' and turn_instructions.action_status(
        *identity, operation_id, action,
        cp.get('model_instruction_sequence', 0)) == 'claimed_unknown' and not returned_review)
    if claimed or last_failure.get('external_state') == 'unknown' or pending.get('kind') not in {
            None, 'model_returned', 'tool_batch'}:
        def finish_unknown() -> None:
            _update_turn_status(topic_id, operation_id, 'failed')
            _deliver_saved_research(operation_id, account_id, reason='external_result_unknown')
            RESEARCH_WORK.delete(operation_id)
        turn_instructions.seal(*identity, doc['sequence'], operation_id=operation_id, persist=finish_unknown)
        return
    if not cp:
        # The seed lives in the admission journal; prior to the first checkpoint no model was sent.
        # An unstarted worker may be adopted using the same admission guard and original binding.
        retryable = any(ev.get('event') == 'operation.error' and ev.get('retryable') is True
                        for ev in operations.store.get_events(operation_id))
        if not retryable or inputs.get('recovery_pending') or not inputs.get('runtime_request'):
            def end_without_version() -> None:
                _update_turn_status(topic_id, operation_id, 'failed')
                RESEARCH_WORK.delete(operation_id)
            turn_instructions.seal(*identity, doc['sequence'], operation_id=operation_id,
                                   persist=end_without_version)
            return
    request = Request({'type': 'http', 'headers': [], 'method': 'POST', 'path': '/'})
    request.state.client_ip = work.get('client_ip', '0.0.0.0')
    request.state.session_id = work.get('session_id')
    try:
        if cp:
            _continue_research_for_account(topic_id, operation_id, Response(), 'auto-' + operation_id,
                                           request, account, background=True)
        else:
            seed = ResearchRunRequest.model_validate(inputs['runtime_request'])
            request.state.research_continuation = {
                'operation_id': operation_id, 'source_ids': [row['source_id'] for row in inputs['sources']],
                'captured_at': inputs['runtime_origin_captured_at'], 'parent_version_id': inputs['parent_version_id'],
                'unstarted': True}
            _start_research_for_account(topic_id, seed, Response(), 'auto-' + operation_id, request, account,
                                        background=True)
    except (InstructionConflict, ApiProblem) as error:
        if RESEARCH_WORK.get(operation_id) is None:
            return  # Another reconciler admitted the same continuation.
        if isinstance(error, ApiProblem) and error.retryable:
            return
        # Unknown external work or a changed binding cannot authorize another external call.
        def close_local() -> None:
            _update_turn_status(topic_id, operation_id, 'failed')
            _deliver_saved_research(operation_id, account_id, reason='recovery_unavailable')
            RESEARCH_WORK.delete(operation_id)
        turn_instructions.seal(*identity, doc['sequence'], operation_id=operation_id, persist=close_local)


def _topic_has_active_run(account_id: str, topic_id: str) -> bool:
    with _ACTIVE_SQUAD_LOCK:
        active = _ACTIVE_SQUAD_RUNS.get((account_id, topic_id))
        if active is not None:
            thread_obj = active.get("thread") if isinstance(active, Mapping) else None
            if thread_obj is None or (callable(getattr(thread_obj, "is_alive", None)) and thread_obj.is_alive()):
                return True
    if any(work['account_id'] == account_id and work['topic_id'] == topic_id for work in RESEARCH_WORK.values()):
        return True
    endpoint = f"/v1/research/topics/{topic_id}/runs"
    squad_state = EARNINGS_SQUAD_STATES.get(_squad_state_key(account_id, topic_id))
    for operation_id, session_id in operations.store.session_ids().items():
        if session_id != topic_id:
            continue
        record = operations.store.get_operation(operation_id)
        if not (record and record.get("endpoint") == endpoint and record.get("owner_subject") == f"account:{account_id}"
                and record.get("status") in {"pending", "running"}):
            continue
        inputs = RESEARCH_RUN_INPUTS.get(operation_id) or {}
        if (
            inputs.get("run_mode") == "earnings_squad"
            and isinstance(squad_state, Mapping)
            and squad_state.get("run_id") == inputs.get("squad_run_id")
            and squad_state.get("status") in {"completed", "failed", "cancelled"}
        ):
            continue
        return True
    return False


@app.patch("/v2/research/topics/{topic_id}", response_model=ResearchTopic, include_in_schema=False)
def update_research_topic(topic_id: str, request: TopicUpdate, authorization: str | None = Header(default=None)) -> ResearchTopic:
    """Rename or pin. The title is separate from the research question, which stays as asked."""
    account = _authenticated_account(authorization)
    try:
        return _visible_topic(research_topics.update(account.account_id, topic_id, request))
    except TopicNotFound as error:
        raise ApiProblem(404, "not_found", "Research topic not found.") from error


@app.delete("/v2/research/topics/{topic_id}", response_model=TopicDeletion, include_in_schema=False)
def delete_research_topic(topic_id: str, authorization: str | None = Header(default=None)) -> TopicDeletion:
    """Soft delete: hidden at once, restorable until purge_after, purged afterwards."""
    account = _authenticated_account(authorization)
    try:
        research_topics.get(account.account_id, topic_id)
    except TopicNotFound as error:
        raise ApiProblem(404, "not_found", "Research topic not found.") from error
    if _topic_has_active_run(account.account_id, topic_id):
        raise ApiProblem(409, "lifecycle_conflict", "Stop the running research before deleting it.")
    return research_topics.soft_delete(account.account_id, topic_id)


@app.post("/v2/research/topics/{topic_id}/fork", response_model=ResearchTopic, status_code=201, include_in_schema=False)
def fork_research_topic(topic_id: str, request: TopicForkInput, authorization: str | None = Header(default=None)) -> ResearchTopic:
    """A new research from one version up to a turn; it records where it came from."""
    account = _authenticated_account(authorization)
    try:
        return _visible_topic(research_topics.fork(account.account_id, topic_id, request))
    except TopicNotFound as error:
        raise ApiProblem(404, "not_found", "Research topic or version not found.") from error
    except ValueError as error:
        raise ApiProblem(422, "invalid_request", "The selected turn is not in this version.") from error


@app.post("/v2/research/topics/{topic_id}/restore", response_model=ResearchTopic, include_in_schema=False)
def restore_research_topic(topic_id: str, authorization: str | None = Header(default=None)) -> ResearchTopic:
    account = _authenticated_account(authorization)
    try:
        return _visible_topic(research_topics.restore(account.account_id, topic_id))
    except TopicNotFound as error:
        raise ApiProblem(404, "not_found", "Research topic not found.") from error


@app.get("/v2/research/topics/{topic_id}/runs", response_model=list[ResearchRunListEntry], response_model_exclude_none=True, include_in_schema=False)
def list_research_runs(topic_id: str, http_request: Request) -> list[OperationResponse]:
    account = _authenticated_account(http_request.headers.get("Authorization"))
    try:
        topic = research_topics.get(account.account_id, topic_id)
    except TopicNotFound as error:
        raise ApiProblem(404, "not_found", "Research topic not found.") from error
    endpoint = f"/v1/research/topics/{topic_id}/runs"
    squad_state = EARNINGS_SQUAD_STATES.get(_squad_state_key(account.account_id, topic_id))
    result: list[OperationResponse] = []
    for operation_id, session_id in operations.store.session_ids().items():
        if session_id != topic_id:
            continue
        record = operations.store.get_operation(operation_id)
        if not record or record.get("endpoint") != endpoint or record.get("owner_subject") != f"account:{account.account_id}":
            continue
        op = operations._cache_operation(operation_id)
        turn_id = (TURN_RECORDS.get(operation_id) or {}).get('turn_id')
        doc = TURN_RECORDS.get(turn_id) if turn_id else None
        inputs = RESEARCH_RUN_INPUTS.get(operation_id) or {}
        fields: dict[str, Any] = {}
        if inputs.get("run_mode") == "earnings_squad":
            squad_status_now = (
                squad_state.get("status")
                if isinstance(squad_state, Mapping) and squad_state.get("run_id") == inputs.get("squad_run_id")
                else None
            )
            if op.status == "cancelled" or squad_status_now == "cancelled":
                logical_status = "stopped"
            elif squad_status_now in {"completed", "failed"}:
                logical_status = squad_status_now
            elif op.status in {"pending", "running"} or squad_status_now == "running":
                logical_status = "running"
            elif op.status == "completed":
                logical_status = "completed"
            else:
                logical_status = "failed"
            dossier_raw = squad_state.get("dossier") if isinstance(squad_state, Mapping) and isinstance(squad_state.get("dossier"), Mapping) else {}
            fields = {
                "turn_id": turn_id or (inputs.get("turn") or {}).get("turn_id"),
                "current_operation_id": operation_id,
                "logical_status": logical_status,
                "run_mode": "earnings_squad",
                "squad_run_id": inputs.get("squad_run_id"),
                "ticker": inputs.get("ticker") or dossier_raw.get("symbol"),
                "cik": inputs.get("cik") or dossier_raw.get("cik"),
                "entity_id": inputs.get("entity_id") or dossier_raw.get("entity_id"),
                "company_name": inputs.get("company_name") or dossier_raw.get("company_name"),
            }
        elif doc and doc['account_id'] == account.account_id:
            version = next((v for v in reversed(topic.versions) if _agent_turn_for(v, doc['operation_id'])), None)
            fields = {'turn_id': turn_id, 'current_operation_id': doc['operation_id'],
                      'logical_status': _logical_run_status(doc, op.status, version)}
        result.append(ResearchRunListEntry(operation=op, **fields))
    return sorted(result, key=lambda item: item.operation.created_at, reverse=True)


@app.get("/v2/research/topics/{topic_id}/runs/{operation_id}", response_model=OperationResponse, response_model_exclude_none=True, include_in_schema=False)
def get_research_run(topic_id: str, operation_id: str, http_request: Request) -> OperationResponse:
    account = _authenticated_account(http_request.headers.get("Authorization"))
    try:
        research_topics.get(account.account_id, topic_id)
    except TopicNotFound as error:
        raise ApiProblem(404, "not_found", "Research topic not found.") from error
    operations.require_owner(operation_id, f"account:{account.account_id}")
    operation = operations._cache_operation(operation_id)
    if operation.endpoint != f"/v1/research/topics/{topic_id}/runs":
        raise ApiProblem(404, "not_found", "Research run not found.")
    return OperationResponse(operation=operation)


@app.get("/v2/research/topics/{topic_id}/runs/{operation_id}/inputs", include_in_schema=False)
def get_research_run_inputs(topic_id: str, operation_id: str, http_request: Request) -> dict:
    account = _authenticated_account(http_request.headers.get("Authorization"))
    try:
        research_topics.get(account.account_id, topic_id)
    except TopicNotFound as error:
        raise ApiProblem(404, "not_found", "Research run not found.") from error
    operations.require_owner(operation_id, f"account:{account.account_id}")
    record = RESEARCH_RUN_INPUTS.get(operation_id)
    if not record or record.get("owner_id") != account.account_id or record.get("topic_id") != topic_id:
        raise ApiProblem(404, "not_found", "Research run inputs not found.")
    return {key: value for key, value in record.items() if key not in {"owner_id", "recovery_snapshot", "recovery_pending", "recovery_continuation_operation_id", "recovery_terminal_checkpoint_version_id", "recovery_terminal_stage_receipts", "private_validation_diagnostics", "private_acquisition_decisions", "runtime_checkpoint", "runtime_request", "runtime_binding", "runtime_continuation_operation_id", "failed_checkpoint_schema_version", "checkpoint_migrated", "checkpoint_repaired"}}


def _authorize_research_run_progress(
    account_id: str, topic_id: str, operation_id: str
) -> tuple[ResearchTopic, Operation, dict[str, Any]]:
    try:
        topic = research_topics.get(account_id, topic_id)
    except TopicNotFound as error:
        raise ApiProblem(404, "not_found", "Research topic not found.") from error
    operations.require_owner(operation_id, f"account:{account_id}")
    operation = operations._cache_operation(operation_id)
    if operation.endpoint != f"/v1/research/topics/{topic_id}/runs":
        raise ApiProblem(404, "not_found", "Research run not found.")
    inputs = RESEARCH_RUN_INPUTS.get(operation_id)
    if not inputs or inputs.get("owner_id") != account_id or inputs.get("topic_id") != topic_id:
        raise ApiProblem(404, "not_found", "Research run not found.")
    return topic, operation, inputs


def _build_research_run_progress_view(
    topic: ResearchTopic, operation: Operation, inputs: Mapping[str, Any], *, after: int
) -> dict[str, Any]:
    if inputs.get("run_mode") == "earnings_squad":
        progress = build_progress(
            operation_id=operation.operation_id,
            operation_status=str(operation.status),
            inputs=inputs,
            checkpoint=None,
            saved_turn=None,
            version_id=None,
            after=after,
        )
        squad_state = EARNINGS_SQUAD_STATES.get(_squad_state_key(topic.owner_id, topic.topic_id)) or {}
        squad_status = squad_state.get("status") if isinstance(squad_state, Mapping) else None
        dossier_raw = squad_state.get("dossier") if isinstance(squad_state, Mapping) and isinstance(squad_state.get("dossier"), Mapping) else {}
        if operation.status == "cancelled" or squad_status == "cancelled":
            logical = "stopped"
        elif operation.status in {"pending", "running"} or squad_status == "running":
            logical = "running"
        elif operation.status == "completed" or squad_status == "completed":
            logical = "completed"
        else:
            logical = "failed"
        progress.update({
            "logical_status": logical,
            "current_operation_id": operation.operation_id,
            "run_mode": "earnings_squad",
            "squad_run_id": inputs.get("squad_run_id"),
            "ticker": inputs.get("ticker") or dossier_raw.get("symbol"),
            "cik": inputs.get("cik") or dossier_raw.get("cik"),
            "version_id": dossier_raw.get("dossier_id"),
            "topic_title": topic.title,
        })
        return progress
    version = next(
        (
            v
            for v in reversed(topic.versions)
            if v.created_by == "agent" and v.content.turns and operation.operation_id in v.content.turns[-1].operation_ids
        ),
        None,
    )
    progress = build_progress(
        operation_id=operation.operation_id,
        operation_status=str(operation.status),
        inputs=inputs,
        checkpoint=inputs.get("runtime_checkpoint") or None,
        saved_turn=version.content.turns[-1] if version else None,
        version_id=version.version_id if version else None,
        after=after,
    )

    turn_id = (inputs.get('turn') or {}).get('turn_id')
    doc = TURN_RECORDS.get(turn_id) if turn_id else None
    if doc and doc['account_id'] == topic.owner_id and doc['topic_id'] == topic.topic_id:
        progress.update(_turn_progress_fields(doc, operation.status, version))
    # Lets an open page pick up a title summarised while the first turn runs.
    progress['topic_title'] = topic.title
    return progress


def _logical_run_status(doc: dict, operation_status: str, version: ResearchVersion | None) -> str:
    operation_id = doc['operation_id']
    if doc['status'] == 'stopped' or operation_status == 'cancelled':
        status = 'stopped'
    elif doc['status'] == 'awaiting_user':
        status = 'awaiting_user'
    elif version and _agent_turn_for(version, doc['operation_id']):
        status = 'completed'
    elif RESEARCH_WORK.get(operation_id) is not None:
        status = 'running'
    else:
        status = 'failed'
    return status


def _turn_progress_fields(doc: dict, operation_status: str, version: ResearchVersion | None) -> dict:
    return {'instructions': _instruction_view(doc), 'logical_status': _logical_run_status(doc, operation_status, version),
            'current_operation_id': doc['operation_id'], 'instruction_sequence': doc['sequence'],
            'clarification': doc.get('clarification') if doc['status'] == 'awaiting_user' else None}



@app.get("/v2/research/favicons/{host}", include_in_schema=False)
def get_research_favicon(host: str, authorization: str | None = Header(default=None)) -> Response:
    """A website's own icon, fetched by the server; the page cannot load images from other origins."""
    _authenticated_account(authorization)
    from .research_favicons import favicon, normalize_host
    normalized = normalize_host(host)
    icon = favicon(normalized) if normalized else None
    if icon is None:
        raise ApiProblem(404, "not_found", "No icon for this site.")
    return Response(content=icon[0], media_type=icon[1],
                    headers={"Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"})


@app.get("/v2/research/topics/{topic_id}/runs/{operation_id}/progress", include_in_schema=False)
def get_research_run_progress(topic_id: str, operation_id: str, http_request: Request,
                              after: Annotated[int, Query(ge=0)] = 0) -> dict:
    """Return a sanitized view of the latest persisted checkpoint (whitelisted fields only)."""
    account = _authenticated_account(http_request.headers.get("Authorization"))
    topic, operation, inputs = _authorize_research_run_progress(account.account_id, topic_id, operation_id)
    return _build_research_run_progress_view(topic, operation, inputs, after=after)


def _sse_terminal_frame(operation_id: str, status: str, version_id: str | None) -> str:
    return format_sse_frame(
        "run.terminal",
        {"operation_id": operation_id, "operation_status": status, "version_id": version_id},
        event_id=f"done:{status}",
    )


@app.get(
    "/v2/research/topics/{topic_id}/runs/{operation_id}/events",
    response_class=StreamingResponse,
    include_in_schema=False,
)
async def stream_research_run_events(
    topic_id: str,
    operation_id: str,
    http_request: Request,
    after: Annotated[int, Query(ge=0)] = 0,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
) -> StreamingResponse:
    """Stream sanitized live research progress over Server-Sent Events."""
    account = _authenticated_account(http_request.headers.get("Authorization"))
    topic, operation, inputs = _authorize_research_run_progress(account.account_id, topic_id, operation_id)
    cursor_after, _ = parse_last_event_id(last_event_id)
    effective_after = max(after, cursor_after)

    def load_progress(progress_after: int) -> dict[str, Any]:
        topic_now = research_topics.get(account.account_id, topic_id)
        op_now = operations._cache_operation(operation_id)
        inputs_now = RESEARCH_RUN_INPUTS.get(operation_id) or inputs
        return _build_research_run_progress_view(topic_now, op_now, inputs_now, after=progress_after)

    sse_headers = {
        "Cache-Control": "no-cache, no-transform",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }
    loop = asyncio.get_running_loop()
    subscriber = research_live_broker.subscribe(operation_id, account_id=account.account_id, loop=loop)
    try:
        try:
            snapshot = load_progress(effective_after)
        except TopicNotFound as error:
            raise ApiProblem(404, "not_found", "Research topic not found.") from error
    except BaseException:
        research_live_broker.unsubscribe(subscriber)
        raise
    if snapshot["operation_status"] in {"completed", "failed", "cancelled"}:
        research_live_broker.unsubscribe(subscriber)

        async def terminal_only_stream():
            yield format_sse_frame("progress.snapshot", snapshot, event_id=f"cp:{snapshot['event_count']}")
            yield _sse_terminal_frame(operation_id, snapshot["operation_status"], snapshot["version_id"])

        return StreamingResponse(terminal_only_stream(), media_type="text/event-stream", headers=sse_headers)

    async def live_stream():
        next_event_index = max(effective_after, int(snapshot.get("event_count") or 0))
        try:
            yield format_sse_frame("progress.snapshot", snapshot, event_id=f"cp:{snapshot['event_count']}")
            while True:
                if subscriber.needs_resync:
                    subscriber.needs_resync = False
                    resync = load_progress(next_event_index)
                    next_event_index = max(next_event_index, int(resync.get("event_count") or 0))
                    yield format_sse_frame("progress.snapshot", resync, event_id=f"cp:{resync['event_count']}")
                    if resync["operation_status"] in {"completed", "failed", "cancelled"}:
                        yield _sse_terminal_frame(operation_id, resync["operation_status"], resync["version_id"])
                        return
                try:
                    frame = await asyncio.wait_for(
                        subscriber.queue.get(),
                        timeout=research_live_broker.heartbeat_seconds,
                    )
                except asyncio.TimeoutError:
                    if await http_request.is_disconnected():
                        return
                    current_progress = load_progress(next_event_index)
                    for ev in current_progress["events"]:
                        ev_idx = ev.get("index")
                        if type(ev_idx) is int and ev_idx >= next_event_index:
                            next_event_index = ev_idx + 1
                            yield format_sse_frame(
                                "step.event",
                                {
                                    "operation_id": operation_id,
                                    "event": ev,
                                    "event_count": current_progress["event_count"],
                                    "usage": current_progress["usage"],
                                    "interim": current_progress["interim"],
                                    "updated_at": current_progress["updated_at"],
                                },
                                event_id=f"ev:{ev_idx}",
                            )
                    if current_progress["operation_status"] in {"completed", "failed", "cancelled"}:
                        yield _sse_terminal_frame(
                            operation_id, current_progress["operation_status"], current_progress["version_id"]
                        )
                        return
                    yield ": heartbeat\n\n"
                    continue
                event_name = frame.get("event")
                data = frame.get("data") or {}
                if event_name == "step.event":
                    ev_obj = data.get("event") if isinstance(data, dict) else None
                    ev_idx = ev_obj.get("index") if isinstance(ev_obj, dict) else None
                    if type(ev_idx) is int:
                        if ev_idx < next_event_index:
                            continue
                        next_event_index = ev_idx + 1
                    yield format_sse_frame("step.event", data, event_id=frame.get("id"))
                elif event_name == "run.terminal":
                    if subscriber.needs_resync:
                        subscriber.needs_resync = False
                        resync = load_progress(next_event_index)
                        next_event_index = max(next_event_index, int(resync.get("event_count") or 0))
                        yield format_sse_frame("progress.snapshot", resync, event_id=f"cp:{resync['event_count']}")
                    yield format_sse_frame("run.terminal", data, event_id=frame.get("id"))
                    return
                else:
                    yield format_sse_frame(str(event_name), data, event_id=frame.get("id"))
        finally:
            research_live_broker.unsubscribe(subscriber)

    return StreamingResponse(live_stream(), media_type="text/event-stream", headers=sse_headers)


@app.get('/v2/research/topics/{topic_id}/runs/{operation_id}/settlement', include_in_schema=False)
def get_research_run_settlement(topic_id: str, operation_id: str, http_request: Request) -> dict:
    """Account-scoped, read-only reconciliation without inferring provider usage."""
    account = _authenticated_account(http_request.headers.get('Authorization'))
    try:
        topic = research_topics.get(account.account_id, topic_id)
    except TopicNotFound as error:
        raise ApiProblem(404, 'not_found', 'Research run not found.') from error
    operations.require_owner(operation_id, f'account:{account.account_id}')
    operation = operations.store.get_operation(operation_id)
    if not operation or operation.get('endpoint') != f'/v1/research/topics/{topic_id}/runs':
        raise ApiProblem(404, 'not_found', 'Research run not found.')
    record = RESEARCH_RUN_INPUTS.get(operation_id)
    if not record or record.get('owner_id') != account.account_id or record.get('topic_id') != topic_id:
        raise ApiProblem(404, 'not_found', 'Research run inputs not found.')
    call_ids = set((record.get('runtime_checkpoint') or {}).get('_accounting', {}).get('model_call_receipts', {}))
    prefix = f'model:{operation_id}'
    entries = [entry for key, entry in billing_ledger.usage.items()
               if (key == prefix or key.startswith(prefix + ':') or key in {f'model:{item}' for item in call_ids})
               and entry.account_id == account.account_id]
    ledger = {f'{state}_calls': sum(entry.status == state for entry in entries)
              for state in ('reserved', 'settled', 'released')}
    ledger['accounted_tokens'] = sum(entry.actual_tokens or 0 for entry in entries if entry.status == 'settled')
    latest = next((v for v in reversed(topic.versions) if v.created_by == 'agent' and v.content.turns
                   and operation_id in v.content.turns[-1].operation_ids), None)
    reported = latest.content.turns[-1].usage.total_tokens if latest else None
    pending = record.get('recovery_pending')
    return {'operation_status': operation.get('status'),
            'checkpoint_version_id': latest.version_id if latest else None,
            'model_ledger': ledger, 'unresolved_stage_count': len(pending) if isinstance(pending, list) else None,
            'reported_tokens': reported if type(reported) is int and reported >= 0 else None,
            'reported_tokens_scope': 'run_chain_including_prior_continuations',
            'cost_status': 'unknown',
            'interpretation': 'Ledger tokens are conservative accounted amounts, not proof of provider usage or cost.'}


# --------------------------------------------------------------------------- US Earnings Buy-Side Squad API (Phase A2)
class EarningsSquadApiRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str | None = Field(default=None, max_length=2000)
    entity_id: str | None = Field(default=None, max_length=120)
    cik: str | None = Field(default=None, max_length=16)
    symbol: str | None = Field(default=None, max_length=32)
    company_name: str | None = Field(default=None, max_length=300)
    sic_code: str | None = Field(default=None, max_length=8)
    sic_description: str | None = Field(default=None, max_length=200)
    period_label: str | None = Field(default=None, max_length=100)
    as_of: date | datetime | None = None
    close_price: Decimal | float | int | str | None = None
    filing_form: str | None = Field(default="10-Q", max_length=16)
    filing_accession: str | None = Field(default=None, max_length=40)
    prior_filing_accession: str | None = Field(default=None, max_length=40)
    fiscal_year: int | None = Field(default=None, ge=1900, le=2200)
    fiscal_quarter: int | None = Field(default=None, ge=1, le=4)
    period_financials: list[dict[str, Any]] = Field(default_factory=list)
    guidance_inputs: list[dict[str, Any]] = Field(default_factory=list)
    nongaap_bridges: list[dict[str, Any]] = Field(default_factory=list)
    execution_mode: Literal["sync", "async"] = "sync"
    background: bool = False
    run_id: str | None = Field(default=None, max_length=120)
    resume_from_checkpoint: bool = False
    resume_run_id: str | None = Field(default=None, max_length=120)
    user_instructions: list[str] = Field(default_factory=list)
    max_model_calls: int | None = Field(default=None, ge=1)
    max_search_calls: int | None = Field(default=None, ge=0)
    max_total_tokens: int | None = Field(default=None, ge=1)
    max_elapsed_seconds: float | None = Field(default=None, gt=0)
    slot_overrides: ModelSlotConfig | None = None


class EarningsSquadRunResponse(BaseModel):
    topic_id: str
    run_id: str
    operation_id: str
    status: Literal["running", "completed", "failed", "cancelled"]
    run_mode: Literal["earnings_squad"] = "earnings_squad"
    ticker: str | None = None
    cik: str | None = None
    dossier: EarningsDossier | None = None
    org_events: list[OrgGraphEvent] = Field(default_factory=list)
    slot_routing_summary: dict[str, Any] = Field(default_factory=dict)
    checkpoint_completed_stages: list[str] = Field(default_factory=list)
    error: str | None = None
    rejection_details: dict[str, Any] | None = None


class EarningsSquadDossierResponse(BaseModel):
    topic_id: str
    run_id: str
    operation_id: str
    status: Literal["running", "completed", "failed", "cancelled"]
    run_mode: Literal["earnings_squad"] = "earnings_squad"
    ticker: str | None = None
    cik: str | None = None
    dossier: EarningsDossier | None = None
    org_events: list[OrgGraphEvent] = Field(default_factory=list)
    slot_routing_summary: dict[str, Any] = Field(default_factory=dict)
    steering_instructions: list[UserSteeringInstruction] = Field(default_factory=list)
    checkpoint_completed_stages: list[str] = Field(default_factory=list)
    error: str | None = None
    rejection_details: dict[str, Any] | None = None


class EarningsSquadDeepReportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    force: bool = False


class EarningsSquadDeepReportResponse(BaseModel):
    topic_id: str
    run_id: str
    dossier_id: str
    dossier_sha256: str
    cached: bool
    deep_report_tool_calls: int = 0
    deep_report_markdown: str
    dossier: EarningsDossier


class EarningsSquadSteerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=4000)


class EarningsSquadSteerResponse(BaseModel):
    topic_id: str
    run_id: str
    operation_id: str
    instruction: UserSteeringInstruction
    status: Literal["queued", "persisted_for_resume"]


def set_earnings_squad_runner_hook(hook: Any) -> None:
    """Install or clear an optional prebuilt/live squad runner hook on ``app.state``."""
    app.state.earnings_squad_hook = hook


def _squad_state_key(account_id: str, topic_id: str) -> str:
    return f"{account_id}:{topic_id}"


def _squad_checkpoint_key(account_id: str, topic_id: str, run_id: str) -> str:
    return f"{account_id}:{topic_id}:{run_id}"


class _RepoSquadCheckpointStore:
    """Repository-backed ``SquadCheckpointStore`` preserving subtask checkpoints safely."""

    def __init__(self, *, account_id: str, topic_id: str, state_lock_key: str) -> None:
        self._account_id = account_id
        self._topic_id = topic_id
        self._state_key = state_lock_key

    def save(self, checkpoint: SquadCheckpoint) -> None:
        dumped = checkpoint.model_dump(mode="json")
        cp_key = _squad_checkpoint_key(self._account_id, self._topic_id, checkpoint.run_id)
        EARNINGS_SQUAD_CHECKPOINTS.put(cp_key, {
            "account_id": self._account_id,
            "topic_id": self._topic_id,
            "run_id": checkpoint.run_id,
            "checkpoint": dumped,
            "updated_at": lifecycle_clock.now().isoformat(),
        })

        def update_state() -> None:
            current = EARNINGS_SQUAD_STATES.get(self._state_key)
            if not isinstance(current, Mapping) or current.get("run_id") != checkpoint.run_id:
                return
            updated = dict(current)
            updated["checkpoint"] = dumped
            updated["checkpoint_completed_stages"] = list(checkpoint.completed_stages)
            updated["org_events"] = dumped["org_events"]
            if checkpoint.dossier is not None:
                updated["dossier"] = dumped["dossier"]
            updated["updated_at"] = lifecycle_clock.now().isoformat()
            EARNINGS_SQUAD_STATES.put(self._state_key, updated)

        EARNINGS_SQUAD_STATES.with_advisory_lock(f"squad-state:{self._state_key}", update_state)

    def load(self, run_id: str) -> SquadCheckpoint | None:
        cp_key = _squad_checkpoint_key(self._account_id, self._topic_id, run_id)
        row = EARNINGS_SQUAD_CHECKPOINTS.get(cp_key)
        if isinstance(row, Mapping) and isinstance(row.get("checkpoint"), Mapping):
            return SquadCheckpoint.model_validate(row["checkpoint"])
        return None


_SQUAD_DEFAULT_TIMEOUT_SECONDS = 90.0
_SQUAD_STAGE_TIMEOUT_FLOORS: dict[str, float] = {
    "stage_0_prefetch": 60.0,
    "stage_1_plan": 240.0,
    "stage_2_workers": 240.0,
    "stage_2_5_review": 240.0,
    "stage_3a_bear": 240.0,
    "stage_3b_gate_memo": 240.0,
    "deep_report": 240.0,
    "steering": 90.0,
    "sec_event_analysis": 240.0,
    "sec_event_analysis_mode_b_round1": 240.0,
    "sec_event_analysis_mode_b_round2": 240.0,
    "sec_event_omission_repair": 240.0,
    "sec_event_skeptic": 240.0,
    "peer_attribution_brief": 240.0,
    "v25_governance_cda_audit": 240.0,
    "v25_guidance_backfill": 240.0,
    "v3a_call_extract": 240.0,
    "v3a_call_extract_remarks": 240.0,
    "v3a_call_extract_qa": 240.0,
    "v3a_call_map_doc": 180.0,
    "v3a_sellside_extract": 180.0,
    "v3a_omission_verify": 180.0,
    "v3a_footnote_verify": 240.0,
}
_SQUAD_SLOT_MAX_OUTPUT_TOKENS: dict[str, int] = {
    "fast_extractor": 16384,
    "deep_reasoner": 16384,
    "bear_reviewer": 16384,
    "writer": 16384,
}
_SQUAD_STAGE_MAX_OUTPUT_TOKENS: dict[str, int] = {
    "stage_1_plan": 16384,
    "stage_2_workers": 16384,
    "stage_2_5_review": 16384,
    "stage_3a_bear": 16384,
    "stage_3b_gate_memo": 16384,
    "deep_report": 16384,
    "steering": 8192,
    "sec_event_analysis": 16384,
    "sec_event_analysis_mode_b_round1": 16384,
    "sec_event_analysis_mode_b_round2": 16384,
    "sec_event_omission_repair": 16384,
    "sec_event_skeptic": 16384,
    "peer_attribution_brief": 16384,
    "v25_governance_cda_audit": 16384,
    "v25_guidance_backfill": 16384,
    "v3a_call_extract": 16384,
    "v3a_call_extract_remarks": 16384,
    "v3a_call_extract_qa": 16384,
    "v3a_call_map_doc": 8192,
    "v3a_sellside_extract": 8192,
    "v3a_omission_verify": 8192,
    "v3a_footnote_verify": 8192,
}


class _CompositeCancelSignal:
    """Thread-safe cancel signal combining a local Event with an optional lazy poller."""

    def __init__(self, base_event: Any = None, checker: Callable[[], bool] | None = None) -> None:
        self._base_event = base_event
        self._checker = checker

    def is_set(self) -> bool:
        if self._base_event is not None and self._base_event.is_set():
            return True
        if self._checker is not None:
            try:
                if self._checker():
                    if self._base_event is not None and hasattr(self._base_event, "set"):
                        self._base_event.set()
                    return True
            except Exception:
                return False
        return False

    def set(self) -> None:
        if self._base_event is not None and hasattr(self._base_event, "set"):
            self._base_event.set()

    def wait(self, timeout: float | None = None) -> bool:
        if self.is_set():
            return True
        if timeout is None or timeout <= 0:
            return self.is_set()
        if self._checker is None and self._base_event is not None and hasattr(self._base_event, "wait"):
            return bool(self._base_event.wait(timeout))
        deadline = monotonic() + timeout
        while True:
            if self.is_set():
                return True
            remaining = deadline - monotonic()
            if remaining <= 0:
                return False
            slice_sec = min(remaining, 0.1)
            if self._base_event is not None and hasattr(self._base_event, "wait"):
                self._base_event.wait(slice_sec)
            else:
                sleep(slice_sec)


def _squad_provider_timeout_floor() -> float:
    raw_squad = os.environ.get("FORESIGHTNINE_SQUAD_LLM_TIMEOUT_SECONDS", "").strip()
    if raw_squad:
        try:
            val = float(raw_squad)
            if math.isfinite(val) and 0 < val <= 600:
                return val
        except ValueError:
            pass
    raw_env = os.environ.get("FORESIGHTNINE_LLM_TIMEOUT_SECONDS", "").strip()
    if raw_env:
        from .openai_compatible import _llm_timeout_from_environment
        return _llm_timeout_from_environment()
    return 180.0


def _with_squad_provider_timeout_floor(provider: Any) -> Any:
    """Return a shallow copy of provider with squad timeout floor applied when env timeout is unset."""
    if provider is None:
        return None
    if os.environ.get("FORESIGHTNINE_LLM_TIMEOUT_SECONDS", "").strip() and not os.environ.get("FORESIGHTNINE_SQUAD_LLM_TIMEOUT_SECONDS", "").strip():
        return provider
    policy = getattr(provider, "policy", None)
    if not isinstance(policy, ProviderPolicy):
        return provider
    floor = _squad_provider_timeout_floor()
    if policy.timeout_seconds >= floor:
        return provider
    try:
        cloned = copy(provider)
        cloned.policy = dataclass_replace(policy, timeout_seconds=floor)
        return cloned
    except Exception:
        return provider


def _reconcile_orphaned_earnings_squads() -> int:
    """Reconcile orphaned 'running' squad states after an API restart into checkpoint-resumable 'failed'."""
    reconciled = 0
    rows = (
        list(EARNINGS_SQUAD_STATES.items_with_status("running"))
        if hasattr(EARNINGS_SQUAD_STATES, "items_with_status")
        else list(EARNINGS_SQUAD_STATES.items())
    )
    for state_key, row in rows:
        if not isinstance(row, Mapping) or row.get("status") != "running":
            continue
        account_id = str(row.get("account_id") or "")
        topic_id = str(row.get("topic_id") or "")
        op_id = str(row.get("operation_id") or "")
        if not account_id or not topic_id:
            continue
        with _ACTIVE_SQUAD_LOCK:
            active = _ACTIVE_SQUAD_RUNS.get((account_id, topic_id))
            thread_obj = active.get("thread") if isinstance(active, Mapping) else None
            is_live = (
                active is not None
                and active.get("operation_id") == op_id
                and (thread_obj is None or (callable(getattr(thread_obj, "is_alive", None)) and thread_obj.is_alive()))
            )
        if is_live:
            continue

        did_reconcile = False
        events_snapshot: list[Any] = []

        def _mark_orphaned() -> None:
            nonlocal did_reconcile, events_snapshot
            cur = EARNINGS_SQUAD_STATES.get(state_key)
            if not isinstance(cur, Mapping) or cur.get("status") != "running":
                return
            if op_id and str(cur.get("operation_id") or "") != op_id:
                return
            with _ACTIVE_SQUAD_LOCK:
                cur_active = _ACTIVE_SQUAD_RUNS.get((account_id, topic_id))
                cur_thread = cur_active.get("thread") if isinstance(cur_active, Mapping) else None
                still_live = (
                    cur_active is not None
                    and cur_active.get("operation_id") == op_id
                    and (cur_thread is None or (callable(getattr(cur_thread, "is_alive", None)) and cur_thread.is_alive()))
                )
                if still_live:
                    return
                if cur_active is not None and cur_active.get("operation_id") == op_id:
                    _ACTIVE_SQUAD_RUNS.pop((account_id, topic_id), None)
            completed_stages = list(cur.get("checkpoint_completed_stages") or [])
            cp_raw = cur.get("checkpoint")
            if not completed_stages and isinstance(cp_raw, Mapping):
                completed_stages = list(cp_raw.get("completed_stages") or [])
            err_msg = (
                f"Earnings squad run interrupted by API restart (saved checkpoints: {', '.join(completed_stages)}). Resume from checkpoint to continue."
                if completed_stages
                else "Earnings squad run interrupted by API restart before completing a checkpoint. Retry or resume from checkpoint."
            )
            updated = dict(cur)
            updated["status"] = "failed"
            updated["error"] = err_msg
            updated["error_code"] = "worker_interrupted_by_restart"
            updated["can_resume_checkpoint"] = True
            updated["updated_at"] = lifecycle_clock.now().isoformat()
            EARNINGS_SQUAD_STATES.put(state_key, updated)
            events_snapshot = list(updated.get("org_events") or [])
            did_reconcile = True

        EARNINGS_SQUAD_STATES.with_advisory_lock(f"squad-state:{state_key}", _mark_orphaned)
        if did_reconcile:
            reconciled += 1
            if op_id:
                _update_turn_status(topic_id, op_id, "failed")
                try:
                    research_live_broker.publish_terminal(
                        op_id,
                        operation_status="failed",
                        progress={
                            "org_events": events_snapshot,
                            "logical_status": "failed",
                            "current_operation_id": op_id,
                        },
                    )
                except Exception:
                    logging.getLogger(__name__).exception("Unable to publish terminal event for orphaned squad %s", op_id)
    return reconciled


_PLATFORM_LLM_GATE_LOCK = RLock()
_PLATFORM_LLM_GATES: dict[tuple[str, int], BoundedSemaphore] = {}


def _platform_llm_concurrency_gate(bucket: str = "default") -> BoundedSemaphore:
    """Return process-wide (per-bucket) concurrency gate for platform-managed LLM slots (BYOK exempt)."""
    raw = os.environ.get("FORESIGHTNINE_PLATFORM_LLM_MAX_CONCURRENCY", "").strip()
    limit = 6
    if raw:
        try:
            parsed = int(raw)
            if 1 <= parsed <= 16:
                limit = parsed
        except ValueError:
            pass
    b_key = (bucket or "default").strip() or "default"
    with _PLATFORM_LLM_GATE_LOCK:
        key = (b_key, limit)
        gate = _PLATFORM_LLM_GATES.get(key)
        if gate is None:
            # Prune stale limit entries for this bucket
            for old_k in [k for k in _PLATFORM_LLM_GATES if k[0] == b_key and k[1] != limit]:
                _PLATFORM_LLM_GATES.pop(old_k, None)
            gate = BoundedSemaphore(limit)
            _PLATFORM_LLM_GATES[key] = gate
        return gate


class _AccountSlotModelRunner:
    """Adapter bridging ``SquadModelRunner`` to ForesightNine wire ``LlmProvider`` instances."""

    def __init__(
        self,
        *,
        providers_by_slot: Mapping[str, Any],
        default_provider: Any,
        cancel_event: Any = None,
        cancel_checker: Callable[[], bool] | None = None,
        budget: ResearchExecutionBudget | None = None,
        slot_max_output_tokens: Mapping[str, int] | None = None,
        slot_timeouts: Mapping[str, float] | None = None,
        default_timeout_seconds: float | None = None,
        max_transient_retries: int = 2,
        max_rate_limit_retries: int = 3,
        retry_base_seconds: float = 0.5,
        rate_limit_backoff_schedule: tuple[float, ...] = (5.0, 15.0, 35.0),
        concurrency_gate: Any = None,
        sleeper: Callable[[float], None] | None = None,
    ) -> None:
        self._providers = dict(providers_by_slot)
        self._default_provider = default_provider
        self._cancel_event = cancel_event
        self._cancel_checker = cancel_checker
        self._budget = budget
        self._slot_max_output_tokens = dict(slot_max_output_tokens or {})
        self._slot_timeouts = dict(slot_timeouts or {})
        self._default_timeout_seconds = default_timeout_seconds
        self._max_transient_retries = max(0, int(max_transient_retries))
        self._max_rate_limit_retries = max(0, int(max_rate_limit_retries))
        self._retry_base_seconds = max(0.0, float(retry_base_seconds))
        self._rate_limit_backoff_schedule = rate_limit_backoff_schedule or (5.0, 15.0, 35.0)
        self._concurrency_gate = concurrency_gate
        self._sleeper = sleeper
        self._lock = RLock()
        self._next_gen = 0
        self._turns: dict[tuple[str, str, str], tuple[int, str, list[Any], Any]] = {}

    def bind_runtime(
        self,
        *,
        cancel_event: Any = None,
        cancel_checker: Callable[[], bool] | None = None,
        budget: ResearchExecutionBudget | None = None,
    ) -> None:
        with self._lock:
            if cancel_event is not None:
                self._cancel_event = cancel_event
            if cancel_checker is not None:
                self._cancel_checker = cancel_checker
            if budget is not None:
                self._budget = budget

    def _effective_cancel_signal(self) -> Any:
        if self._cancel_checker is not None:
            return _CompositeCancelSignal(self._cancel_event, self._cancel_checker)
        return self._cancel_event

    def _resolve_timeout_seconds(self, mreq: SlotModelRequest) -> float:
        if mreq.slot in self._slot_timeouts:
            base = float(self._slot_timeouts[mreq.slot])
        elif self._default_timeout_seconds is not None:
            base = float(self._default_timeout_seconds)
        else:
            raw_squad = os.environ.get("FORESIGHTNINE_SQUAD_LLM_TIMEOUT_SECONDS", "").strip()
            if raw_squad:
                try:
                    val = float(raw_squad)
                    if math.isfinite(val) and 0 < val <= 600:
                        base = val
                    else:
                        base = _SQUAD_STAGE_TIMEOUT_FLOORS.get(mreq.stage, _SQUAD_DEFAULT_TIMEOUT_SECONDS)
                except ValueError:
                    base = _SQUAD_STAGE_TIMEOUT_FLOORS.get(mreq.stage, _SQUAD_DEFAULT_TIMEOUT_SECONDS)
            else:
                base = _SQUAD_STAGE_TIMEOUT_FLOORS.get(mreq.stage, _SQUAD_DEFAULT_TIMEOUT_SECONDS)
        if self._budget is not None and math.isfinite(self._budget.deadline):
            remaining = self._budget.deadline - monotonic()
            if remaining <= 0:
                raise ProviderFailure("provider_budget_exhausted", "Research time budget is exhausted.", retryable=False)
            return min(base, remaining)
        return base

    def _resolve_max_output_tokens(self, mreq: SlotModelRequest) -> int:
        req_cap = getattr(mreq, "max_output_tokens", None)
        if type(req_cap) is int and req_cap > 0:
            return req_cap
        slot_cap = self._slot_max_output_tokens.get(mreq.slot)
        if type(slot_cap) is int and slot_cap > 0:
            return slot_cap
        return _SQUAD_STAGE_MAX_OUTPUT_TOKENS.get(mreq.stage) or _SQUAD_SLOT_MAX_OUTPUT_TOKENS.get(mreq.slot, 8192)

    def invoke(self, mreq: SlotModelRequest) -> SlotModelResponse:
        from .chat_research_adapter import ChatResearchAdapter
        from .model_protocol import (
            ModelAssistantContinuation,
            ModelToolDefinition,
            ModelToolResult,
            ModelTurnExchange,
            ModelTurnInput,
            extract_assistant_text,
        )

        provider = self._providers.get(mreq.slot) or self._default_provider
        if provider is None or not (hasattr(provider, "complete_turn") or hasattr(provider, "complete")):
            raise SquadConfigurationError(
                f"Configured provider for slot {mreq.slot!r} does not support research turns; "
                "configure personal research-verified model settings or install a squad runner hook.",
                code="provider_not_research_capable",
                stage=mreq.stage,
            )
        adapter = provider if hasattr(provider, "complete_turn") else ChatResearchAdapter(provider)
        tool_defs = tuple(
            ModelToolDefinition(
                name=t["name"],
                description=t.get("description", ""),
                input_schema=t.get("input_schema") or {"type": "object", "properties": {}},
            )
            for t in mreq.tools
        )
        conv_id = getattr(mreq, "conversation_id", None) or "default"
        key = (mreq.stage, mreq.role, str(conv_id))
        with self._lock:
            self._next_gen += 1
            call_gen = self._next_gen
            if mreq.turn_index == 0 or key not in self._turns:
                init_user = (
                    mreq.messages[1]["content"]
                    if len(mreq.messages) > 1 and isinstance(mreq.messages[1].get("content"), str) and mreq.messages[1].get("content")
                    else mreq.user_prompt
                )
                history: list[Any] = []
                last_msg = None
            else:
                _prev_gen, init_user, prev_history, last_msg = self._turns[key]
                history = list(prev_history)
                # Keep native assistant envelopes (including provider-specific reasoning),
                # but honor the worker's compacted versions of already-sent tool results.
                # Match by position and ID so reused call IDs cannot cross exchanges.
                old_results = [r for exchange in history for r in exchange.results]
                presented = [m for m in mreq.messages if m.get("role") == "tool"]
                if old_results and len(presented) >= len(old_results) and all(
                    m.get("tool_call_id") == r.tool_call_id and isinstance(m.get("content"), str)
                    for r, m in zip(old_results, presented)
                ) and any(r.content != m["content"] for r, m in zip(old_results, presented)):
                    contents = iter(m["content"] for m in presented)
                    history = [
                        dataclass_replace(exchange, results=tuple(
                            dataclass_replace(result, content=next(contents)) for result in exchange.results
                        ))
                        for exchange in history
                    ]
                if last_msg is not None:
                    trailing_results: list[ModelToolResult] = []
                    trailing_user_parts: list[str] = []
                    for msg in reversed(mreq.messages):
                        msg_role = msg.get("role")
                        if msg_role == "assistant":
                            break
                        if msg_role == "tool":
                            trailing_results.append(
                                ModelToolResult(
                                    tool_call_id=str(msg.get("tool_call_id") or ""),
                                    content=str(msg.get("content") or ""),
                                )
                            )
                        elif msg_role == "user":
                            raw_user = msg.get("content")
                            if isinstance(raw_user, list):
                                raw_user = extract_assistant_text(msg)
                            if isinstance(raw_user, str) and raw_user.strip():
                                trailing_user_parts.append(raw_user)
                    trailing_results.reverse()
                    trailing_user_parts.reverse()
                    user_followup = "\n\n".join(trailing_user_parts) if trailing_user_parts else None
                    if not trailing_results and user_followup is None and isinstance(mreq.user_prompt, str) and mreq.user_prompt.strip():
                        user_followup = mreq.user_prompt
                    if trailing_results or user_followup is not None:
                        history.append(
                            ModelTurnExchange(
                                ModelAssistantContinuation(last_msg),
                                tuple(trailing_results),
                                user_followup=user_followup,
                            )
                        )
            # Claim this generation immediately so any concurrent or superseded turn cannot clobber state.
            self._turns[key] = (call_gen, init_user, history, last_msg)

        cancel_signal = self._effective_cancel_signal()
        max_output_tokens = self._resolve_max_output_tokens(mreq)

        def _is_cancelled() -> bool:
            return cancel_signal is not None and bool(cancel_signal.is_set())

        def _is_superseded() -> bool:
            with self._lock:
                cur = self._turns.get(key)
                return cur is None or cur[0] != call_gen

        model_resp = None
        transient_attempts = 0
        rate_limit_attempts = 0
        while True:
            if _is_cancelled():
                raise ProviderFailure("provider_cancelled", "Provider request was cancelled.", retryable=False)
            if _is_superseded():
                raise ProviderFailure("provider_cancelled", "Turn superseded by steering reset.", retryable=False)
            turn_timeout = self._resolve_timeout_seconds(mreq)
            turn = ModelTurnInput(
                system=mreq.system_prompt,
                user=init_user,
                tools=tool_defs,
                history=tuple(history),
                response_schema=mreq.response_schema,
                response_schema_name=mreq.response_schema_name,
                max_output_tokens=max_output_tokens,
                timeout_seconds=turn_timeout,
                cancel_event=cancel_signal,
                cache_user_prefix=bool(getattr(mreq, "cache_user_prefix", True)),
            )
            gate = self._concurrency_gate
            gate_acquired = False
            try:
                if gate is not None:
                    while not gate_acquired:
                        if _is_cancelled():
                            raise ProviderFailure("provider_cancelled", "Provider request was cancelled.", retryable=False)
                        if _is_superseded():
                            raise ProviderFailure("provider_cancelled", "Turn superseded by steering reset.", retryable=False)
                        if self._budget is not None and math.isfinite(self._budget.deadline):
                            if self._budget.deadline - monotonic() <= 0:
                                raise ProviderFailure("provider_budget_exhausted", "Research time budget is exhausted.", retryable=False)
                        gate_acquired = bool(gate.acquire(timeout=0.5))
                model_resp = adapter.complete_turn(turn)
                break
            except ProviderFailure as exc:
                exc.transport_retries = transient_attempts + rate_limit_attempts
                if _is_cancelled() or exc.code == "provider_cancelled":
                    raise
                if _is_superseded():
                    raise ProviderFailure("provider_cancelled", "Turn superseded by steering reset.", retryable=False) from exc
                is_rate_limit = (
                    exc.code in ("rate_limited", "provider_rate_limited")
                    or getattr(exc, "upstream_status", None) == 429
                )
                if is_rate_limit:
                    if not exc.retryable or rate_limit_attempts >= self._max_rate_limit_retries:
                        raise
                    retry_after_raw = getattr(exc, "retry_after", None)
                    if isinstance(retry_after_raw, (int, float)) and not isinstance(retry_after_raw, bool) and math.isfinite(retry_after_raw) and retry_after_raw > 0:
                        delay = min(60.0, max(1.0, float(retry_after_raw)))
                    else:
                        sched_idx = min(rate_limit_attempts, len(self._rate_limit_backoff_schedule) - 1)
                        delay = float(self._rate_limit_backoff_schedule[sched_idx]) * random.uniform(0.85, 1.15)
                    rate_limit_attempts += 1
                else:
                    if not exc.retryable or transient_attempts >= self._max_transient_retries:
                        if exc.code == "provider_request_rejected":
                            from .research_diagnostics import log_provider_rejection

                            log_provider_rejection(
                                type(adapter).__name__,
                                exc,
                                context={
                                    "model": getattr(getattr(adapter, "settings", None), "model", None),
                                    "stage": mreq.stage,
                                    "role": mreq.role,
                                    "conversation_id": str(conv_id),
                                },
                            )
                        raise
                    base_delay = self._retry_base_seconds * (2 ** transient_attempts)
                    delay = min(8.0, base_delay) * random.uniform(0.75, 1.25)
                    transient_attempts += 1
                # Release concurrency gate BEFORE sleeping on backoff so other callers are not blocked.
                if gate_acquired and gate is not None:
                    gate.release()
                    gate_acquired = False
                if self._budget is not None and math.isfinite(self._budget.deadline):
                    rem = self._budget.deadline - monotonic()
                    if rem <= 0 or delay >= rem:
                        raise
                if self._sleeper is not None:
                    self._sleeper(delay)
                elif cancel_signal is not None and hasattr(cancel_signal, "wait"):
                    cancel_signal.wait(delay)
                else:
                    sleep(delay)
            finally:
                if gate_acquired and gate is not None:
                    gate.release()

        assert model_resp is not None
        with self._lock:
            cur = self._turns.get(key)
            if cur is not None and cur[0] == call_gen:
                self._turns[key] = (call_gen, init_user, history, model_resp.message)
        text_out = extract_assistant_text(model_resp.message)
        resolved_model_name = (
            getattr(getattr(adapter, "settings", None), "model", None)
            or getattr(model_resp, "model", None)
            or getattr(getattr(mreq, "binding", None), "model", None)
        )
        return SlotModelResponse(
            content=text_out,
            transport_retries=transient_attempts + rate_limit_attempts,
            tool_calls=tuple(model_resp.tool_calls or ()),
            usage=model_resp.usage,
            finish_reason=str(model_resp.finish_reason or "stop"),
            model=str(resolved_model_name) if resolved_model_name else None,
        )


def _topic_attached_sources_for_squad(
    account_id: str,
    topic: ResearchTopic,
    *,
    as_of: datetime | None = None,
) -> tuple[dict[str, Any], dict[str, str], dict[str, dict[str, bool]]]:
    effective_as_of = as_of if as_of is not None else topic.request.as_of
    source_ids = list(dict.fromkeys([*topic.request.source_ids, *topic.versions[-1].source_ids]))
    loaded: list[ResearchSource] = []
    for sid in source_ids:
        try:
            loaded.append(research_sources.get(account_id, sid))
        except SourceNotFound:
            continue
    eligible, _ = prepare_sources(loaded, effective_as_of)
    safe_eligible = [
        src for src in eligible
        if src.permissions.model_input and src.permissions.display and not src.is_simulated
    ]
    source_by_id = {src.source_id: src for src in safe_eligible}
    texts = {src.source_id: src.text for src in safe_eligible}
    perms = {
        src.source_id: {
            "store": src.permissions.store,
            "display": src.permissions.display,
            "model_input": src.permissions.model_input,
            "export": src.permissions.export,
        }
        for src in safe_eligible
    }
    return source_by_id, texts, perms


def _invoke_squad_hook(
    hook: Any,
    *,
    account: LocalAccount,
    topic: ResearchTopic,
    request: EarningsSquadApiRunRequest | None,
    operation_id: str,
    run_id: str,
    checkpoint_store: SquadCheckpointStore,
    org_sink: Callable[[OrgGraphEvent], None],
) -> Any:
    if hook is None:
        return None
    if callable(hook):
        import inspect
        sig = inspect.signature(hook)
        candidate_kwargs: dict[str, Any] = {
            "account": account,
            "topic": topic,
            "request": request,
            "operation_id": operation_id,
            "run_id": run_id,
            "checkpoint_store": checkpoint_store,
            "org_sink": org_sink,
        }
        if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()):
            return hook(**candidate_kwargs)
        filtered = {k: v for k, v in candidate_kwargs.items() if k in sig.parameters}
        return hook(**filtered)
    return hook


def _build_squad_slot_provider(
    account_id: str,
    slot_entry: Any,
    primary_settings: OpenAICompatibleSettings | None,
    primary_config: StoredModelConfig | None,
) -> Any:
    """Resolve an isolated wire provider for an explicitly overridden slot when possible."""
    if slot_entry is None or getattr(slot_entry, "fallback_used", True):
        return None
    if not getattr(slot_entry, "differs_from_primary", False):
        return None
    if primary_settings is None or primary_config is None:
        return None
    cred_ref = getattr(slot_entry, "credential_ref", None)
    if cred_ref not in (None, "account_primary"):
        return None
    proto = getattr(slot_entry, "protocol", None) or primary_config.protocol
    base_url = getattr(slot_entry, "base_url", None) or primary_settings.base_url
    model = getattr(slot_entry, "model", None) or primary_settings.model
    # Only reuse account primary key on the exact same origin host.
    if urlsplit(base_url).hostname != urlsplit(primary_settings.base_url).hostname:
        return None
    try:
        slot_settings = OpenAICompatibleSettings.from_account_values(
            base_url=base_url,
            model=model,
            api_key=primary_settings.api_key,
        )
    except ProviderFailure:
        return None
    native_supported = getattr(slot_entry, "native_tools_supported", None)
    if native_supported is None:
        slot_caps = getattr(slot_entry, "capabilities", None)
        native_supported = getattr(slot_caps, "native_tools", None) if slot_caps is not None else None
    slot_tools_verified = (
        bool(native_supported)
        if native_supported is not None
        else bool(primary_settings.tools_verified)
    )
    slot_gen_params = getattr(slot_entry, "generation_parameters", None)
    if slot_gen_params is None and proto == primary_config.protocol:
        slot_gen_params = primary_settings.generation_parameters or primary_config.generation_parameters
    slot_settings = dataclass_replace(
        slot_settings,
        tools_verified=slot_tools_verified,
        generation_parameters=slot_gen_params,
    )
    timeout_floor = _squad_provider_timeout_floor()
    if proto == "openai_responses":
        from .openai_responses import OpenAIResponsesProvider
        return _with_squad_provider_timeout_floor(OpenAIResponsesProvider(slot_settings))
    if proto == "anthropic_messages":
        from .anthropic_messages import AnthropicMessagesProvider
        primary_msg_opts = primary_config.messages_options
        slot_name = getattr(slot_entry, "slot", None)
        default_slot_max = _SQUAD_SLOT_MAX_OUTPUT_TOKENS.get(str(slot_name), 8192)
        gen_max = (
            (
                getattr(slot_gen_params, "max_output_tokens", None)
                or getattr(slot_gen_params, "max_completion_tokens", None)
                or getattr(slot_gen_params, "max_tokens", None)
            )
            if slot_gen_params is not None
            else None
        )
        max_tokens = (
            getattr(slot_entry, "messages_max_tokens", None)
            or gen_max
            or (primary_msg_opts.max_tokens if primary_msg_opts is not None else None)
            or default_slot_max
        )
        version = (
            getattr(slot_entry, "endpoint_version", None)
            or (primary_msg_opts.version if primary_msg_opts is not None else None)
            or "2023-06-01"
        )
        auth_scheme = (
            getattr(slot_entry, "messages_auth_scheme", None)
            or (primary_msg_opts.auth_scheme if primary_msg_opts is not None else None)
            or "x-api-key"
        )
        slot_effort = getattr(slot_entry, "messages_effort", None)
        effort = (
            slot_effort
            if slot_effort is not None
            else (primary_msg_opts.effort if primary_msg_opts is not None else None)
        )
        return AnthropicMessagesProvider(
            slot_settings,
            ProviderPolicy(max_output_tokens=max_tokens, timeout_seconds=timeout_floor),
            anthropic_version=version,
            auth_scheme=auth_scheme,
            max_tokens=max_tokens,
            effort=effort,
        )
    return OpenAICompatibleLlmProvider(
        slot_settings,
        policy=ProviderPolicy(timeout_seconds=timeout_floor),
    )


def _platform_primary_slot_profile(primary_provider: Any) -> Any:
    """Build a full ModelSlotBinding from a platform wire provider when available, else None."""
    from .research_model_slots import ModelSlotBinding

    settings = getattr(primary_provider, "settings", None)
    if settings is None:
        return None
    base_url = getattr(settings, "base_url", None)
    model = getattr(settings, "model", None)
    if not base_url or not model:
        return None
    cls_name = type(primary_provider).__name__
    if "AnthropicMessages" in cls_name:
        protocol = "anthropic_messages"
    elif "OpenAIResponses" in cls_name:
        protocol = "openai_responses"
    else:
        protocol = "openai_chat_completions"
    try:
        return ModelSlotBinding(
            protocol=protocol,
            base_url=base_url,
            model=model,
            credential_ref="platform_primary",
            tools_verified=True,
        )
    except ValueError:
        return None


def _build_slot_providers_and_caps(
    *,
    account_id: str,
    slot_names: Sequence[str],
    resolved_slots: Any,
    settings: OpenAICompatibleSettings | None,
    config: StoredModelConfig | None,
) -> tuple[dict[str, Any], dict[str, int]]:
    """Build per-slot wire providers and output caps for overridden logical slots."""
    slot_providers: dict[str, Any] = {}
    slot_max_tokens: dict[str, int] = {}
    for sname in slot_names:
        cap: int | None = None
        slot_overridden = False
        if resolved_slots is not None:
            slot_entry = resolved_slots.slot_for(sname)
            slot_overridden = bool(getattr(slot_entry, "differs_from_primary", False))
            p_override = _build_squad_slot_provider(
                account_id,
                slot_entry,
                settings,
                config,
            )
            if p_override is not None:
                slot_providers[sname] = p_override
            slot_gen = getattr(slot_entry, "generation_parameters", None)
            cap = (
                getattr(slot_entry, "messages_max_tokens", None)
                or (
                    getattr(slot_gen, "max_output_tokens", None)
                    or getattr(slot_gen, "max_completion_tokens", None)
                    or getattr(slot_gen, "max_tokens", None)
                    if slot_gen is not None
                    else None
                )
            )
        if cap is None and config is not None and not slot_overridden:
            if config.messages_options is not None and config.messages_options.max_tokens:
                cap = config.messages_options.max_tokens
            elif config.generation_parameters is not None:
                cap = (
                    getattr(config.generation_parameters, "max_output_tokens", None)
                    or getattr(config.generation_parameters, "max_completion_tokens", None)
                    or getattr(config.generation_parameters, "max_tokens", None)
                )
        if type(cap) is int and cap > 0:
            slot_max_tokens[sname] = cap
    return slot_providers, slot_max_tokens


def _resolve_earnings_squad_runtime(
    *,
    account: LocalAccount,
    topic: ResearchTopic,
    request: EarningsSquadApiRunRequest | None,
    http_request: Request,
    operation_id: str,
    run_id: str,
    checkpoint_store: _RepoSquadCheckpointStore,
    org_sink: Callable[[OrgGraphEvent], None],
    cancel_event: Event | None = None,
    cancel_checker: Callable[[], bool] | None = None,
) -> tuple[EarningsSquadOrchestrator, dict[str, Any]]:
    from .research_fin_tools import FinDataToolbox

    stored_slots = model_settings.model_slots(account.account_id)
    primary_profile = model_settings.primary_slot_profile(account.account_id)
    requested_slots = request.slot_overrides if (request and request.slot_overrides is not None) else stored_slots

    hook = getattr(app.state, "earnings_squad_hook", None)
    hook_res = _invoke_squad_hook(
        hook,
        account=account,
        topic=topic,
        request=request,
        operation_id=operation_id,
        run_id=run_id,
        checkpoint_store=checkpoint_store,
        org_sink=org_sink,
    )

    if isinstance(hook_res, EarningsSquadOrchestrator):
        orch = hook_res
        if org_sink not in orch._org_sinks:
            orch._org_sinks.append(org_sink)
        routing_summary = slot_routing_summary(requested_slots, primary_profile=primary_profile)
        return orch, routing_summary

    hook_dict: Mapping[str, Any] = hook_res if isinstance(hook_res, Mapping) else {}
    if isinstance(hook_dict.get("orchestrator"), EarningsSquadOrchestrator):
        orch = hook_dict["orchestrator"]
        if org_sink not in orch._org_sinks:
            orch._org_sinks.append(org_sink)
        routing_summary = slot_routing_summary(
            hook_dict.get("resolved_slots") or hook_dict.get("slot_overrides") or requested_slots,
            primary_profile=hook_dict.get("primary_profile") or primary_profile,
        )
        return orch, routing_summary

    effective_as_of = request.as_of if (request and request.as_of is not None) else topic.request.as_of
    source_by_id, init_texts, init_perms = _topic_attached_sources_for_squad(
        account.account_id,
        topic,
        as_of=effective_as_of,
    )

    effective_resolved_slots = hook_dict.get("resolved_slots")
    effective_slot_bindings = hook_dict.get("slot_bindings")
    effective_primary_profile = hook_dict.get("primary_profile") if "primary_profile" in hook_dict else primary_profile
    effective_slot_overrides = hook_dict.get("slot_overrides") if "slot_overrides" in hook_dict else requested_slots
    effective_cancel_event = hook_dict.get("cancel_event") or cancel_event

    model_runner = hook_dict.get("model_runner")
    if model_runner is None:
        primary_provider, is_personal = _model_provider_for_account(account, http_request, research=True)
        try:
            settings, config = model_settings.runtime_configuration(account.account_id)
        except ModelCredentialError as error:
            raise ApiProblem(error.status_code, error.code, error.message, retryable=error.status_code == 503) from error

        if not is_personal and effective_primary_profile is None:
            effective_primary_profile = _platform_primary_slot_profile(primary_provider)

        if effective_resolved_slots is None and effective_slot_bindings is None:
            if effective_primary_profile is not None:
                try:
                    effective_resolved_slots = resolve_model_slots(
                        effective_primary_profile,
                        effective_slot_overrides,
                        strict=True,
                    )
                except ModelSlotError as error:
                    raise ApiProblem(422, "invalid_request", str(error)) from error
            elif effective_slot_overrides is not None:
                # Platform mode without a full wire primary (e.g. dev/MockResearchProvider):
                # validate configured slots cleanly while letting unset slots inherit fallback.
                fallback_model = getattr(primary_provider, "name", None) or "platform_primary"
                try:
                    effective_slot_bindings = resolve_squad_slots(
                        primary_profile={"model": fallback_model, "native_tools": True},
                        slot_overrides=effective_slot_overrides,
                    )
                except SquadConfigurationError as error:
                    raise ApiProblem(422, "invalid_request", str(error)) from error

        slot_providers, slot_max_tokens = _build_slot_providers_and_caps(
            account_id=account.account_id,
            slot_names=("fast_extractor", "deep_reasoner", "bear_reviewer", "writer"),
            resolved_slots=effective_resolved_slots,
            settings=settings,
            config=config,
        )
        model_runner = _AccountSlotModelRunner(
            providers_by_slot=slot_providers,
            default_provider=_with_squad_provider_timeout_floor(primary_provider),
            cancel_event=effective_cancel_event,
            cancel_checker=cancel_checker,
            budget=hook_dict.get("budget"),
            slot_max_output_tokens=slot_max_tokens,
        )

    prefetch_deps = hook_dict.get("prefetch_deps")
    tool_runner = hook_dict.get("tool_runner")
    if prefetch_deps is None:
        sec_agent_raw, sec_ok = _configured_sec_user_agent()
        market_key, market_owner = _resolve_market_key(account.account_id)
        tushare_key, tushare_owner = _resolve_tushare_key(account.account_id)
        fmp_key, fmp_owner = _resolve_fmp_key(account.account_id)
        fin_box = FinDataToolbox(
            account_id=account.account_id,
            market_key=market_key,
            credential_owner=market_owner or "user_byok",
            sec_user_agent=sec_agent_raw,
            tushare_key=tushare_key,
            tushare_owner=tushare_owner or "user_byok",
            fmp_key=fmp_key,
            fmp_owner=fmp_owner or "user_byok",
            peer_snapshot_cache=PEER_COMPANY_SNAPSHOTS,
            bank_disclosure_cache=BANK_DISCLOSURE_SNAPSHOTS,
            persist=lambda item, **kwargs: research_sources.create(account.account_id, item, **kwargs),
        )
        sec_adapter = SecEdgarAdapter(user_agent=sec_agent_raw) if sec_ok and sec_agent_raw else None
        sec_deep = SecDeepAdapter(adapter=sec_adapter) if sec_adapter is not None else None
        fmp_adapter = (
            FmpEarningsAdapter(
                api_key=fmp_key,
                credential_owner=fmp_owner or "user_byok",
                account_id=account.account_id,
            )
            if fmp_key
            else None
        )
        ext_service = ExternalEarningsService(provider=fmp_adapter, account_id=account.account_id)
        if tool_runner is None:
            tool_runner = FinToolboxToolRunner(fin_box, source_by_id=source_by_id)

        def _resolve_live_market_price(entity_id: str | None, symbol: str | None) -> Decimal | None:
            from .research_fin_tools import MarketDataRequest, MarketSpec
            try:
                eid_text = (entity_id or "").strip() or None
                sym_text = (symbol or "").strip().upper() or None
                req_eid = eid_text if (eid_text and ":" in eid_text and not eid_text.lower().startswith("cik:")) else None
                req_exchange: str | None = None
                if req_eid is not None:
                    ex_part, sym_part = req_eid.split(":", 1)
                    if not sym_text and sym_part.strip():
                        sym_text = sym_part.strip().upper()
                    req_exchange = ex_part.strip().upper() or None
                if not req_eid and not sym_text:
                    return None
                if effective_as_of is not None:
                    cutoff_day = effective_as_of.date()
                    md_req = MarketDataRequest(
                        entity_id=req_eid,
                        symbol=None if req_eid else sym_text,
                        exchange=req_exchange,
                        interval="1day",
                        start_date=cutoff_day - timedelta(days=10),
                        end_date=cutoff_day,
                        rationale="Stage 0 latest close price lookup for Reverse-DCF valuation.",
                    )
                else:
                    md_req = MarketDataRequest(
                        entity_id=req_eid,
                        symbol=None if req_eid else sym_text,
                        exchange=req_exchange,
                        interval="1day",
                        lookback="5d",
                        rationale="Stage 0 latest close price lookup for Reverse-DCF valuation.",
                    )
                spec = fin_box.market_spec(md_req, {})
                if not isinstance(spec, MarketSpec):
                    return None
                outcome = fin_box.market_data(spec)
                if outcome is None or not isinstance(outcome.result, Mapping):
                    return None
                if outcome.result.get("status") not in ("ok", "partial"):
                    return None
                if outcome.source is not None and isinstance(getattr(outcome.source, "text", None), str):
                    lines = [ln.strip() for ln in outcome.source.text.splitlines() if ln.strip()]
                    for ln in reversed(lines):
                        match = re.search(r"\bC\s+([0-9]+(?:\.[0-9]+)?)", ln)
                        if match:
                            return Decimal(match.group(1))
                raw_close = outcome.result.get("close")
                if raw_close is None:
                    raw_close = outcome.result.get("close_price")
                if raw_close is not None:
                    return Decimal(str(raw_close))
                return None
            except Exception:
                return None

        prefetch_deps = PrefetchDependencies(
            sec_adapter=sec_adapter,
            sec_deep=sec_deep,
            external_earnings=ext_service,
            tool_runner=tool_runner,
            market_price_fn=_resolve_live_market_price,
            peer_snapshot_cache=PEER_COMPANY_SNAPSHOTS,
            bank_disclosure_cache=BANK_DISCLOSURE_SNAPSHOTS,
            initial_source_texts=init_texts,
            initial_source_permissions=init_perms,
        )
    elif tool_runner is None:
        tool_runner = prefetch_deps.tool_runner

    try:
        orch = EarningsSquadOrchestrator(
            model_runner=model_runner,
            tool_runner=tool_runner,
            prefetch_deps=prefetch_deps,
            slot_bindings=effective_slot_bindings,
            resolved_slots=effective_resolved_slots,
            primary_profile=effective_primary_profile if effective_slot_bindings is None and effective_resolved_slots is None else None,
            slot_overrides=effective_slot_overrides if effective_slot_bindings is None and effective_resolved_slots is None else None,
            checkpoint_store=checkpoint_store,
            org_sinks=[org_sink],
            context=hook_dict.get("context"),
            budget=hook_dict.get("budget"),
            cancel_event=effective_cancel_event,
            max_worker_concurrency=int(hook_dict.get("max_worker_concurrency") or 3),
        )
    except SquadConfigurationError as error:
        raise ApiProblem(422, "invalid_request", str(error)) from error

    routing_summary = slot_routing_summary(
        effective_resolved_slots or effective_slot_overrides,
        primary_profile=effective_primary_profile,
    )
    return orch, routing_summary


class _SquadOperationOutcome(BaseModel):
    run_id: str
    dossier_id: str
    ticker: str | None = None
    cik: str | None = None


def _cancel_active_earnings_squad(account_id: str, topic_id: str, operation_id: str) -> None:
    if not topic_id:
        return
    with _ACTIVE_SQUAD_LOCK:
        active = _ACTIVE_SQUAD_RUNS.get((account_id, topic_id))
        active_orch = active.get("orchestrator") if active and active.get("operation_id") == operation_id else None
    if active_orch is not None and callable(getattr(active_orch, "cancel", None)):
        active_orch.cancel()
    state_key = _squad_state_key(account_id, topic_id)

    def mark_cancelled() -> None:
        cur = EARNINGS_SQUAD_STATES.get(state_key)
        if not isinstance(cur, Mapping) or cur.get("operation_id") != operation_id:
            return
        if cur.get("status") == "running":
            EARNINGS_SQUAD_STATES.put(
                state_key,
                {**dict(cur), "status": "cancelled", "updated_at": lifecycle_clock.now().isoformat()},
            )

    EARNINGS_SQUAD_STATES.with_advisory_lock(f"squad-state:{state_key}", mark_cancelled)
    _update_turn_status(topic_id, operation_id, "stopped")


def _prepare_earnings_squad_execution(
    *,
    account: LocalAccount,
    topic: ResearchTopic,
    topic_id: str,
    http_request: Request,
    request: EarningsSquadApiRunRequest,
    operation_id: str,
    run_id: str,
    routing_reason: str | None = None,
    cancel_checker: Callable[[], bool] | None = None,
) -> tuple[
    Callable[[], None],
    Callable[[], tuple[str, EarningsDossier | None, str | None, bool]],
    EarningsSquadOrchestrator,
    dict[str, Any],
    list[OrgGraphEvent],
    SquadCheckpoint | None,
]:
    state_key = _squad_state_key(account.account_id, topic_id)
    prior_state = EARNINGS_SQUAD_STATES.get(state_key)
    cp_store = _RepoSquadCheckpointStore(account_id=account.account_id, topic_id=topic_id, state_lock_key=state_key)

    question = (request.question or "").strip() or (topic.request.question or "").strip() or DOCUMENT_OVERVIEW_QUESTION
    effective_as_of = request.as_of if request.as_of is not None else topic.request.as_of
    fmp_key, _ = _resolve_fmp_key(account.account_id)
    try:
        validated_periods = [PeriodFinancials.model_validate(item) for item in request.period_financials]
        validated_guidance = [GuidanceMetricInput.model_validate(item) for item in request.guidance_inputs]
        validated_bridges = [NonGaapBridgeInput.model_validate(item) for item in request.nongaap_bridges]
    except Exception as error:
        raise ApiProblem(422, "invalid_request", f"Invalid earnings diagnostic input: {error}") from error

    prefetch_req = SquadPrefetchRequest(
        question=question,
        entity_id=request.entity_id,
        cik=request.cik,
        symbol=request.symbol,
        company_name=request.company_name,
        sic_code=request.sic_code,
        sic_description=request.sic_description,
        period_label=request.period_label,
        as_of=effective_as_of,
        account_id=account.account_id,
        fmp_byok_api_key=fmp_key,
        close_price=request.close_price,
        filing_form=request.filing_form,
        filing_accession=request.filing_accession,
        prior_filing_accession=request.prior_filing_accession,
        fiscal_year=request.fiscal_year,
        fiscal_quarter=request.fiscal_quarter,
        period_financials=validated_periods,
        guidance_inputs=validated_guidance,
        nongaap_bridges=validated_bridges,
    )

    event_lock = RLock()
    org_events_buf: list[OrgGraphEvent] = []

    def emit_org_event(ev: OrgGraphEvent) -> None:
        with event_lock:
            if not any(existing.sequence == ev.sequence for existing in org_events_buf):
                org_events_buf.append(ev)
        ev_dict = ev.model_dump(mode="json")

        def append_event() -> None:
            cur = EARNINGS_SQUAD_STATES.get(state_key)
            if not isinstance(cur, Mapping) or cur.get("run_id") != run_id:
                return
            updated = dict(cur)
            events_list = list(updated.get("org_events") or [])
            if not any(isinstance(item, Mapping) and item.get("sequence") == ev.sequence for item in events_list):
                events_list.append(ev_dict)
            updated["org_events"] = events_list
            updated["updated_at"] = lifecycle_clock.now().isoformat()
            EARNINGS_SQUAD_STATES.put(state_key, updated)

        EARNINGS_SQUAD_STATES.with_advisory_lock(f"squad-state:{state_key}", append_event)
        research_live_broker.publish_org_graph_event(operation_id, ev)

    squad_cancel_event = Event()
    orch, routing_summary = _resolve_earnings_squad_runtime(
        account=account,
        topic=topic,
        request=request,
        http_request=http_request,
        operation_id=operation_id,
        run_id=run_id,
        checkpoint_store=cp_store,
        org_sink=emit_org_event,
        cancel_event=squad_cancel_event,
        cancel_checker=cancel_checker,
    )

    # Apply explicit budget overrides if caller set any
    if any(v is not None for v in (request.max_model_calls, request.max_search_calls, request.max_total_tokens, request.max_elapsed_seconds)):
        deadline = monotonic() + request.max_elapsed_seconds if request.max_elapsed_seconds is not None else float("inf")
        orch._budget = ResearchExecutionBudget(
            request.max_model_calls,
            request.max_search_calls,
            request.max_total_tokens,
            deadline,
        )
    if isinstance(orch._model_runner, _AccountSlotModelRunner):
        orch._model_runner.bind_runtime(
            cancel_event=orch._cancel_event,
            cancel_checker=cancel_checker,
            budget=orch._budget,
        )

    resume_cp: SquadCheckpoint | None = None
    superseded_checkpoint: SquadCheckpoint | None = None
    existing_steering: list[dict[str, Any]] = []
    if request.resume_from_checkpoint or request.resume_run_id:
        resume_cp = cp_store.load(run_id)
        if resume_cp is None and isinstance(prior_state, Mapping) and isinstance(prior_state.get("checkpoint"), Mapping):
            resume_cp = SquadCheckpoint.model_validate(prior_state["checkpoint"])
        if resume_cp is not None:
            if resume_cp.snapshot and resume_cp.snapshot.bank_disclosure and resume_cp.snapshot.bank_disclosure.schema_version != BANK_DISCLOSURE_VERSION:
                superseded_checkpoint = resume_cp
                previous = resume_cp.snapshot
                # Keep the fiscal scope, accepted instructions and charged usage.
                # Rebuild dependent stages from verified data on this authorized resume.
                scope = {k: getattr(previous, k) for k in (
                    "entity_id", "symbol", "cik", "company_name", "as_of", "filing_accession",
                    "prior_filing_accession", "current_filing_url", "prior_filing_url", "period_label",
                ) if getattr(previous, k) is not None and getattr(prefetch_req, k) is None}
                prefetch_req = prefetch_req.model_copy(update=scope)
                resume_cp = SquadCheckpoint(
                    run_id=resume_cp.run_id, question=resume_cp.question, entity_id=previous.entity_id,
                    symbol=previous.symbol, cik=previous.cik, user_instructions=resume_cp.user_instructions,
                    slot_usage=resume_cp.slot_usage, stage_usage=resume_cp.stage_usage,
                    org_events=resume_cp.org_events, last_sequence=resume_cp.last_sequence,
                )
            org_events_buf.extend(resume_cp.org_events)
        if isinstance(prior_state, Mapping) and isinstance(prior_state.get("steering_instructions"), list):
            existing_steering = list(prior_state["steering_instructions"])

    seed_instructions: list[UserSteeringInstruction] = []
    for raw_item in existing_steering:
        try:
            seed_instructions.append(UserSteeringInstruction.model_validate(raw_item))
        except Exception:
            pass
    next_seq = max(
        [i.sequence for i in seed_instructions] + ([max((i.sequence for i in resume_cp.user_instructions), default=0)] if resume_cp else [0])
    ) + 1
    for text in request.user_instructions:
        cleaned = text.strip()
        if cleaned:
            instr = UserSteeringInstruction(sequence=next_seq, text=cleaned)
            seed_instructions.append(instr)
            existing_steering.append(instr.model_dump(mode="json"))
            next_seq += 1

    def init_state() -> None:
        previous_row = EARNINGS_SQUAD_STATES.get(state_key) or {}
        old_dossier = previous_row.get("dossier")
        if isinstance(old_dossier, Mapping) and needs_bank_restatement(old_dossier["snapshot"]):
            _archive_bank_dossier(previous_row, old_dossier)
        if superseded_checkpoint is not None:
            archive_key = _squad_checkpoint_key(account.account_id, topic_id, f"original_bank_{run_id}")
            if EARNINGS_SQUAD_CHECKPOINTS.get(archive_key) is None:
                EARNINGS_SQUAD_CHECKPOINTS.put(archive_key, {
                    "account_id": account.account_id, "topic_id": topic_id, "run_id": run_id,
                    "checkpoint": superseded_checkpoint.model_dump(mode="json"),
                })
        EARNINGS_SQUAD_STATES.put(state_key, {
            "account_id": account.account_id,
            "topic_id": topic_id,
            "run_id": run_id,
            "operation_id": operation_id,
            "run_mode": "earnings_squad",
            "ticker": request.symbol,
            "cik": request.cik,
            "entity_id": request.entity_id,
            "company_name": request.company_name,
            "routing_reason": routing_reason,
            "status": "running",
            "dossier": resume_cp.dossier.model_dump(mode="json") if resume_cp and resume_cp.dossier else None,
            "org_events": [ev.model_dump(mode="json") for ev in org_events_buf],
            "slot_routing_summary": routing_summary,
            "steering_instructions": existing_steering,
            "checkpoint": resume_cp.model_dump(mode="json") if resume_cp else None,
            "checkpoint_completed_stages": list(resume_cp.completed_stages) if resume_cp else [],
            "error": None,
            "rejection_details": None,
            "updated_at": lifecycle_clock.now().isoformat(),
        })

    def persist_checkpoint_and_check_cancel(cp: SquadCheckpoint) -> None:
        # The orchestrator saves before invoking this callback. A custom runner
        # can supply its own store; mirror only those checkpoints to the API.
        if orch._checkpoint_store is not cp_store:
            cp_store.save(cp)
        if cancel_checker is not None and cancel_checker():
            orch.cancel()

    def execute_run() -> tuple[str, EarningsDossier | None, str | None, bool]:
        status_out: Literal["completed", "failed", "cancelled"] = "completed"
        dossier_out: EarningsDossier | None = None
        err_out: str | None = None
        rejection_details_out: dict[str, Any] | None = None
        config_error = False
        try:
            if cancel_checker is not None and cancel_checker():
                orch.cancel()
            dossier_out = orch.run(
                prefetch_req,
                run_id=run_id,
                resume_from=resume_cp,
                user_instructions=seed_instructions,
                on_stage_complete=lambda _stage, cp: persist_checkpoint_and_check_cancel(cp),
                on_worker_complete=lambda _role, _batch, cp: persist_checkpoint_and_check_cancel(cp),
            )
            status_out = "completed"
        except SquadCancelledError as exc:
            status_out = "cancelled"
            err_out = str(exc)
        except SquadConfigurationError as exc:
            status_out = "failed"
            err_out = str(exc)
            config_error = True
        except Exception as exc:
            status_out = "failed"
            err_out = str(exc)
            raw_rej = getattr(exc, "rejection_details", None)
            if isinstance(raw_rej, Mapping) and raw_rej:
                rejection_details_out = dict(raw_rej)
            elif getattr(exc, "code", None) == "provider_request_rejected":
                fallback_rej: dict[str, Any] = {}
                if getattr(exc, "upstream_status", None) is not None:
                    fallback_rej["status_code"] = exc.upstream_status
                if getattr(exc, "parameter", None):
                    fallback_rej["error_param"] = exc.parameter
                if fallback_rej:
                    rejection_details_out = fallback_rej
        finally:
            final_cp = cp_store.load(run_id)
            with event_lock:
                events_final = list(final_cp.org_events) if final_cp and final_cp.org_events else list(org_events_buf)

            def finalize_state() -> None:
                cur = EARNINGS_SQUAD_STATES.get(state_key) or {}
                if cur.get("operation_id") and cur.get("operation_id") != operation_id:
                    return
                updated = dict(cur)
                updated["status"] = status_out
                updated["run_mode"] = "earnings_squad"
                if dossier_out is not None:
                    updated["dossier"] = dossier_out.model_dump(mode="json")
                    updated["ticker"] = dossier_out.symbol or updated.get("ticker")
                    updated["cik"] = dossier_out.cik or updated.get("cik")
                    updated["entity_id"] = dossier_out.entity_id or updated.get("entity_id")
                    updated["company_name"] = dossier_out.company_name or updated.get("company_name")
                if final_cp is not None:
                    updated["checkpoint"] = final_cp.model_dump(mode="json")
                    updated["checkpoint_completed_stages"] = list(final_cp.completed_stages)
                updated["org_events"] = [ev.model_dump(mode="json") for ev in events_final]
                updated["error"] = err_out
                updated["rejection_details"] = rejection_details_out
                updated["updated_at"] = lifecycle_clock.now().isoformat()
                EARNINGS_SQUAD_STATES.put(state_key, updated)

            EARNINGS_SQUAD_STATES.with_advisory_lock(f"squad-state:{state_key}", finalize_state)
            if dossier_out is not None and getattr(dossier_out, "locked", False):
                _prewarm_v25_layer1_async(dossier_out.model_dump(mode="json"))
            with _ACTIVE_SQUAD_LOCK:
                active = _ACTIVE_SQUAD_RUNS.get((account.account_id, topic_id))
                if active and active.get("operation_id") == operation_id:
                    _ACTIVE_SQUAD_RUNS.pop((account.account_id, topic_id), None)
            terminal_progress: dict[str, Any] = {
                "org_events": [ev.model_dump(mode="json") for ev in events_final],
                "logical_status": "stopped" if status_out == "cancelled" else status_out,
                "current_operation_id": operation_id,
            }
            if rejection_details_out is not None:
                terminal_progress["rejection_details"] = rejection_details_out
            research_live_broker.publish_terminal(
                operation_id,
                operation_status=status_out,
                version_id=dossier_out.dossier_id if dossier_out is not None else None,
                progress=terminal_progress,
            )
        return status_out, dossier_out, err_out, config_error

    return init_state, execute_run, orch, routing_summary, org_events_buf, resume_cp


def _start_auto_routed_earnings_squad(
    *,
    topic_id: str,
    topic: ResearchTopic,
    request: ResearchRunRequest,
    run_request_payload: dict[str, Any],
    response: Response,
    idempotency_key: str,
    http_request: Request,
    account: LocalAccount,
    effective_question: str,
    question_origin: str,
    turn_meta: dict[str, Any],
    route_decision: EarningsSquadRouteDecision,
) -> ResearchStartResponse:
    squad_run_id = f"sqrun_{uuid4().hex[:12]}"
    state_key = _squad_state_key(account.account_id, topic_id)
    squad_req = EarningsSquadApiRunRequest(
        question=effective_question,
        entity_id=route_decision.entity_id,
        cik=route_decision.cik,
        symbol=route_decision.ticker,
        company_name=route_decision.company_name,
        as_of=topic.request.as_of,
        execution_mode="async",
        background=True,
        run_id=squad_run_id,
        max_model_calls=request.max_model_calls,
        max_search_calls=request.max_search_calls,
        max_total_tokens=request.max_total_tokens,
        max_elapsed_seconds=float(request.max_elapsed_seconds) if request.max_elapsed_seconds is not None else None,
    )
    identity = (account.account_id, topic_id, turn_meta["turn_id"])
    runtime_holder: dict[str, Any] = {}

    def admit_squad_operation(operation_id: str) -> None:
        current_status = TURN_STATUS.get(topic_id)
        if current_status and current_status.get("owner_id") == account.account_id and current_status.get("logical_status") == "awaiting_user":
            raise ApiProblem(409, "lifecycle_conflict", "Answer or stop the waiting research turn first.")
        if _topic_has_active_run(account.account_id, topic_id):
            raise ApiProblem(409, "lifecycle_conflict", "Another research run is already active for this topic.")
        if research_topics.get(account.account_id, topic_id).versions[-1].version_id != request.parent_version_id:
            raise ApiProblem(409, "lifecycle_conflict", "Research changed before the run was admitted.")

        init_state, execute_run, orch, routing_summary, _events_buf, _resume_cp = _prepare_earnings_squad_execution(
            account=account,
            topic=topic,
            topic_id=topic_id,
            http_request=http_request,
            request=squad_req,
            operation_id=operation_id,
            run_id=squad_run_id,
            routing_reason=route_decision.reason,
            cancel_checker=lambda: operations.cancel_event(operation_id).is_set(),
        )
        runtime_holder["execute_run"] = execute_run

        TURN_RECORDS.put(operation_id, {
            "account_id": account.account_id,
            "topic_id": topic_id,
            "turn_id": turn_meta["turn_id"],
        })
        try:
            turn_instructions.begin(*identity, operation_id)
        except (InstructionNotFound, InstructionConflict, InstructionInvalid) as error:
            raise _turn_http_error(error) from error

        with _ACTIVE_SQUAD_LOCK:
            _ACTIVE_SQUAD_RUNS[(account.account_id, topic_id)] = {
                "run_id": squad_run_id,
                "operation_id": operation_id,
                "orchestrator": orch,
            }
        try:
            EARNINGS_SQUAD_STATES.with_advisory_lock(f"squad-state:{state_key}", init_state)
        except Exception:
            with _ACTIVE_SQUAD_LOCK:
                cur_active = _ACTIVE_SQUAD_RUNS.get((account.account_id, topic_id))
                if cur_active and cur_active.get("operation_id") == operation_id:
                    _ACTIVE_SQUAD_RUNS.pop((account.account_id, topic_id), None)
            raise
        TURN_STATUS.put(topic_id, {
            "owner_id": account.account_id,
            "topic_id": topic_id,
            "turn_id": turn_meta["turn_id"],
            "current_operation_id": operation_id,
            "logical_status": "running",
            "run_mode": "earnings_squad",
            "squad_run_id": squad_run_id,
            "ticker": route_decision.ticker,
            "cik": route_decision.cik,
        })
        RESEARCH_RUN_INPUTS.put(operation_id, {
            "schema_version": "1",
            "operation_id": operation_id,
            "owner_id": account.account_id,
            "topic_id": topic_id,
            "parent_version_id": request.parent_version_id,
            "captured_at": lifecycle_clock.now().isoformat(),
            "question_origin": question_origin,
            "question": effective_question,
            "turn": {**turn_meta, "operation_ids": [*turn_meta["operation_ids"], operation_id]},
            "run_mode": "earnings_squad",
            "squad_run_id": squad_run_id,
            "ticker": route_decision.ticker,
            "cik": route_decision.cik,
            "entity_id": route_decision.entity_id,
            "company_name": route_decision.company_name,
            "routing_reason": route_decision.reason,
            "slot_routing_summary": routing_summary,
            "budget": {key: value for key, value in _request_payload(request).items() if key != "question_override"},
        })

    def _seal_squad_turn(operation_id: str) -> None:
        try:
            doc = turn_instructions.read(*identity)
            if doc.get("status") == "open":
                turn_instructions.seal(*identity, doc["sequence"], operation_id=operation_id)
        except Exception:
            pass

    def build_squad_operation(operation_id: str) -> tuple[BaseModel, str]:
        execute_run = runtime_holder["execute_run"]
        status_out, dossier_out, err_out, is_config_err = execute_run()
        if status_out == "completed" and dossier_out is not None:
            outcome = _SquadOperationOutcome(
                run_id=squad_run_id,
                dossier_id=dossier_out.dossier_id,
                ticker=dossier_out.symbol or route_decision.ticker,
                cik=dossier_out.cik or route_decision.cik,
            )
            return outcome, dossier_out.dossier_id
        if status_out == "cancelled":
            _update_turn_status(topic_id, operation_id, "stopped")
            _seal_squad_turn(operation_id)
            raise ApiProblem(500, "internal_error", err_out or "Earnings squad execution was cancelled.")
        _update_turn_status(topic_id, operation_id, "failed")
        _seal_squad_turn(operation_id)
        if is_config_err:
            raise ApiProblem(422, "invalid_request", err_out or "Invalid model slot configuration.")
        raise ApiProblem(500, "internal_error", err_out or "Earnings squad execution failed.")

    def commit_squad_operation(operation_id: str, result: BaseModel) -> None:
        assert isinstance(result, _SquadOperationOutcome)
        _update_turn_status(topic_id, operation_id, "completed", result.dossier_id)
        _seal_squad_turn(operation_id)

    op_resp, replayed = operations.submit_async(
        endpoint=f"/v1/research/topics/{topic_id}/runs",
        idempotency_key=idempotency_key,
        owner_subject=f"account:{account.account_id}",
        request_payload=run_request_payload,
        result_field="research",
        build_result=build_squad_operation,
        session_id=topic_id,
        before_accept=admit_squad_operation,
        commit_result=commit_squad_operation,
    )
    _mark_replay(response, replayed)
    stored = RESEARCH_RUN_INPUTS[op_resp.operation.operation_id]
    return _start_response_from_inputs(op_resp.operation, stored)


@app.post(
    "/v2/research/topics/{topic_id}/earnings-squad/run",
    response_model=EarningsSquadRunResponse,
    include_in_schema=False,
)
def run_earnings_squad(
    topic_id: str,
    http_request: Request,
    response: Response,
    request: EarningsSquadApiRunRequest = Body(default_factory=EarningsSquadApiRunRequest),
) -> EarningsSquadRunResponse:
    """Execute (or resume from checkpoint) the 6-stage Scheme 2 US Earnings Research Squad."""
    account = _authenticated_account(http_request.headers.get("Authorization"))
    try:
        topic = research_topics.get(account.account_id, topic_id)
    except TopicNotFound as error:
        raise ApiProblem(404, "not_found", "Research topic not found.") from error

    state_key = _squad_state_key(account.account_id, topic_id)
    if _topic_has_active_run(account.account_id, topic_id):
        raise ApiProblem(409, "lifecycle_conflict", "An earnings squad run is already active for this topic.")

    prior_state = EARNINGS_SQUAD_STATES.get(state_key)
    resume_target_run_id = request.resume_run_id or (
        prior_state.get("run_id") if request.resume_from_checkpoint and isinstance(prior_state, Mapping) else None
    )
    run_id = request.run_id or resume_target_run_id or f"sqrun_{uuid4().hex[:12]}"
    operation_id = f"sqop_{uuid4().hex[:16]}"

    init_state, execute_run, orch, routing_summary, org_events_buf, resume_cp = _prepare_earnings_squad_execution(
        account=account,
        topic=topic,
        topic_id=topic_id,
        http_request=http_request,
        request=request,
        operation_id=operation_id,
        run_id=run_id,
    )
    with _ACTIVE_SQUAD_LOCK:
        _ACTIVE_SQUAD_RUNS[(account.account_id, topic_id)] = {
            "run_id": run_id,
            "operation_id": operation_id,
            "orchestrator": orch,
        }
    try:
        EARNINGS_SQUAD_STATES.with_advisory_lock(f"squad-state:{state_key}", init_state)
    except Exception:
        with _ACTIVE_SQUAD_LOCK:
            cur_active = _ACTIVE_SQUAD_RUNS.get((account.account_id, topic_id))
            if cur_active and cur_active.get("operation_id") == operation_id:
                _ACTIVE_SQUAD_RUNS.pop((account.account_id, topic_id), None)
        raise

    is_async = request.background or request.execution_mode == "async"
    if is_async:
        thread = Thread(target=execute_run, name=f"earnings-squad-{run_id}", daemon=True)
        with _ACTIVE_SQUAD_LOCK:
            if (account.account_id, topic_id) in _ACTIVE_SQUAD_RUNS:
                _ACTIVE_SQUAD_RUNS[(account.account_id, topic_id)]["thread"] = thread
        thread.start()
        response.status_code = 202
        return EarningsSquadRunResponse(
            topic_id=topic_id,
            run_id=run_id,
            operation_id=operation_id,
            status="running",
            run_mode="earnings_squad",
            ticker=request.symbol or (resume_cp.symbol if resume_cp else None),
            cik=request.cik or (resume_cp.cik if resume_cp else None),
            dossier=resume_cp.dossier if resume_cp else None,
            org_events=list(org_events_buf),
            slot_routing_summary=routing_summary,
            checkpoint_completed_stages=list(resume_cp.completed_stages) if resume_cp else [],
        )

    final_status, final_dossier, final_err, is_config_err = execute_run()
    final_row = EARNINGS_SQUAD_STATES.get(state_key) or {}
    if final_status == "failed" and final_dossier is None:
        if is_config_err:
            raise ApiProblem(422, "invalid_request", final_err or "Invalid model slot configuration.")
        raise ApiProblem(500, "internal_error", final_err or "Earnings squad execution failed.")
    return EarningsSquadRunResponse(
        topic_id=topic_id,
        run_id=run_id,
        operation_id=operation_id,
        status=final_status,
        run_mode="earnings_squad",
        ticker=(final_dossier.symbol if final_dossier else None) or final_row.get("ticker") or request.symbol,
        cik=(final_dossier.cik if final_dossier else None) or final_row.get("cik") or request.cik,
        dossier=final_dossier,
        org_events=[OrgGraphEvent.model_validate(ev) for ev in final_row.get("org_events") or []],
        slot_routing_summary=routing_summary,
        checkpoint_completed_stages=list(final_row.get("checkpoint_completed_stages") or []),
        error=final_err,
        rejection_details=dict(final_row["rejection_details"]) if isinstance(final_row.get("rejection_details"), Mapping) else None,
    )


def _archive_bank_dossier(row: Mapping, raw: Mapping) -> dict:
    """Called with the topic state locked, before replacing or correcting a report."""
    digest = raw["dossier_sha256"]
    archive_key = _squad_checkpoint_key(row["account_id"], row["topic_id"], f"restatement_{digest}")
    archive = EARNINGS_SQUAD_CHECKPOINTS.get(archive_key)
    if archive is not None and archive["bank_restatement"].get("rules_version") == BANK_DISCLOSURE_VERSION:
        return archive["bank_restatement"]
    record = {"original_sha256": digest, "rules_version": BANK_DISCLOSURE_VERSION,
              "notes": bank_restatement_notes(raw)}
    EARNINGS_SQUAD_CHECKPOINTS.put(archive_key, {
        "account_id": row["account_id"], "topic_id": row["topic_id"],
        "original_dossier": raw, "bank_restatement": record,
    })
    return record


def _current_squad_dossier(state_key: str, row: Mapping) -> EarningsDossier:
    raw = row["dossier"]
    if not needs_bank_restatement(raw["snapshot"]):
        return EarningsDossier.model_validate(raw)
    digest = raw["dossier_sha256"]
    saved = row.get("bank_restatement")
    if (isinstance(saved, Mapping) and saved.get("original_sha256") == digest
            and saved.get("rules_version") == BANK_DISCLOSURE_VERSION):
        return restated_dossier(raw, saved["notes"])
    def remember() -> dict:
        record = _archive_bank_dossier(row, raw)
        current = EARNINGS_SQUAD_STATES.get(state_key)
        if isinstance(current, Mapping) and (current.get("dossier") or {}).get("dossier_sha256") == digest:
            if current.get("bank_restatement") != record:
                EARNINGS_SQUAD_STATES.put(state_key, {**current, "bank_restatement": record})
        return record

    record = EARNINGS_SQUAD_STATES.with_advisory_lock(f"squad-state:{state_key}", remember)
    return restated_dossier(raw, record["notes"])


@app.get(
    "/v2/research/topics/{topic_id}/earnings-squad/dossier",
    response_model=EarningsSquadDossierResponse,
    include_in_schema=False,
)
def get_earnings_squad_dossier(
    topic_id: str,
    http_request: Request,
    revision: Literal["current", "original"] = "current",
    original_sha256: str | None = Query(default=None, pattern=r"^[0-9a-f]{64}$"),
) -> EarningsSquadDossierResponse:
    """Return locked ``EarningsDossier``, sequenced ``org_events``, and ``slot_routing_summary``."""
    account = _authenticated_account(http_request.headers.get("Authorization"))
    try:
        research_topics.get(account.account_id, topic_id)
    except TopicNotFound as error:
        raise ApiProblem(404, "not_found", "Research topic not found.") from error

    state_key = _squad_state_key(account.account_id, topic_id)
    row = EARNINGS_SQUAD_STATES.get(state_key)
    if not isinstance(row, Mapping):
        raise ApiProblem(404, "not_found", "No earnings squad run found for this topic.")

    dossier_raw = row.get("dossier")
    if original_sha256 is not None:
        key = _squad_checkpoint_key(account.account_id, topic_id, f"restatement_{original_sha256}")
        archive = EARNINGS_SQUAD_CHECKPOINTS.get(key)
        if not isinstance(archive, Mapping):
            raise ApiProblem(404, "not_found", "该研究更正版本不存在。")
        archived = archive["original_dossier"]
        if revision == "original" or not needs_bank_restatement(archived["snapshot"]):
            dossier = EarningsDossier.model_validate(archived)
        else:
            record = archive["bank_restatement"]
            notes = (record["notes"] if record.get("rules_version") == BANK_DISCLOSURE_VERSION
                     else bank_restatement_notes(archived))
            dossier = restated_dossier(archived, notes)
        return EarningsSquadDossierResponse(topic_id=topic_id, run_id=dossier.run_id, operation_id="",
                                           status="completed", dossier=dossier, ticker=dossier.symbol, cik=dossier.cik)
    dossier = None
    if isinstance(dossier_raw, Mapping):
        dossier = (EarningsDossier.model_validate(dossier_raw) if revision == "original"
                   else _current_squad_dossier(state_key, row))
    org_events = [OrgGraphEvent.model_validate(ev) for ev in row.get("org_events") or []]
    org_events.sort(key=lambda e: e.sequence)
    steering = [
        UserSteeringInstruction.model_validate(item)
        for item in row.get("steering_instructions") or []
        if isinstance(item, Mapping)
    ]
    return EarningsSquadDossierResponse(
        topic_id=topic_id,
        run_id=str(row.get("run_id") or ""),
        operation_id=str(row.get("operation_id") or ""),
        status=str(row.get("status") or "completed"),
        run_mode="earnings_squad",
        ticker=row.get("ticker") or (dossier.symbol if dossier else None),
        cik=row.get("cik") or (dossier.cik if dossier else None),
        dossier=dossier,
        org_events=org_events,
        slot_routing_summary=dict(row.get("slot_routing_summary") or {}),
        steering_instructions=steering,
        checkpoint_completed_stages=list(row.get("checkpoint_completed_stages") or []),
        error=row.get("error"),
        rejection_details=dict(row["rejection_details"]) if isinstance(row.get("rejection_details"), Mapping) else None,
    )


@app.post(
    "/v2/research/topics/{topic_id}/earnings-squad/deep-report",
    response_model=EarningsSquadDeepReportResponse,
    response_model_exclude_none=True,
    include_in_schema=False,
)
def generate_earnings_squad_deep_report(
    topic_id: str,
    http_request: Request,
    request: EarningsSquadDeepReportRequest = Body(default_factory=EarningsSquadDeepReportRequest),
) -> EarningsSquadDeepReportResponse:
    """Render and cache Deep Report from a locked ``EarningsDossier`` (0 retrieval tool calls)."""
    account = _authenticated_account(http_request.headers.get("Authorization"))
    try:
        topic = research_topics.get(account.account_id, topic_id)
    except TopicNotFound as error:
        raise ApiProblem(404, "not_found", "Research topic not found.") from error

    state_key = _squad_state_key(account.account_id, topic_id)
    row = EARNINGS_SQUAD_STATES.get(state_key)
    if not isinstance(row, Mapping):
        raise ApiProblem(404, "not_found", "No earnings squad run found for this topic.")
    dossier_raw = row.get("dossier")
    if not isinstance(dossier_raw, Mapping):
        raise ApiProblem(409, "lifecycle_conflict", "Locked EarningsDossier is not available yet.")
    if needs_bank_restatement(dossier_raw["snapshot"]):
        raise ApiProblem(409, "lifecycle_conflict", "这份银行研究已有披露更正。生成新的深度报告需使用已核验的估值资料。")
    dossier = EarningsDossier.model_validate(dossier_raw)
    if not dossier.locked:
        raise ApiProblem(409, "lifecycle_conflict", "EarningsDossier must be locked before rendering Deep Report.")

    if dossier.deep_report_markdown is not None and not request.force:
        return EarningsSquadDeepReportResponse(
            topic_id=topic_id,
            run_id=str(row.get("run_id") or dossier.run_id),
            dossier_id=dossier.dossier_id,
            dossier_sha256=dossier.dossier_sha256,
            cached=True,
            deep_report_tool_calls=dossier.slot_usage_summary.deep_report_tool_calls,
            deep_report_markdown=dossier.deep_report_markdown,
            dossier=dossier,
        )

    cp_store = _RepoSquadCheckpointStore(account_id=account.account_id, topic_id=topic_id, state_lock_key=state_key)
    run_id = str(row.get("run_id") or dossier.run_id)
    operation_id = str(row.get("operation_id") or f"sqop_{uuid4().hex[:12]}")

    def noop_sink(_ev: OrgGraphEvent) -> None:
        return None

    orch, _ = _resolve_earnings_squad_runtime(
        account=account,
        topic=topic,
        request=None,
        http_request=http_request,
        operation_id=operation_id,
        run_id=run_id,
        checkpoint_store=cp_store,
        org_sink=noop_sink,
    )
    try:
        updated_dossier = render_deep_report(
            dossier,
            model_runner=orch._model_runner,
            slot_bindings=orch.slot_bindings,
            force=request.force,
        )
    except SquadToolViolationError as error:
        raise ApiProblem(422, "invalid_request", str(error)) from error
    except SquadConfigurationError as error:
        raise ApiProblem(422, "invalid_request", str(error)) from error
    except SquadExecutionError as error:
        raise ApiProblem(422, "invalid_request", str(error)) from error

    def persist_deep_report() -> None:
        cur = EARNINGS_SQUAD_STATES.get(state_key)
        if not isinstance(cur, Mapping):
            return
        updated = dict(cur)
        updated["dossier"] = updated_dossier.model_dump(mode="json")
        if isinstance(updated.get("checkpoint"), Mapping):
            cp = dict(updated["checkpoint"])
            cp["dossier"] = updated["dossier"]
            updated["checkpoint"] = cp
        updated["updated_at"] = lifecycle_clock.now().isoformat()
        EARNINGS_SQUAD_STATES.put(state_key, updated)

    EARNINGS_SQUAD_STATES.with_advisory_lock(f"squad-state:{state_key}", persist_deep_report)
    assert updated_dossier.deep_report_markdown is not None
    return EarningsSquadDeepReportResponse(
        topic_id=topic_id,
        run_id=run_id,
        dossier_id=updated_dossier.dossier_id,
        dossier_sha256=updated_dossier.dossier_sha256,
        cached=False,
        deep_report_tool_calls=updated_dossier.slot_usage_summary.deep_report_tool_calls,
        deep_report_markdown=updated_dossier.deep_report_markdown,
        dossier=updated_dossier,
    )


@app.get(
    "/v2/research/topics/{topic_id}/earnings-squad/export",
    include_in_schema=False,
)
def export_earnings_squad_dossier(
    topic_id: str,
    http_request: Request,
    format: Literal["markdown", "csv", "xlsx"] = Query(default="markdown"),
    report_mode: MarkdownReportMode = Query(default="auto"),
) -> Response:
    """Export locked ``EarningsDossier`` as Markdown, CSV, or XLSX enforcing source export permissions."""
    account = _authenticated_account(http_request.headers.get("Authorization"))
    try:
        topic = research_topics.get(account.account_id, topic_id)
    except TopicNotFound as error:
        raise ApiProblem(404, "not_found", "Research topic not found.") from error

    state_key = _squad_state_key(account.account_id, topic_id)
    row = EARNINGS_SQUAD_STATES.get(state_key)
    if not isinstance(row, Mapping):
        raise ApiProblem(404, "not_found", "No earnings squad run found for this topic.")
    dossier_raw = row.get("dossier")
    if not isinstance(dossier_raw, Mapping):
        raise ApiProblem(409, "lifecycle_conflict", "Locked EarningsDossier is not available yet.")
    dossier = _current_squad_dossier(state_key, row)

    extra_perms: dict[str, dict[str, bool]] = {}
    cp_raw = row.get("checkpoint")
    if isinstance(cp_raw, Mapping) and isinstance(cp_raw.get("source_permissions"), Mapping):
        for sid, perms in cp_raw["source_permissions"].items():
            if isinstance(perms, Mapping):
                extra_perms[str(sid)] = {str(k): bool(v) for k, v in perms.items()}

    referenced_sids = {
        *(ref.source_id for ref in dossier.snapshot.prefetched_sources),
        *(cit.source_id for card in dossier.evidence_cards for cit in card.citations),
        *topic.request.source_ids,
        *topic.versions[-1].source_ids,
    }
    for sid in referenced_sids:
        try:
            src = research_sources.get(account.account_id, sid)
            extra_perms[sid] = {
                "store": src.permissions.store,
                "display": src.permissions.display,
                "model_input": src.permissions.model_input,
                "export": src.permissions.export,
            }
        except SourceNotFound:
            continue

    try:
        exported = export_earnings_dossier(
            dossier,
            fmt=format,
            report_mode=report_mode,
            extra_source_permissions=extra_perms,
        )
    except ExportUnavailableError as error:
        raise ApiProblem(409, "lifecycle_conflict", str(error)) from error

    return Response(
        content=exported.content_bytes,
        media_type=exported.media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{exported.filename}"',
            "Cache-Control": "no-store",
            "X-Dossier-Id": exported.dossier_id,
            "X-Export-Redacted": "false" if exported.exportable_unrestricted else "true",
        },
    )


@app.post(
    "/v2/research/topics/{topic_id}/earnings-squad/steer",
    status_code=202,
    response_model=EarningsSquadSteerResponse,
    response_model_exclude_none=True,
    include_in_schema=False,
)
def steer_earnings_squad(
    topic_id: str,
    request: EarningsSquadSteerRequest,
    http_request: Request,
) -> EarningsSquadSteerResponse:
    """Submit Lead-directed mid-run (or checkpoint-resume) user steering instruction."""
    account = _authenticated_account(http_request.headers.get("Authorization"))
    try:
        research_topics.get(account.account_id, topic_id)
    except TopicNotFound as error:
        raise ApiProblem(404, "not_found", "Research topic not found.") from error

    cleaned = request.text.strip()
    if not cleaned:
        raise ApiProblem(422, "invalid_request", "Steering instruction text must not be blank.")

    state_key = _squad_state_key(account.account_id, topic_id)
    row = EARNINGS_SQUAD_STATES.get(state_key)
    if not isinstance(row, Mapping):
        raise ApiProblem(404, "not_found", "No earnings squad run found for this topic.")

    with _ACTIVE_SQUAD_LOCK:
        active = _ACTIVE_SQUAD_RUNS.get((account.account_id, topic_id))
        active_orch: EarningsSquadOrchestrator | None = active.get("orchestrator") if active else None

    if active_orch is not None:
        instr = active_orch.submit_steering_instruction(cleaned)
        delivery_status: Literal["queued", "persisted_for_resume"] = "queued"
    else:
        prior_instrs = row.get("steering_instructions") or []
        max_seq = max((int(item.get("sequence") or 0) for item in prior_instrs if isinstance(item, Mapping)), default=0)
        cp_raw = row.get("checkpoint")
        if isinstance(cp_raw, Mapping) and isinstance(cp_raw.get("user_instructions"), list):
            max_seq = max(
                max_seq,
                max((int(item.get("sequence") or 0) for item in cp_raw["user_instructions"] if isinstance(item, Mapping)), default=0),
            )
        instr = UserSteeringInstruction(sequence=max_seq + 1, text=cleaned)
        delivery_status = "persisted_for_resume"

    instr_dump = instr.model_dump(mode="json")
    run_id = str(row.get("run_id") or "")
    operation_id = str(row.get("operation_id") or "")

    def append_steering() -> None:
        cur = EARNINGS_SQUAD_STATES.get(state_key)
        if not isinstance(cur, Mapping):
            return
        updated = dict(cur)
        items = list(updated.get("steering_instructions") or [])
        if not any(isinstance(i, Mapping) and i.get("sequence") == instr.sequence for i in items):
            items.append(instr_dump)
        updated["steering_instructions"] = items
        if isinstance(updated.get("checkpoint"), Mapping):
            cp = dict(updated["checkpoint"])
            cp_instrs = list(cp.get("user_instructions") or [])
            if not any(isinstance(i, Mapping) and i.get("sequence") == instr.sequence for i in cp_instrs):
                cp_instrs.append(instr_dump)
            cp["user_instructions"] = cp_instrs
            updated["checkpoint"] = cp
            cp_key = _squad_checkpoint_key(account.account_id, topic_id, str(cp.get("run_id") or run_id))
            existing_cp_row = EARNINGS_SQUAD_CHECKPOINTS.get(cp_key)
            if isinstance(existing_cp_row, Mapping):
                EARNINGS_SQUAD_CHECKPOINTS.put(cp_key, {**dict(existing_cp_row), "checkpoint": cp})
        updated["updated_at"] = lifecycle_clock.now().isoformat()
        EARNINGS_SQUAD_STATES.put(state_key, updated)

    EARNINGS_SQUAD_STATES.with_advisory_lock(f"squad-state:{state_key}", append_steering)
    return EarningsSquadSteerResponse(
        topic_id=topic_id,
        run_id=run_id,
        operation_id=operation_id,
        instruction=instr,
        status=delivery_status,
    )


@app.get(
    "/v2/research/topics/{topic_id}/earnings-squad/events",
    response_class=StreamingResponse,
    include_in_schema=False,
)
async def stream_earnings_squad_events(
    topic_id: str,
    http_request: Request,
    after: Annotated[int, Query(ge=0)] = 0,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
) -> StreamingResponse:
    """Stream structured ``org_graph_event`` SSE frames for the topic's active/latest squad run."""
    account = _authenticated_account(http_request.headers.get("Authorization"))
    try:
        research_topics.get(account.account_id, topic_id)
    except TopicNotFound as error:
        raise ApiProblem(404, "not_found", "Research topic not found.") from error

    cursor_after = parse_org_last_event_id(last_event_id)
    effective_after = max(after, cursor_after)
    state_key = _squad_state_key(account.account_id, topic_id)
    row = EARNINGS_SQUAD_STATES.get(state_key)
    if not isinstance(row, Mapping):
        raise ApiProblem(404, "not_found", "No earnings squad run found for this topic.")

    operation_id = str(row.get("operation_id") or "")
    sse_headers = {
        "Cache-Control": "no-cache, no-transform",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }

    def snapshot_events_after(seq_floor: int) -> tuple[str, str | None, list[dict[str, Any]]]:
        cur = EARNINGS_SQUAD_STATES.get(state_key) or row
        status_now = str(cur.get("status") or "completed")
        dossier_raw = cur.get("dossier")
        ver_id = dossier_raw.get("dossier_id") if isinstance(dossier_raw, Mapping) else None
        raw_list = cur.get("org_events") if isinstance(cur.get("org_events"), list) else []
        filtered = []
        for raw_ev in raw_list:
            try:
                norm = normalize_org_graph_event(raw_ev)
            except ValueError:
                continue
            if norm["sequence"] > seq_floor:
                filtered.append(norm)
        filtered.sort(key=lambda item: item["sequence"])
        return status_now, ver_id, filtered

    loop = asyncio.get_running_loop()
    subscriber = research_live_broker.subscribe(operation_id, account_id=account.account_id, loop=loop)
    try:
        status_init, ver_init, replay_init = snapshot_events_after(effective_after)
    except BaseException:
        research_live_broker.unsubscribe(subscriber)
        raise

    if status_init in {"completed", "failed", "cancelled"}:
        research_live_broker.unsubscribe(subscriber)

        async def terminal_stream():
            for ev_data in replay_init:
                yield format_org_graph_sse_frame(operation_id, ev_data)
            yield _sse_terminal_frame(operation_id, status_init, ver_init)

        return StreamingResponse(terminal_stream(), media_type="text/event-stream", headers=sse_headers)

    async def live_squad_stream():
        last_sent_seq = effective_after
        try:
            for ev_data in replay_init:
                last_sent_seq = max(last_sent_seq, ev_data["sequence"])
                yield format_org_graph_sse_frame(operation_id, ev_data)
            while True:
                status_check, ver_check, missed = snapshot_events_after(last_sent_seq)
                for ev_data in missed:
                    last_sent_seq = max(last_sent_seq, ev_data["sequence"])
                    yield format_org_graph_sse_frame(operation_id, ev_data)
                if status_check in {"completed", "failed", "cancelled"}:
                    yield _sse_terminal_frame(operation_id, status_check, ver_check)
                    return
                try:
                    frame = await asyncio.wait_for(
                        subscriber.queue.get(),
                        timeout=research_live_broker.heartbeat_seconds,
                    )
                except asyncio.TimeoutError:
                    if await http_request.is_disconnected():
                        return
                    yield ": heartbeat\n\n"
                    continue
                event_name = frame.get("event")
                data = frame.get("data") or {}
                if event_name == "org_graph_event":
                    seq_val = data.get("sequence")
                    if type(seq_val) is int:
                        if seq_val <= last_sent_seq:
                            continue
                        last_sent_seq = seq_val
                    yield format_sse_frame("org_graph_event", data, event_id=frame.get("id"))
                elif event_name == "run.terminal":
                    _, _, tail_missed = snapshot_events_after(last_sent_seq)
                    for ev_data in tail_missed:
                        last_sent_seq = max(last_sent_seq, ev_data["sequence"])
                        yield format_org_graph_sse_frame(operation_id, ev_data)
                    yield format_sse_frame("run.terminal", data, event_id=frame.get("id"))
                    return
                else:
                    yield format_sse_frame(str(event_name), data, event_id=frame.get("id"))
        finally:
            research_live_broker.unsubscribe(subscriber)

    return StreamingResponse(live_squad_stream(), media_type="text/event-stream", headers=sse_headers)


# --------------------------------------------------------------------------- V1 SEC Material Events & Bounded Analyst
class SecEventsScanApiRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    entity_id: str | None = Field(default=None, max_length=120)
    cik: str | None = Field(default=None, pattern=r"^\d{1,10}$")
    ticker: str | None = Field(default=None, max_length=32)
    categories: list[SecEventCategoryInput] | None = Field(default=None, max_length=4)
    lookback_days: int = Field(default=90, ge=1, le=730)
    as_of: date | None = None
    seen_accessions: dict[str, str | None] | list[str] | None = None
    include_suppressed: bool = False

    @model_validator(mode="after")
    def _validate_identity(self) -> "SecEventsScanApiRequest":
        if not (self.entity_id or self.cik or self.ticker):
            raise ValueError("Provide entity_id, cik, or ticker.")
        return self


class SecEventsAnalyzeApiRequest(SecEventsScanApiRequest):
    thesis_context: str | None = Field(default=None, max_length=4000)
    active_red_yellow_flags: list[dict[str, Any]] | None = None
    fold_amendments: bool = False
    slot_overrides: ModelSlotConfig | None = None
    max_model_calls: int | None = Field(default=None, ge=0)
    max_search_calls: int | None = Field(default=None, ge=0)
    max_total_tokens: int | None = Field(default=None, ge=1)
    max_elapsed_seconds: float | None = Field(default=None, ge=0)


class SecEventAnalysisOperationResponse(BaseModel):
    operation: Operation
    analysis: SecEventAnalysisResult | None = None
    error: dict[str, Any] | None = None


def set_sec_events_hook(hook: Any) -> None:
    """Install or clear an optional SEC events runtime hook on ``app.state``."""
    app.state.sec_events_hook = hook


def _read_sec_events_hook(
    *,
    account: LocalAccount,
    request: SecEventsScanApiRequest,
) -> dict[str, Any]:
    hook = getattr(app.state, "sec_events_hook", None)
    if hook is None:
        return {}
    if callable(hook):
        import inspect
        sig = inspect.signature(hook)
        candidate_kwargs = {"account": account, "request": request}
        if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()):
            res = hook(**candidate_kwargs)
        else:
            res = hook(**{k: v for k, v in candidate_kwargs.items() if k in sig.parameters})
        return dict(res) if isinstance(res, Mapping) else {}
    return dict(hook) if isinstance(hook, Mapping) else {}


def _sec_events_config_from_hook(hook_dict: Mapping[str, Any]) -> dict[str, Any]:
    hook_transport = hook_dict.get("transport")
    hook_stream = hook_dict.get("stream_transport")
    hook_sub = hook_dict.get("submissions_override")
    hook_facts = hook_dict.get("facts_override")
    injected_io = any(x is not None for x in (hook_transport, hook_stream, hook_sub, hook_facts))

    ua_raw = hook_dict.get("user_agent")
    if isinstance(ua_raw, str) and ua_raw.strip():
        try:
            sec_ua = validate_user_agent(ua_raw)
        except SecFailure as error:
            raise ApiProblem(
                503, "internal_error", error.message, retryable=False,
                details=[ErrorDetail(location="sec_edgar", message="sec_contact_unconfigured")],
            ) from error
    else:
        env_ua, env_ok = _configured_sec_user_agent()
        if env_ok and env_ua:
            sec_ua = env_ua
        elif injected_io or hook_dict.get("lazy_fetcher") is not None:
            sec_ua = "ForesightNine-Test/1.0 test@example.com"
        else:
            raise ApiProblem(
                503,
                "internal_error",
                "SEC EDGAR user agent is not configured.",
                retryable=False,
                details=[ErrorDetail(location="sec_edgar", message="sec_contact_unconfigured")],
            )

    limiter = hook_dict.get("limiter")
    if limiter is None:
        limiter = SecPacingLimiter() if injected_io else SecPacingLimiter.from_env()

    return {
        "user_agent": sec_ua,
        "transport": hook_transport,
        "stream_transport": hook_stream,
        "submissions_override": hook_sub,
        "facts_override": hook_facts,
        "limiter": limiter,
        "policy": hook_dict.get("policy"),
        "rules": hook_dict.get("rules"),
        "now_fn": hook_dict.get("now_fn") or lifecycle_clock.now,
        "l1_cache": hook_dict["l1_cache"] if "l1_cache" in hook_dict else SEC_EVENTS_L1_RAW,
        "l2_cache": hook_dict["l2_cache"] if "l2_cache" in hook_dict else SEC_EVENTS_L2_SEMANTIC,
        "company_identity_fn": hook_dict.get("company_identity_fn"),
    }


def _resolve_sec_events_cik(
    request: SecEventsScanApiRequest,
    cfg: Mapping[str, Any],
) -> tuple[str, str | None, str | None]:
    """Resolve ``(cik10, symbol, entity_id)`` from ``cik``, ``entity_id``, or ``ticker``."""
    raw_eid = (request.entity_id or "").strip() or None
    sym = (request.ticker or "").strip().upper() or None
    if not sym and raw_eid and ":" in raw_eid and not raw_eid.lower().startswith("cik:"):
        sym = raw_eid.split(":", 1)[1].strip().upper() or None

    raw_cik = (request.cik or "").strip() or None
    if raw_cik is None and raw_eid and raw_eid.lower().startswith("cik:"):
        raw_cik = raw_eid.split(":", 1)[1].strip() or None

    if raw_cik is not None:
        try:
            normalized = cik10(raw_cik)
        except Exception as error:
            raise ApiProblem(422, "invalid_request", f"Invalid CIK: {raw_cik!r}.") from error
        return normalized, sym, raw_eid or f"cik:{normalized}"

    if not sym:
        raise ApiProblem(422, "invalid_request", "Provide entity_id, cik, or ticker.")

    id_fn = cfg.get("company_identity_fn")
    if callable(id_fn):
        resolved = id_fn(sym)
        if not resolved:
            raise ApiProblem(404, "not_found", f"Could not resolve SEC CIK for ticker {sym!r}.")
        try:
            normalized = cik10(str(resolved))
        except Exception as error:
            raise ApiProblem(422, "invalid_request", f"Invalid resolved CIK for ticker {sym!r}.") from error
        return normalized, sym, raw_eid or f"cik:{normalized}"

    adapter = SecEdgarAdapter(
        user_agent=cfg["user_agent"],
        transport=cfg.get("transport"),
        policy=cfg.get("policy"),
        now_fn=cfg.get("now_fn") or lifecycle_clock.now,
    )
    res = adapter.company_identity(sym)
    if res.status == "rate_limited":
        raise ApiProblem(429, "rate_limited", "SEC EDGAR rate limit reached resolving ticker.", retryable=True)
    if res.status == "unavailable":
        raise ApiProblem(
            503, "internal_error", "SEC EDGAR ticker lookup is unavailable.",
            retryable=True,
            details=[ErrorDetail(location="sec_edgar", message="service_unavailable")],
        )
    if res.status not in ("ok", "partial") or not res.data:
        raise ApiProblem(404, "not_found", f"Could not resolve SEC CIK for ticker {sym!r}.")
    exact = next(
        (ref for ref in res.data if (getattr(ref, "symbol", None) or "").strip().upper() == sym),
        res.data[0],
    )
    found_cik = (getattr(exact, "identifiers", None) or {}).get("cik")
    if not found_cik:
        raise ApiProblem(404, "not_found", f"Could not resolve SEC CIK for ticker {sym!r}.")
    normalized = cik10(str(found_cik))
    return normalized, sym, raw_eid or getattr(exact, "entity_id", None) or f"cik:{normalized}"


def _filter_sec_events_bear_slot(slot_bindings: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Keep explicit ``deep_reasoner`` while allowing ``bear_reviewer`` only when independently configured."""
    if not isinstance(slot_bindings, Mapping):
        return None
    out: dict[str, Any] = {}
    if slot_bindings.get("deep_reasoner") is not None:
        out["deep_reasoner"] = slot_bindings["deep_reasoner"]
    bear = slot_bindings.get("bear_reviewer")
    if bear is not None and not getattr(bear, "fallback_used", True):
        out["bear_reviewer"] = bear
    return out or None


def _resolve_sec_events_runtime(
    *,
    account: LocalAccount,
    request: SecEventsAnalyzeApiRequest,
    http_request: Request,
    hook_dict: Mapping[str, Any],
    budget: ResearchExecutionBudget | None,
) -> tuple[Any, dict[str, Any] | None, Any]:
    """Resolve ``(model_runner, slot_bindings, resolved_slots)`` for Layer 2 bounded event analysis."""
    stored_slots = model_settings.model_slots(account.account_id)
    primary_profile = model_settings.primary_slot_profile(account.account_id)
    requested_slots = request.slot_overrides if request.slot_overrides is not None else stored_slots

    effective_resolved_slots = hook_dict.get("resolved_slots")
    effective_slot_bindings = hook_dict.get("slot_bindings")
    effective_primary_profile = hook_dict["primary_profile"] if "primary_profile" in hook_dict else primary_profile
    effective_slot_overrides = hook_dict["slot_overrides"] if "slot_overrides" in hook_dict else requested_slots

    model_runner = hook_dict.get("model_runner")
    if model_runner is None:
        primary_provider, is_personal = _model_provider_for_account(account, http_request, research=True)
        try:
            settings, config = model_settings.runtime_configuration(account.account_id)
        except ModelCredentialError as error:
            raise ApiProblem(error.status_code, error.code, error.message, retryable=error.status_code == 503) from error

        if not is_personal and effective_primary_profile is None:
            effective_primary_profile = _platform_primary_slot_profile(primary_provider)

        if effective_resolved_slots is None and effective_slot_bindings is None:
            if effective_primary_profile is not None:
                try:
                    effective_resolved_slots = resolve_model_slots(
                        effective_primary_profile,
                        effective_slot_overrides,
                        strict=True,
                    )
                except ModelSlotError as error:
                    raise ApiProblem(422, "invalid_request", str(error)) from error
            else:
                fallback_model = getattr(primary_provider, "name", None) or "platform_primary"
                try:
                    effective_slot_bindings = resolve_squad_slots(
                        primary_profile={"model": fallback_model, "native_tools": True},
                        slot_overrides=effective_slot_overrides,
                    )
                except SquadConfigurationError as error:
                    raise ApiProblem(422, "invalid_request", str(error)) from error

        slot_providers, slot_max_tokens = _build_slot_providers_and_caps(
            account_id=account.account_id,
            slot_names=("deep_reasoner", "bear_reviewer"),
            resolved_slots=effective_resolved_slots,
            settings=settings,
            config=config,
        )
        model_runner = _AccountSlotModelRunner(
            providers_by_slot=slot_providers,
            default_provider=_with_squad_provider_timeout_floor(primary_provider),
            cancel_event=hook_dict.get("cancel_event"),
            budget=budget,
            slot_max_output_tokens=slot_max_tokens,
            concurrency_gate=None if is_personal else _platform_llm_concurrency_gate(),
        )
    elif effective_resolved_slots is None and effective_slot_bindings is None and effective_slot_overrides is not None:
        try:
            effective_slot_bindings = resolve_squad_slots(
                primary_profile=effective_primary_profile or {"model": "platform_primary", "native_tools": True},
                slot_overrides=effective_slot_overrides,
            )
        except SquadConfigurationError as error:
            raise ApiProblem(422, "invalid_request", str(error)) from error

    filtered_bindings = (
        None
        if effective_resolved_slots is not None
        else _filter_sec_events_bear_slot(effective_slot_bindings)
    )
    return model_runner, filtered_bindings, effective_resolved_slots


def _handle_sec_pacing_error(error: SecPacingError) -> ApiProblem:
    import math
    reason = str(getattr(error, "reason", None) or "sec_error")
    detail = [ErrorDetail(location="sec_edgar", message=reason)]
    ra_sec: int | None = None
    if error.retry_after_seconds is not None:
        ra_sec = max(1, int(math.ceil(float(error.retry_after_seconds))))
    if reason == "provider_rate_limited":
        return ApiProblem(
            429, "rate_limited", error.message,
            retryable=True, retry_after=ra_sec, details=detail,
        )
    if reason in ("ticker_not_found", "not_found"):
        return ApiProblem(404, "not_found", error.message, retryable=False, details=detail)
    if reason in ("source_unavailable", "source_timeout", "deadline_exceeded", "sec_contact_unconfigured"):
        return ApiProblem(
            503, "internal_error", error.message,
            retryable=bool(error.retryable), retry_after=ra_sec, details=detail,
        )
    if reason in ("forbidden", "invalid_sec_url", "invalid_json", "invalid_submissions") or "denied" in reason or "policy" in reason:
        return ApiProblem(422, "invalid_request", error.message, retryable=False, details=detail)
    return ApiProblem(
        503 if error.retryable else 502,
        "internal_error",
        error.message,
        retryable=bool(error.retryable),
        retry_after=ra_sec,
        details=detail,
    )


@app.post(
    "/v2/research/sec-events/scan",
    response_model=SecEventScanResult,
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
    include_in_schema=False,
)
def scan_sec_events_endpoint(
    http_request: Request,
    request: SecEventsScanApiRequest,
) -> SecEventScanResult:
    """Run deterministic Layer 1 SEC material events scan (0 LLM)."""
    account = _authenticated_account(http_request.headers.get("Authorization"))
    try:
        mapped_cats: list[EventCategory] | None = normalize_sec_event_categories(request.categories)
    except ValueError as error:
        raise ApiProblem(422, "invalid_request", str(error)) from error

    hook_dict = _read_sec_events_hook(account=account, request=request)
    cfg = _sec_events_config_from_hook(hook_dict)
    cik_val, sym_val, entity_val = _resolve_sec_events_cik(request, cfg)
    try:
        scan_result, _texts = scan_sec_material_events(
            cik_val,
            user_agent=cfg["user_agent"],
            as_of=request.as_of,
            lookback_days=request.lookback_days,
            categories=mapped_cats,
            seen_accessions=request.seen_accessions,
            l1_cache=cfg["l1_cache"],
            rules=cfg["rules"],
            transport=cfg["transport"],
            stream_transport=cfg["stream_transport"],
            limiter=cfg["limiter"],
            policy=cfg["policy"],
            now_fn=cfg["now_fn"],
            cancel_event=hook_dict.get("cancel_event"),
            symbol=sym_val,
            entity_id=entity_val,
            submissions_override=cfg["submissions_override"],
            facts_override=cfg["facts_override"],
        )
    except SecPacingError as error:
        raise _handle_sec_pacing_error(error) from error

    if not request.include_suppressed and scan_result.suppressed_events:
        return scan_result.model_copy(update={"suppressed_events": []})
    return scan_result


_SEC_EVENTS_ANALYZE_OP_ENDPOINT = "/v1/research/sec-events/analyze"


@app.post(
    "/v2/research/sec-events/analyze",
    response_model=OperationResponse,
    response_model_exclude_none=True,
    status_code=202,
    responses=ERROR_RESPONSES,
    include_in_schema=False,
)
def analyze_sec_events_endpoint(
    http_request: Request,
    response: Response,
    idempotency_key: IdempotencyKey,
    request: SecEventsAnalyzeApiRequest,
) -> OperationResponse:
    """Start Layer 1 + Layer 2 Bounded Event Agent analysis as a 202 async operation."""
    account = _authenticated_account(http_request.headers.get("Authorization"))
    owner_subject = f"account:{account.account_id}"
    req_payload = request.model_dump(mode="json", exclude_unset=True)
    existing = operations.replay_async(
        endpoint=_SEC_EVENTS_ANALYZE_OP_ENDPOINT,
        idempotency_key=idempotency_key,
        owner_subject=owner_subject,
        request_payload=req_payload,
    )
    if existing is not None:
        _mark_replay(response, True)
        return existing

    try:
        mapped_cats: list[EventCategory] | None = normalize_sec_event_categories(request.categories)
    except ValueError as error:
        raise ApiProblem(422, "invalid_request", str(error)) from error

    hook_dict = _read_sec_events_hook(account=account, request=request)
    cfg = _sec_events_config_from_hook(hook_dict)
    cik_val, sym_val, entity_val = _resolve_sec_events_cik(request, cfg)

    effective_budget = hook_dict.get("budget")
    if effective_budget is None and any(
        v is not None
        for v in (
            request.max_model_calls,
            request.max_search_calls,
            request.max_total_tokens,
            request.max_elapsed_seconds,
        )
    ):
        deadline_ts = (
            monotonic() + request.max_elapsed_seconds
            if request.max_elapsed_seconds is not None
            else float("inf")
        )
        effective_budget = ResearchExecutionBudget(
            request.max_model_calls,
            request.max_search_calls,
            request.max_total_tokens,
            deadline_ts,
        )

    model_runner, filtered_bindings, effective_resolved_slots = _resolve_sec_events_runtime(
        account=account,
        request=request,
        http_request=http_request,
        hook_dict=hook_dict,
        budget=effective_budget,
    )

    staged_analyses: dict[str, SecEventAnalysisResult] = {}

    def build_sec_events_operation(operation_id: str) -> tuple[BaseModel, str]:
        op_cancel = operations.cancel_event(operation_id)
        hook_cancel = hook_dict.get("cancel_event")

        class _CombinedCancel:
            def is_set(self) -> bool:
                return bool(op_cancel.is_set() or (hook_cancel is not None and hook_cancel.is_set()))

            def wait(self, timeout: float | None = None) -> bool:
                return bool(op_cancel.wait(timeout))

        cancel_sig: Any = _CombinedCancel() if hook_cancel is not None else op_cancel
        if cancel_sig.is_set():
            raise ProviderFailure("provider_cancelled", "SEC events analysis operation was cancelled.", retryable=False)

        if callable(getattr(model_runner, "bind_runtime", None)):
            model_runner.bind_runtime(cancel_event=cancel_sig, budget=effective_budget)

        op_deadline = (
            effective_budget.deadline
            if effective_budget is not None and math.isfinite(effective_budget.deadline)
            else None
        )
        try:
            scan_result, source_texts = scan_sec_material_events(
                cik_val,
                user_agent=cfg["user_agent"],
                as_of=request.as_of,
                lookback_days=request.lookback_days,
                categories=mapped_cats,
                seen_accessions=request.seen_accessions,
                l1_cache=cfg["l1_cache"],
                rules=cfg["rules"],
                transport=cfg["transport"],
                stream_transport=cfg["stream_transport"],
                limiter=cfg["limiter"],
                policy=cfg["policy"],
                now_fn=cfg["now_fn"],
                deadline=op_deadline,
                cancel_event=cancel_sig,
                symbol=sym_val,
                entity_id=entity_val,
                submissions_override=cfg["submissions_override"],
                facts_override=cfg["facts_override"],
            )
        except SecPacingError as error:
            raise _handle_sec_pacing_error(error) from error

        if cancel_sig.is_set():
            raise ProviderFailure("provider_cancelled", "SEC events analysis operation was cancelled.", retryable=False)

        hook_lazy_fetcher = hook_dict.get("lazy_fetcher")
        if callable(hook_lazy_fetcher):
            lazy_fetcher = hook_lazy_fetcher
        else:
            def _fetch_lazy(ref: LazyAttachmentRef) -> str:
                content = fetch_lazy_attachment(
                    ref,
                    user_agent=cfg["user_agent"],
                    limiter=cfg["limiter"],
                    policy=cfg["policy"],
                    transport=cfg["transport"],
                    stream_transport=cfg["stream_transport"],
                    cancel_event=cancel_sig,
                    deadline=op_deadline,
                )
                return content.text

            lazy_fetcher = _fetch_lazy

        analysis = analyze_sec_events(
            scan_result=scan_result,
            source_texts=source_texts,
            runner=model_runner,
            slot_bindings=filtered_bindings,
            resolved_slots=effective_resolved_slots,
            lazy_fetcher=lazy_fetcher,
            l2_cache=cfg["l2_cache"],
            rules=cfg["rules"],
            active_red_yellow_flags=request.active_red_yellow_flags,
            thesis_context=request.thesis_context,
            budget=effective_budget,
            cancel_event=cancel_sig,
            fold_amendments=request.fold_amendments,
        )
        if cancel_sig.is_set():
            raise ProviderFailure("provider_cancelled", "SEC events analysis operation was cancelled.", retryable=False)

        if not request.include_suppressed and analysis.suppressed_events:
            analysis = analysis.model_copy(update={"suppressed_events": []})
        staged_analyses[operation_id] = analysis
        return analysis, f"sec_events_analysis:{operation_id}"

    def commit_sec_events_operation(operation_id: str, result: BaseModel) -> None:
        final_analysis = staged_analyses.pop(operation_id, None) or result
        assert isinstance(final_analysis, SecEventAnalysisResult)
        SEC_EVENTS_ANALYSIS_RESULTS.put(operation_id, final_analysis)

    def rollback_sec_events_operation(operation_id: str, _result: BaseModel) -> None:
        staged_analyses.pop(operation_id, None)
        SEC_EVENTS_ANALYSIS_RESULTS.delete(operation_id)

    op_resp, replayed = operations.submit_async(
        endpoint=_SEC_EVENTS_ANALYZE_OP_ENDPOINT,
        idempotency_key=idempotency_key,
        owner_subject=owner_subject,
        request_payload=req_payload,
        result_field="research",
        build_result=build_sec_events_operation,
        commit_result=commit_sec_events_operation,
        rollback_result=rollback_sec_events_operation,
    )
    _mark_replay(response, replayed)
    return op_resp


@app.get(
    "/v2/research/sec-events/analyze/{operation_id}",
    response_model=SecEventAnalysisOperationResponse,
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
    include_in_schema=False,
)
def get_sec_events_analysis(
    operation_id: str,
    http_request: Request,
) -> SecEventAnalysisOperationResponse:
    """Poll status and retrieve ``SecEventAnalysisResult`` for an async SEC events analysis operation."""
    _authenticated_account(http_request.headers.get("Authorization"))
    _require_operation_owner(http_request, operation_id)
    operation = operations._cache_operation(operation_id)
    if operation.endpoint != _SEC_EVENTS_ANALYZE_OP_ENDPOINT:
        raise ApiProblem(404, "not_found", "SEC events analysis operation not found.")
    analysis: SecEventAnalysisResult | None = None
    error_payload: dict[str, Any] | None = None
    if operation.status == "completed":
        analysis = SEC_EVENTS_ANALYSIS_RESULTS.get(operation_id)
        if analysis is None:
            raise ApiProblem(
                409,
                "lifecycle_conflict",
                "SEC events analysis result is unavailable for this completed operation.",
            )
    elif operation.status == "failed":
        for ev in reversed(operations.store.get_events(operation_id)):
            if ev.get("event") == "operation.error" and isinstance(ev.get("error"), Mapping):
                error_payload = dict(ev["error"])
                break
    return SecEventAnalysisOperationResponse(operation=operation, analysis=analysis, error=error_payload)


# --------------------------------------------------------------------------- Direction B: Thesis Ledger, Radar & Change Inbox

class ThesisLedgerConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=0)
    request_id: str = Field(min_length=1, max_length=120)

    claims: list[ThesisClaim] = Field(min_length=1)
    symbol: str | None = None
    cik: str | None = None
    company_name: str | None = None
    decision_summary: str | None = None


class WatchSubscriptionCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cik: str | None = None
    symbol: str | None = None
    company_name: str | None = None
    topic_id: str | None = None
    watched_channels: list[WatchChannel] = Field(
        default_factory=lambda: ["v1_events", "earnings_delta", "governance_audit", "call_commitment_verify"]
    )
    lookback_days: int = Field(default=30, ge=1, le=365)
    check_interval_minutes: int = Field(default=60, ge=5, le=1440)
    enabled: bool = True


class WatchSubscriptionPatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool | None = None
    topic_id: str | None = None
    watched_channels: list[WatchChannel] | None = None
    lookback_days: int | None = Field(default=None, ge=1, le=365)
    check_interval_minutes: int | None = Field(default=None, ge=5, le=1440)


class RadarCheckNowRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subscription_ids: list[str] | None = None
    as_of: date | None = None


class RadarSweepOperationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    operation: Operation
    sweep: RadarSweepSummary | None = None
    error: dict[str, Any] | None = None


class ChangeInboxItemView(ChangeInboxItem):
    topic_question: str | None = None
    pending_proposal_count: int | None = Field(default=None, ge=0)
    expected_version: int | None = Field(default=None, ge=0)


def _inbox_item_view(
    item: ChangeInboxItem, snapshot: ContinuousResearchSnapshot | None, *,
    pending_rows: list[dict[str, Any]] | None = None, ledger_versions: dict[str, int] | None = None,
) -> ChangeInboxItemView:
    pending = None
    if (item.topic_id and item.snapshot_id and snapshot and not snapshot.is_simulated
            and snapshot.account_id == item.account_id and snapshot.topic_id == item.topic_id
            and snapshot.snapshot_id == item.snapshot_id):
        claims = set(item.linked_claim_ids)
        revisions = {revision.snapshot_id for revision in item.prior_revisions}
        if pending_rows is None:
            pending_rows = _topic_pending_proposals(item.account_id, item.topic_id)
        pending = sum(1 for p in pending_rows
                      if (p["snapshot_id"] == item.snapshot_id and p["target_claim_id"] in claims)
                      or (p["snapshot_id"] in revisions and
                          (p["target_claim_id"] in claims or p["symbol"].upper() == (item.symbol or "").upper())))
    if ledger_versions is None:
        ledger = _latest_confirmed_ledger(item.account_id, item.topic_id)
        version = ledger.version if ledger else 0
    else:
        version = ledger_versions.get(item.topic_id or "", 0)
    return ChangeInboxItemView(**item.model_dump(), pending_proposal_count=pending,
                               expected_version=version if item.topic_id else None,
                               topic_question=snapshot.question if pending is not None else None)


class ChangeInboxListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ChangeInboxItemView] = Field(default_factory=list)
    unread_count: int = 0
    total_count: int = 0
    pending_decision_count: int = 0


class ChangeInboxDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: InboxDecisionAction
    expected_snapshot_id: str | None = Field(default=None, min_length=1, max_length=120)
    user_note: str | None = Field(default=None, max_length=1500)
    edited_claims: list[ThesisClaim] | None = None
    expected_version: int | None = Field(default=None, ge=0)
    expected_item_updated_at: datetime | None = None
    request_id: str | None = Field(default=None, min_length=1, max_length=120)


class ChangeInboxDecisionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item: ChangeInboxItemView
    new_ledger: ThesisLedger | None = None


def _account_ledgers_for_topic(account_id: str, topic_id: str) -> list[ThesisLedger]:
    found: list[ThesisLedger] = []
    for _k, val in account_items(THESIS_LEDGERS, account_id):
        if isinstance(val, ThesisLedger) and val.account_id == account_id and val.topic_id == topic_id:
            found.append(val)
    found.sort(key=lambda lg: (lg.version, lg.created_at))
    return found


def _latest_confirmed_ledger(account_id: str, topic_id: str | None) -> ThesisLedger | None:
    if not topic_id:
        return None
    confirmed = [lg for lg in _account_ledgers_for_topic(account_id, topic_id) if lg.review_status == "confirmed"]
    return confirmed[-1] if confirmed else None


def _latest_locked_dossier_for_topic(account_id: str, topic_id: str) -> Any | None:
    state_key = _squad_state_key(account_id, topic_id)
    direct = EARNINGS_SQUAD_STATES.get(state_key)
    if isinstance(direct, Mapping) and isinstance(direct.get("dossier"), Mapping):
        if needs_bank_restatement(direct["dossier"].get("snapshot") or {}):
            return _current_squad_dossier(state_key, direct).model_dump(mode="json")
        return direct.get("dossier")
    latest: Any | None = None
    latest_ts = ""
    for _k, raw in account_items(EARNINGS_SQUAD_STATES, account_id):
        if not isinstance(raw, Mapping):
            continue
        if raw.get("account_id") != account_id or raw.get("topic_id") != topic_id:
            continue
        dossier = raw.get("dossier")
        if isinstance(dossier, Mapping):
            ts = str(dossier.get("created_at") or raw.get("updated_at") or "")
            if latest is None or ts >= latest_ts:
                latest = (_current_squad_dossier(_k, raw).model_dump(mode="json")
                          if needs_bank_restatement(dossier.get("snapshot") or {}) else dossier)
                latest_ts = ts
    return latest


def _account_subscriptions(account_id: str) -> list[FilingWatchSubscription]:
    subs = [
        val
        for _k, val in account_items(WATCH_SUBSCRIPTIONS, account_id)
        if isinstance(val, FilingWatchSubscription) and val.account_id == account_id
    ]
    subs.sort(key=lambda s: (s.symbol or s.cik, s.created_at))
    return subs


def _radar_external_fetch_authorized(sub: FilingWatchSubscription) -> bool:
    """A shared subscription cannot turn a cache-only topic into network authority."""
    if not sub.enabled or sub.manually_disabled:
        return False
    if sub.explicit_watch or sub.portfolio_watch:
        return True
    for topic_id in set(sub.topic_ids) | ({sub.topic_id} if sub.topic_id else set()):
        try:
            snapshot = _resolve_parent_continuous_snapshot(sub.account_id, topic_id, None)
        except ApiProblem:
            continue
        meta = CONTINUOUS_RESEARCH_EVENTS.get(_topic_check_key(sub.account_id, topic_id)) or {}
        if (meta.get("tracking_status", snapshot.tracking_status) == "tracked"
                and _topic_radar_authorized(snapshot)):
            return True
    return False


def _topic_radar_authorized(snapshot: ContinuousResearchSnapshot) -> bool:
    controls = snapshot.task.controls if snapshot.task else None
    bounded_model = bool(controls and (controls.max_model_calls is not None
        or controls.max_total_tokens is not None or controls.max_input_tokens_per_call is not None))
    return _continuous_fetch_allowed(snapshot) and not (snapshot.task and snapshot.task.cache_only) and not bounded_model


def _require_radar_external_fetch(sub: FilingWatchSubscription) -> None:
    current = WATCH_SUBSCRIPTIONS.get(sub.subscription_id)
    if not isinstance(current, FilingWatchSubscription) or not _radar_external_fetch_authorized(current):
        raise PermissionError("radar fetch no longer authorized")


def _save_radar_check_subscription(result: FilingWatchSubscription) -> None:
    """A completed check may update its observations, never its stale tracking choices."""
    def save() -> None:
        current = WATCH_SUBSCRIPTIONS.get(result.subscription_id)
        if not isinstance(current, FilingWatchSubscription) or current.account_id != result.account_id or not current.enabled:
            return
        fields = ("seen_accessions", "failed_accessions", "last_checked_at", "next_check_at",
                  "last_signal_at", "health_status", "last_error", "source_checks")
        observations = {key: getattr(result, key) for key in fields}
        if current.check_interval_minutes < result.check_interval_minutes:
            observations["next_check_at"] = current.next_check_at
        WATCH_SUBSCRIPTIONS.put(current.subscription_id, current.model_copy(update=observations))
    CONTINUOUS_RESEARCH_EVENTS.with_advisory_lock(f"tracking:{result.account_id}", save)


def _account_inbox_items(account_id: str) -> list[ChangeInboxItem]:
    items = [
        val
        for _k, val in account_items(CHANGE_INBOX_ITEMS, account_id)
        if isinstance(val, ChangeInboxItem) and val.account_id == account_id
    ]
    items.sort(key=lambda it: (it.updated_at, it.created_at), reverse=True)
    return items


@app.get(
    "/v2/research/topics/{topic_id}/thesis-ledger",
    response_model=ThesisLedgerHistoryView,
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
)
def get_topic_thesis_ledger(topic_id: str, http_request: Request) -> ThesisLedgerHistoryView:
    account = _authenticated_account(http_request.headers.get("Authorization"))
    all_ledgers = _account_ledgers_for_topic(account.account_id, topic_id)
    confirmed = [lg for lg in all_ledgers if lg.review_status == "confirmed"]
    drafts = [lg for lg in all_ledgers if lg.review_status == "draft"]
    latest_conf = confirmed[-1] if confirmed else None
    pending_draft = drafts[-1] if drafts else None
    latest_diff = diff_thesis_ledgers(confirmed[-2], confirmed[-1]) if len(confirmed) >= 2 else None
    return ThesisLedgerHistoryView(
        topic_id=topic_id,
        latest_confirmed=latest_conf,
        pending_draft=pending_draft,
        versions=confirmed,
        latest_diff=latest_diff,
        pending_proposals=_topic_pending_proposals(account.account_id, topic_id),
    )


@app.post(
    "/v2/research/topics/{topic_id}/thesis-ledger/draft",
    response_model=ThesisLedger,
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
)
def generate_topic_thesis_ledger_draft(topic_id: str, http_request: Request) -> ThesisLedger:
    account = _authenticated_account(http_request.headers.get("Authorization"))
    latest_conf = _latest_confirmed_ledger(account.account_id, topic_id)
    existing_ver = latest_conf.version if latest_conf is not None else 0
    current = next((s for s in reversed(_topic_continuous_snapshots(account.account_id, topic_id))
                    if not s.is_simulated), None)
    if current is not None:
        draft = build_thesis_draft_from_continuous_snapshot(
            account_id=account.account_id, topic_id=topic_id, snapshot=current, existing_version=existing_ver,
        )
    elif (dossier := _latest_locked_dossier_for_topic(account.account_id, topic_id)) is not None:
        draft = build_thesis_draft_from_dossier(
            account_id=account.account_id, topic_id=topic_id, dossier=dossier, existing_version=existing_ver,
        )
    else:
        try:
            topic = research_topics.get(account.account_id, topic_id)
        except TopicNotFound as error:
            raise ApiProblem(404, "not_found", "Research topic not found.") from error
        head_claims = getattr(topic.versions[-1].content, "claims", None) or [] if topic.versions else []
        has_q = bool((topic.request.question or "").strip())
        if not head_claims and not has_q:
            raise ApiProblem(404, "not_found", "No dossier, continuous snapshot, or verified topic claim found.")
        draft = build_thesis_draft_from_topic(
            account_id=account.account_id,
            topic_id=topic_id,
            topic=topic,
            existing_version=existing_ver,
        )
    THESIS_LEDGERS.put(f"{account.account_id}:{topic_id}:draft", draft)
    return draft


@app.post(
    "/v2/research/topics/{topic_id}/thesis-ledger/confirm",
    response_model=ThesisLedger,
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
)
def confirm_topic_thesis_ledger(
    topic_id: str,
    http_request: Request,
    request: ThesisLedgerConfirmRequest,
) -> ThesisLedger:
    account = _authenticated_account(http_request.headers.get("Authorization"))
    def confirm() -> ThesisLedger:
        prev_conf = _latest_confirmed_ledger(account.account_id, topic_id)
        receipt_key = f"decision_receipt:{account.account_id}:{topic_id}:{request.request_id}"
        digest = sha256(request.model_dump_json(exclude_unset=True).encode()).hexdigest()
        receipt = CONTINUOUS_RESEARCH_EVENTS.get(receipt_key)
        if receipt:
            if receipt.get("digest") != digest or receipt.get("kind") != "ledger_confirm":
                raise ApiProblem(409, "lifecycle_conflict", "Request ID was already used for a different decision.")
            result = THESIS_LEDGERS.get(receipt["ledger_key"])
            if isinstance(result, ThesisLedger):
                return result
            raise ApiProblem(409, "lifecycle_conflict", "Decision receipt has no ledger result.")
        if request.expected_version != (prev_conf.version if prev_conf else 0):
            raise ApiProblem(409, "lifecycle_conflict", "The ledger changed since editing began; refresh and compare versions.")
        draft_key = f"{account.account_id}:{topic_id}:draft"
        base_draft = THESIS_LEDGERS.get(draft_key)
        confirmed = confirm_thesis_ledger_version(
            account_id=account.account_id,
            topic_id=topic_id,
            claims=request.claims,
            previous_confirmed=prev_conf,
            base_draft=base_draft if isinstance(base_draft, ThesisLedger) else None,
            symbol=request.symbol,
            cik=request.cik,
            company_name=request.company_name,
            decision_summary=request.decision_summary,
        )
        ledger_key = f"{account.account_id}:{topic_id}:v{confirmed.version}"
        THESIS_LEDGERS.put(ledger_key, confirmed)
        CONTINUOUS_RESEARCH_EVENTS.put(receipt_key, {"account_id": account.account_id, "topic_id": topic_id, "kind": "ledger_confirm", "digest": digest, "ledger_key": ledger_key,
            "expected_version": request.expected_version, "decided_at": lifecycle_clock.now().isoformat()})
        if base_draft is not None:
            THESIS_LEDGERS.delete(draft_key)
        return confirmed

    return CONTINUOUS_RESEARCH_EVENTS.with_advisory_lock(f"continuous:{account.account_id}:{topic_id}", confirm)


@app.get(
    "/v2/research/radar/subscriptions",
    response_model=list[FilingWatchSubscription],
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
)
def list_radar_subscriptions(http_request: Request) -> list[FilingWatchSubscription]:
    account = _authenticated_account(http_request.headers.get("Authorization"))
    return _account_subscriptions(account.account_id)


@app.post(
    "/v2/research/radar/subscriptions",
    response_model=FilingWatchSubscription,
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
)
def create_radar_subscription(
    http_request: Request,
    request: WatchSubscriptionCreateRequest,
) -> FilingWatchSubscription:
    account = _authenticated_account(http_request.headers.get("Authorization"))
    def mutate() -> FilingWatchSubscription:
        if not (request.cik or request.symbol):
            raise ApiProblem(422, "invalid_request", "Either cik or symbol is required to create a radar subscription.")
        if request.cik and request.cik.strip():
            try:
                cik_val = f"{int(request.cik.strip()):010d}"
            except ValueError as err:
                raise ApiProblem(422, "invalid_request", f"Invalid CIK: {request.cik}") from err
            sym_val = request.symbol.strip().upper() if request.symbol and request.symbol.strip() else None
        else:
            cfg = _sec_events_config_from_hook({})
            scan_proxy = SecEventsScanApiRequest(cik=request.cik, symbol=request.symbol)
            cik_val, sym_val, _ent = _resolve_sec_events_cik(scan_proxy, cfg)
        # Upsert if subscription for same (account_id, cik) already exists
        for existing in _account_subscriptions(account.account_id):
            if existing.cik == cik_val:
                merged_topics = list(
                    dict.fromkeys(
                        [
                            *(existing.topic_ids or []),
                            *([existing.topic_id] if existing.topic_id else []),
                            *([request.topic_id] if request.topic_id else []),
                        ]
                    )
                )
                updated = existing.model_copy(
                    update={
                        "symbol": sym_val or existing.symbol,
                        "company_name": request.company_name or existing.company_name,
                        "topic_id": existing.topic_id or request.topic_id,
                        "topic_ids": merged_topics,
                        "watched_channels": list(request.watched_channels),
                        "explicit_requirement": {"lookback_days": request.lookback_days, "check_interval_minutes": request.check_interval_minutes},
                        "enabled": request.enabled,
                        "updated_at": datetime.now(timezone.utc),
                    }
                )
                updated = update_tracking_reasons(updated, explicit_watch=request.enabled, manually_disabled=not request.enabled)
                WATCH_SUBSCRIPTIONS.put(updated.subscription_id, updated)
                return updated
        sub = FilingWatchSubscription(
            account_id=account.account_id,
            topic_id=request.topic_id,
            topic_ids=[request.topic_id] if request.topic_id else [],
            cik=cik_val,
            symbol=sym_val,
            company_name=request.company_name,
            enabled=request.enabled,
            watched_channels=list(request.watched_channels),
            lookback_days=request.lookback_days,
            check_interval_minutes=request.check_interval_minutes,
            explicit_requirement={"lookback_days": request.lookback_days, "check_interval_minutes": request.check_interval_minutes},
        )
        sub = update_tracking_reasons(sub, explicit_watch=request.enabled, manually_disabled=not request.enabled)
        WATCH_SUBSCRIPTIONS.put(sub.subscription_id, sub)
        return sub

    return CONTINUOUS_RESEARCH_EVENTS.with_advisory_lock(f"tracking:{account.account_id}", mutate)


@app.patch(
    "/v2/research/radar/subscriptions/{subscription_id}",
    response_model=FilingWatchSubscription,
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
)
def patch_radar_subscription(
    subscription_id: str,
    http_request: Request,
    request: WatchSubscriptionPatchRequest,
) -> FilingWatchSubscription:
    account = _authenticated_account(http_request.headers.get("Authorization"))
    def mutate() -> FilingWatchSubscription:
        sub = WATCH_SUBSCRIPTIONS.get(subscription_id)
        if not isinstance(sub, FilingWatchSubscription) or sub.account_id != account.account_id:
            raise ApiProblem(404, "not_found", "Radar subscription not found.")
        updates: dict[str, Any] = {"updated_at": datetime.now(timezone.utc)}
        if request.enabled is not None:
            updates["enabled"] = request.enabled
        if request.topic_id is not None:
            updates["topic_id"] = request.topic_id
        if request.watched_channels is not None:
            updates["watched_channels"] = list(request.watched_channels)
        explicit_requirement = dict(sub.explicit_requirement or {"lookback_days": sub.lookback_days,
            "check_interval_minutes": sub.check_interval_minutes})
        if request.lookback_days is not None:
            explicit_requirement["lookback_days"] = request.lookback_days
        if request.check_interval_minutes is not None:
            explicit_requirement["check_interval_minutes"] = request.check_interval_minutes
        updates["explicit_requirement"] = explicit_requirement
        updated = sub.model_copy(update=updates)
        updated = update_tracking_reasons(updated, explicit_watch=request.enabled,
            manually_disabled=not request.enabled if request.enabled is not None else None)
        WATCH_SUBSCRIPTIONS.put(updated.subscription_id, updated)
        return updated

    return CONTINUOUS_RESEARCH_EVENTS.with_advisory_lock(f"tracking:{account.account_id}", mutate)


@app.delete(
    "/v2/research/radar/subscriptions/{subscription_id}",
    status_code=204,
    responses=ERROR_RESPONSES,
)
def delete_radar_subscription(subscription_id: str, http_request: Request) -> Response:
    account = _authenticated_account(http_request.headers.get("Authorization"))
    def mutate() -> Response:
        sub = WATCH_SUBSCRIPTIONS.get(subscription_id)
        if not isinstance(sub, FilingWatchSubscription) or sub.account_id != account.account_id:
            raise ApiProblem(404, "not_found", "Radar subscription not found.")
        WATCH_SUBSCRIPTIONS.put(subscription_id, update_tracking_reasons(sub, explicit_watch=False, manually_disabled=True))
        return Response(status_code=204)

    return CONTINUOUS_RESEARCH_EVENTS.with_advisory_lock(f"tracking:{account.account_id}", mutate)


def _subscription_coverage_view(sub: FilingWatchSubscription) -> FilingWatchSubscription:
    """Show unresolved research checks alongside the event scan, without writing either over the other."""
    if not sub.enabled:
        return sub
    core: dict[str, SourceCheck] = {}
    for tid in set(sub.topic_ids) | ({sub.topic_id} if sub.topic_id else set()):
        meta = CONTINUOUS_RESEARCH_EVENTS.get(_topic_check_key(sub.account_id, tid)) or {}
        if meta.get("tracking_status") != "tracked":
            continue
        for raw in meta.get("source_checks", []):
            if raw.get("symbol") != sub.symbol:
                continue
            check = SourceCheck.model_validate(raw)
            prior = core.get(check.kind)
            # A successful check in a different topic must not mask a remaining gap.
            if prior and (prior.status != "ok", _continuous_input_time(prior.checked_at)) >= (
                    check.status != "ok", _continuous_input_time(check.checked_at)):
                continue
            if check.status != "ok" and sub.next_check_at:
                check = check.model_copy(update={"next_retry_at": sub.next_check_at.isoformat()})
            core[check.kind] = check
    if not core:
        return sub
    updates: dict[str, Any] = {"source_checks": [*core.values(), *sub.source_checks]}
    if sub.health_status == "healthy" and any(c.status != "ok" for c in core.values()):
        updates["health_status"] = "degraded"
    return sub.model_copy(update=updates)


@app.get(
    "/v2/research/radar/health",
    response_model=RadarHealthSummary,
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
)
def get_radar_health(http_request: Request) -> RadarHealthSummary:
    account = _authenticated_account(http_request.headers.get("Authorization"))
    summary = summarize_radar_health(
        [_subscription_coverage_view(sub) for sub in _account_subscriptions(account.account_id)],
        _account_inbox_items(account.account_id),
    )
    # Lease information is scoped to this account's subscriptions.
    leases = [RUNTIME_MAINTENANCE_LEASES.get(f"lease:radar_sub:{sub.subscription_id}")
              for sub in _account_subscriptions(account.account_id)]
    leases = [row for row in leases if isinstance(row, Mapping)]
    now_ts = lifecycle_clock.now().timestamp()
    radar_bg_enabled = _radar_bg_sweep_enabled()
    try:
        interval_sec = int(float(os.getenv("FORESIGHTNINE_RADAR_BG_INTERVAL_SECONDS", "30")))
    except ValueError:
        interval_sec = 30
    lease_view: dict[str, Any] = {
        "radar_bg_enabled": radar_bg_enabled,
        "interval_seconds": interval_sec,
        "lease_active": False,
        "last_completed_at": None,
        "last_duration_ms": None,
        "last_error_present": False,
    }
    if leases:
        latest = max(leases, key=lambda row: str(row.get("last_completed_at") or ""))
        lease_view["lease_active"] = any(float(row.get("lease_expires_ts") or 0.0) > now_ts for row in leases)
        lease_view["last_completed_at"] = latest.get("last_completed_at")
        lease_view["last_duration_ms"] = latest.get("last_duration_ms")
        lease_view["last_error_present"] = any(bool(row.get("last_error")) for row in leases)
    pending_count = len({p["proposal_id"] for p in _account_pending_proposals(account.account_id)})
    return summary.model_copy(update={"maintenance_lease": lease_view, "pending_decision_count": pending_count})


def _execute_earnings_delta_for_sub(
    *,
    account_id: str,
    sub: FilingWatchSubscription,
    new_accs: list[str],
    ledger: ThesisLedger | None,
    runner: Any,
    as_of: Any = None,
    cache_only: bool = True,
    record_guidance: bool = False,
) -> list[ChangeInboxItem]:
    if ledger is None or not sub.topic_id or not new_accs:
        return []
    prior_dossier = _latest_locked_dossier_for_topic(account_id, sub.topic_id)
    if not isinstance(prior_dossier, Mapping):
        return []
    if record_guidance:
        recs = extract_guidance_records_from_dossier(prior_dossier, source_accession=new_accs[0])
        if recs and sub.symbol:
            upsert_guidance_ledger_records(
                GUIDANCE_CREDIBILITY_LEDGER, cik=sub.cik, symbol=sub.symbol, new_records=recs
            )
    from .research_delta_review import (
        build_inbox_item_from_delta_review,
        compute_delta_stage0,
        run_earnings_delta_review,
    )
    try:
        bank_obs, bank_filing_txt = _build_bank_delta_inputs(
            cik=sub.cik,
            symbol=sub.symbol,
            as_of=as_of,
            cache_only=cache_only,
        )
        prior_snap = prior_dossier.get("snapshot")
        stage0 = compute_delta_stage0(
            cik=sub.cik,
            symbol=sub.symbol,
            accession=new_accs[0],
            form="8-K",
            disclosed_at=lifecycle_clock.now().date().isoformat(),
            period_label=f"SEC {new_accs[0]}",
            ledger=ledger,
            prior_snapshot=prior_snap if isinstance(prior_snap, Mapping) else {},
            observed_metrics=bank_obs,
        )
        diff = run_earnings_delta_review(
            stage0=stage0,
            filing_text=bank_filing_txt,
            source_id=f"sec_{new_accs[0]}",
            ledger=ledger,
            runner=runner,
            slot="deep_reasoner",
        )
        item = build_inbox_item_from_delta_review(
            account_id=account_id,
            subscription=sub,
            diff=diff,
        )
        if item is not None:
            item = item.model_copy(
                update={
                    "report_date": lifecycle_clock.now().date().isoformat(),
                    "fiscal_period_key": (
                        prior_dossier.get("period_label")
                        if isinstance(prior_dossier.get("period_label"), str)
                        else None
                    ),
                    "has_confirmed_ledger": True,
                }
            )
        return [item] if item is not None else []
    except Exception:
        return []


_RADAR_CHECK_NOW_OP_ENDPOINT = "/v1/research/radar/check-now"


@app.post(
    "/v2/research/radar/check-now",
    response_model=OperationResponse,
    response_model_exclude_none=True,
    status_code=202,
    responses=ERROR_RESPONSES,
)
def radar_check_now_endpoint(
    http_request: Request,
    response: Response,
    idempotency_key: IdempotencyKey,
    request: RadarCheckNowRequest = Body(default_factory=RadarCheckNowRequest),
) -> OperationResponse:
    """Trigger an async P1-B staggered priority-queue radar sweep for the account's subscriptions."""
    account = _authenticated_account(http_request.headers.get("Authorization"))
    owner_subject = f"account:{account.account_id}"
    req_payload = request.model_dump(mode="json", exclude_unset=True)
    existing = operations.replay_async(
        endpoint=_RADAR_CHECK_NOW_OP_ENDPOINT,
        idempotency_key=idempotency_key,
        owner_subject=owner_subject,
        request_payload=req_payload,
    )
    if existing is not None:
        _mark_replay(response, True)
        return existing

    all_subs = _account_subscriptions(account.account_id)
    if request.subscription_ids is not None:
        wanted = set(request.subscription_ids)
        target_subs = [s for s in all_subs if s.subscription_id in wanted]
    else:
        target_subs = [s for s in all_subs if s.enabled]
    core_subs = [s for s in target_subs if s.enabled and not s.manually_disabled]
    target_subs = [s for s in core_subs if _radar_external_fetch_authorized(s)]

    dummy_analyze_req = SecEventsAnalyzeApiRequest(cik=core_subs[0].cik if core_subs else "0001045810")
    hook_dict = _read_sec_events_hook(account=account, request=dummy_analyze_req)
    cfg = _sec_events_config_from_hook(hook_dict)
    if target_subs:
        model_runner, filtered_bindings, effective_resolved_slots = _resolve_sec_events_runtime(
            account=account,
            request=dummy_analyze_req,
            http_request=http_request,
            hook_dict=hook_dict,
            budget=hook_dict.get("budget"),
        )
    else:
        model_runner, filtered_bindings, effective_resolved_slots = None, {}, {}

    staged_sweeps: dict[str, RadarSweepSummary] = {}

    def build_radar_operation(operation_id: str) -> tuple[BaseModel, str]:
        op_cancel = operations.cancel_event(operation_id)
        if callable(getattr(model_runner, "bind_runtime", None)):
            model_runner.bind_runtime(cancel_event=op_cancel, budget=hook_dict.get("budget"))


        def _scan_sub(sub: FilingWatchSubscription, seen_v1: list[str]) -> tuple[SecEventScanResult, dict[str, str]]:
            current = WATCH_SUBSCRIPTIONS.get(sub.subscription_id)
            if not isinstance(current, FilingWatchSubscription) or not _radar_external_fetch_authorized(current):
                raise PermissionError("radar fetch no longer authorized")
            seen_map = {acc: {"sec_events": "seen"} for acc in seen_v1} if seen_v1 else None
            scan_res, texts = scan_sec_material_events(
                sub.cik,
                user_agent=cfg["user_agent"],
                as_of=request.as_of,
                **radar_scan_options(sub, as_of=request.as_of),
                seen_accessions=seen_map,
                l1_cache=cfg["l1_cache"],
                rules=cfg["rules"],
                transport=cfg["transport"],
                stream_transport=cfg["stream_transport"],
                limiter=cfg["limiter"],
                policy=cfg["policy"],
                now_fn=cfg["now_fn"],
                cancel_event=op_cancel,
                symbol=sub.symbol,
                submissions_override=cfg["submissions_override"],
                facts_override=cfg["facts_override"],
            )
            return scan_res, texts

        def _fetch_lazy(ref: LazyAttachmentRef) -> str:
            hook_lazy = hook_dict.get("lazy_fetcher")
            if callable(hook_lazy):
                return str(hook_lazy(ref) or "")
            return fetch_lazy_attachment(
                ref,
                user_agent=cfg["user_agent"],
                limiter=cfg["limiter"],
                policy=cfg["policy"],
                transport=cfg["transport"],
                stream_transport=cfg["stream_transport"],
                cancel_event=op_cancel,
            ).text

        def _analyze_sub(
            sub: FilingWatchSubscription,
            scan_res: SecEventScanResult,
            source_texts: dict[str, str],
            active_flags: list[str] | None,
            thesis_ctx: str | None,
        ) -> SecEventAnalysisResult:
            return analyze_sec_events(
                scan_result=scan_res,
                source_texts=source_texts,
                runner=model_runner,
                slot_bindings=filtered_bindings,
                resolved_slots=effective_resolved_slots,
                lazy_fetcher=lambda ref: (_require_radar_external_fetch(sub), _fetch_lazy(ref))[1],
                l2_cache=cfg["l2_cache"],
                rules=cfg["rules"],
                active_red_yellow_flags=active_flags,
                thesis_context=thesis_ctx,
                cancel_event=op_cancel,
            )

        def _peer_compare_for_sub(sub: FilingWatchSubscription, peer_syms: list[str]) -> PeerComparisonMatrix | None:
            _require_radar_external_fetch(sub)
            return _radar_peer_comparison(sub, peer_syms, as_of=request.as_of, hooks=hook_dict,
                                          cache_only=bool(hook_dict.get("cache_only", False)))

        def _governance_audit_for_sub(sub: FilingWatchSubscription) -> GovernanceAuditReport | None:
            _require_radar_external_fetch(sub)
            sym_i = (sub.symbol or "").strip().upper()
            if not sym_i:
                return None
            pol = load_fin_data_policy()
            ua = os.getenv("FORESIGHTNINE_SEC_USER_AGENT") or os.getenv("SEC_EDGAR_USER_AGENT") or "ForesightNine/1.0 research@foresightnine.local"
            lim = SecPacingLimiter.from_env()
            from .fin_data.adapters.sec_events.pacing import fetch_company_submissions
            subs = fetch_company_submissions(
                sub.cik, user_agent=ua, max_pages=0, limiter=lim, policy=pol, use_ttl_cache=True
            )
            snap, _h = load_or_fetch_company_snapshot(
                symbol=sym_i,
                cik=sub.cik,
                user_agent=ua,
                limiter=lim,
                snapshot_cache=PEER_COMPANY_SNAPSHOTS,
                min_projection_version=3,
                submissions=subs,
                policy=pol,
            )
            if snap is None:
                return None
            d_latest, d_prior = load_or_fetch_def14a_snapshots(
                cik=sub.cik,
                symbol=sym_i,
                user_agent=ua,
                limiter=lim,
                def14a_cache=DEF14A_FACT_SNAPSHOTS,
                submissions=subs,
                as_of=request.as_of,
                policy=pol,
            )
            raw_gl = GUIDANCE_CREDIBILITY_LEDGER.get(f"gcl:{cik10(sub.cik)}")
            g_ledger = GuidanceCredibilityLedger.model_validate(raw_gl) if isinstance(raw_gl, Mapping) else None
            return assemble_governance_audit_report(
                snap=snap,
                def14a_latest=d_latest,
                def14a_prior=d_prior,
                guidance_ledger=g_ledger,
                as_of=request.as_of,
            )

        def _earnings_delta_for_sub(
            sub: FilingWatchSubscription,
            new_accs: list[str],
            ledger: ThesisLedger | None,
        ) -> list[ChangeInboxItem]:
            return _execute_earnings_delta_for_sub(
                account_id=account.account_id,
                sub=sub,
                new_accs=new_accs,
                ledger=ledger,
                runner=model_runner,
                as_of=request.as_of,
                cache_only=True,
                record_guidance=True,
            )

        def _call_verify_for_sub(
            sub: FilingWatchSubscription,
            new_periodic_filings: list[Any],
            ledger: ThesisLedger | None,
        ) -> list[ChangeInboxItem]:
            return _run_v3a_phase2c_for_subscription(
                account_id=account.account_id,
                sub=sub,
                new_periodic_filings=new_periodic_filings,
                ledger=ledger,
                model_runner=model_runner,
                as_of=request.as_of,
                cfg=cfg,
            )

        delivery = _refresh_core_research(
            account.account_id, core_subs, hook_dict, as_of_date=request.as_of,
            cache_only=bool(hook_dict.get("cache_only", False)),
        )
        summary = run_p1b_radar_sweep(
            subscriptions=target_subs,
            scan_fn=_scan_sub,
            analyze_v1_fn=_analyze_sub,
            ledger_loader=lambda sub: _latest_confirmed_ledger(account.account_id, sub.topic_id),
            existing_inbox_loader=_account_inbox_items,
            save_subscription=_save_radar_check_subscription,
            save_inbox_item=lambda it: CHANGE_INBOX_ITEMS.put(it.inbox_item_id, it),
            earnings_delta_fn=_earnings_delta_for_sub,
            peer_compare_fn=_peer_compare_for_sub,
            governance_audit_fn=_governance_audit_for_sub,
            call_commitment_verify_fn=_call_verify_for_sub,
            as_of=request.as_of,
        )
        cont_inbox_count = delivery.get("created", 0)
        try:
            sc_as_of_raw = (
                request.as_of.isoformat()
                if hasattr(request.as_of, "isoformat")
                else (str(request.as_of) if request.as_of else None)
            )
            sc_created = _project_supply_chain_for_account(
                account.account_id,
                as_of=parse_iso_datetime(sc_as_of_raw, default=lifecycle_clock.now()),
            )
            cont_inbox_count += len(sc_created)
        except Exception as sc_exc:
            logging.getLogger(__name__).warning(
                "radar_check_supply_chain_failed account=%s error=%s",
                account.account_id,
                sc_exc,
            )
        summary = summary.model_copy(update={
            "inbox_items_created": summary.inbox_items_created + cont_inbox_count,
            "inbox_items_updated": summary.inbox_items_updated + delivery.get("revised", 0),
            "topic_delivery": delivery,
        })
        staged_sweeps[operation_id] = summary
        return summary, f"radar_sweep:{operation_id}"

    def commit_radar_operation(operation_id: str, result: BaseModel) -> None:
        final_sweep = staged_sweeps.pop(operation_id, None) or result
        assert isinstance(final_sweep, RadarSweepSummary)
        RADAR_SWEEP_RESULTS.put(operation_id, final_sweep)

    def rollback_radar_operation(operation_id: str, _result: BaseModel) -> None:
        staged_sweeps.pop(operation_id, None)
        RADAR_SWEEP_RESULTS.delete(operation_id)

    op_resp, replayed = operations.submit_async(
        endpoint=_RADAR_CHECK_NOW_OP_ENDPOINT,
        idempotency_key=idempotency_key,
        owner_subject=owner_subject,
        request_payload=req_payload,
        result_field="research",
        build_result=build_radar_operation,
        commit_result=commit_radar_operation,
        rollback_result=rollback_radar_operation,
    )
    _mark_replay(response, replayed)
    return op_resp


@app.get(
    "/v2/research/radar/check-now/{operation_id}",
    response_model=RadarSweepOperationResponse,
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
)
def get_radar_check_now_operation(operation_id: str, http_request: Request) -> RadarSweepOperationResponse:
    _authenticated_account(http_request.headers.get("Authorization"))
    _require_operation_owner(http_request, operation_id)
    operation = operations._cache_operation(operation_id)
    if operation.endpoint != _RADAR_CHECK_NOW_OP_ENDPOINT:
        raise ApiProblem(404, "not_found", "Radar sweep operation not found.")
    sweep: RadarSweepSummary | None = None
    error_payload: dict[str, Any] | None = None
    if operation.status == "completed":
        sweep = RADAR_SWEEP_RESULTS.get(operation_id)
    elif operation.status == "failed":
        for ev in reversed(operations.store.get_events(operation_id)):
            if ev.get("event") == "operation.error" and isinstance(ev.get("error"), Mapping):
                error_payload = dict(ev["error"])
                break
    return RadarSweepOperationResponse(operation=operation, sweep=sweep, error=error_payload)


@app.get(
    "/v2/research/inbox",
    response_model=ChangeInboxListResponse,
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
)
def list_change_inbox(
    http_request: Request,
    symbol: str | None = Query(default=None),
    impact_level: InboxImpactLevel | None = Query(default=None),
    review_state: InboxReviewState | None = Query(default=None),
    source_channel: InboxSourceChannel | None = Query(default=None),
    pending_decision: bool | None = Query(default=None),
) -> ChangeInboxListResponse:
    account = _authenticated_account(http_request.headers.get("Authorization"))
    all_items = _account_inbox_items(account.account_id)
    unread_count = sum(1 for it in all_items if it.review_state == "unread")
    filtered = all_items
    if symbol:
        sym_u = symbol.strip().upper()
        filtered = [it for it in filtered if (it.symbol or "").upper() == sym_u or sym_u in it.related_symbols]
    if impact_level:
        filtered = [it for it in filtered if it.impact_level == impact_level]
    if review_state:
        filtered = [it for it in filtered if it.review_state == review_state]
    if source_channel:
        filtered = [it for it in filtered if it.source_channel == source_channel]
    snapshots = CONTINUOUS_RESEARCH_SNAPSHOTS.get_many([it.snapshot_id for it in filtered if it.snapshot_id])
    ledger_versions: dict[str, int] = {}
    pending = _account_pending_proposals(account.account_id, ledger_versions=ledger_versions)
    by_topic: dict[str, list] = {}
    for proposal in pending:
        by_topic.setdefault(proposal["topic_id"], []).append(proposal)
    views = [_inbox_item_view(it, snapshots.get(it.snapshot_id) if it.snapshot_id else None,
              pending_rows=by_topic.get(it.topic_id or "", []), ledger_versions=ledger_versions) for it in filtered]
    if pending_decision is not None:
        views = [it for it in views if bool(it.pending_proposal_count) == pending_decision]
    pending_count = len({p["proposal_id"] for p in pending})
    return ChangeInboxListResponse(
        items=views,
        pending_decision_count=pending_count,
        unread_count=unread_count,
        total_count=len(views),
    )


@app.post(
    "/v2/research/inbox/{inbox_item_id}/decide",
    response_model=ChangeInboxDecisionResponse,
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
)
def decide_change_inbox_item(
    inbox_item_id: str,
    http_request: Request,
    request: ChangeInboxDecisionRequest,
) -> ChangeInboxDecisionResponse:
    account = _authenticated_account(http_request.headers.get("Authorization"))
    item = CHANGE_INBOX_ITEMS.get(inbox_item_id)
    if not isinstance(item, ChangeInboxItem) or item.account_id != account.account_id:
        raise ApiProblem(404, "not_found", "Change inbox item not found.")
    def decide() -> ChangeInboxDecisionResponse:
        item = CHANGE_INBOX_ITEMS.get(inbox_item_id)
        if not isinstance(item, ChangeInboxItem) or item.account_id != account.account_id:
            raise ApiProblem(404, "not_found", "Change inbox item not found.")
        if request.expected_snapshot_id is not None and item.snapshot_id != request.expected_snapshot_id:
            raise ApiProblem(409, "lifecycle_conflict", "This disclosure was revised. Refresh before marking it read.")
        if item.snapshot_id and request.action != "mark_read":
            raise ApiProblem(409, "lifecycle_conflict", "Review the individual proposal in the linked research snapshot.")
        confirmed_ledger = _latest_confirmed_ledger(account.account_id, item.topic_id)
        receipt_key = None
        digest = None
        if request.action in ("accept", "edit_and_accept", "keep_original"):
            if request.expected_version is None or not request.request_id or request.expected_item_updated_at is None:
                raise ApiProblem(422, "invalid_request", "Ledger decisions require expected_version, expected_item_updated_at and request_id.")
            receipt_key = f"decision_receipt:{account.account_id}:{item.topic_id}:{request.request_id}"
            digest = sha256(json.dumps({"item_id": inbox_item_id, "request": request.model_dump(mode="json", exclude_unset=True)}, sort_keys=True).encode()).hexdigest()
            receipt = CONTINUOUS_RESEARCH_EVENTS.get(receipt_key)
            if receipt:
                if receipt.get("kind") != "inbox" or receipt.get("digest") != digest:
                    raise ApiProblem(409, "lifecycle_conflict", "Request ID was already used for a different decision.")
                return ChangeInboxDecisionResponse.model_validate(receipt["result"])
            if item.superseded_by_accession or item.updated_at != request.expected_item_updated_at:
                raise ApiProblem(409, "lifecycle_conflict", "This disclosure was revised; review the latest item.")
            if request.expected_version != (confirmed_ledger.version if confirmed_ledger else 0):
                raise ApiProblem(409, "lifecycle_conflict", "The ledger changed since editing began; refresh and compare versions.")
        updated_item, new_ledger = apply_inbox_decision(
            item=item,
            action=request.action,
            user_note=request.user_note,
            confirmed_ledger=confirmed_ledger,
            edited_claims=request.edited_claims,
        )
        CHANGE_INBOX_ITEMS.put(updated_item.inbox_item_id, updated_item)
        if new_ledger is not None:
            THESIS_LEDGERS.put(f"{account.account_id}:{new_ledger.topic_id}:v{new_ledger.version}", new_ledger)
        snapshot = CONTINUOUS_RESEARCH_SNAPSHOTS.get(item.snapshot_id) if item.snapshot_id else None
        result = ChangeInboxDecisionResponse(item=_inbox_item_view(updated_item, snapshot), new_ledger=new_ledger)
        if receipt_key:
            CONTINUOUS_RESEARCH_EVENTS.put(receipt_key, {"account_id": account.account_id, "topic_id": item.topic_id,
                "kind": "inbox", "digest": digest, "result": result.model_dump(mode="json"),
                "action": request.action, "note": request.user_note, "decided_at": lifecycle_clock.now().isoformat()})
        return result


    return CONTINUOUS_RESEARCH_EVENTS.with_advisory_lock(
        f"continuous:{account.account_id}:{item.topic_id or 'sub:' + str(item.subscription_id)}", decide)


# --------------------------------------------------------------------------- V2 Peer Alignment & Relative Valuation API


class PeerGroupCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    symbols: list[str] = Field(min_length=2, max_length=6)


class PeerCompareApiRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    primary_symbol: str = Field(min_length=1, max_length=16)
    symbols: list[str] | None = Field(default=None, max_length=6)
    symbol_ciks: dict[str, str] | None = None
    as_of: date | None = None
    cache_only: bool = False
    exclude_non_comparable_from_median: bool = True
    manual_prices: dict[str, str] | None = None
    fx_rates_to_usd: dict[str, str] | None = None
    tbvps_basis: Literal["reported_market_convention", "xbrl_standardized"] = "reported_market_convention"
    bank_coe_pct: str = Field(default="10.0", max_length=16)
    bank_terminal_g_pct: str = Field(default="3.0", max_length=16)


class BankAnalyzeApiRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(min_length=1, max_length=16)
    cik: str | None = Field(default=None, max_length=20)
    as_of: date | None = None
    cache_only: bool = False
    force_refresh: bool = False
    tbvps_basis: Literal["reported_market_convention", "xbrl_standardized"] = "reported_market_convention"
    coe_pct: str = Field(default="10.0", max_length=16)
    terminal_g_pct: str = Field(default="3.0", max_length=16)
    manual_price: str | None = Field(default=None, max_length=32)


class BankAnalysisResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: str
    cik: str
    qualification: BankQualificationResult
    disclosure: BankDisclosureSnapshot
    diagnostics: BankDiagnosticsSummary
    valuation: BankValuationResult
    cache_hit: bool = False
    elapsed_ms: int = 0


class PeerCompareBriefApiRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    comparison_id: str | None = Field(default=None, max_length=80)
    matrix: PeerComparisonMatrix | None = None
    slot_overrides: dict[str, str] | None = None


_TD_RATE_LIMITED_UNTIL: float = 0.0


def _peer_quote_ttl_seconds(now: datetime) -> int:
    """15m during US trading hours (Mon-Fri 09:30-16:15 ET); 12h after-hours & weekends."""
    from zoneinfo import ZoneInfo
    et = now.astimezone(ZoneInfo("America/New_York"))
    if et.weekday() < 5:
        mins = et.hour * 60 + et.minute
        if 9 * 60 + 30 <= mins <= 16 * 60 + 15:
            return 900
    return 43200


class _PeerClose(NamedTuple):
    price: Decimal | None = None
    session: str | None = None
    source: str | None = None
    exchange: str = "unknown"
    split_basis: str = "unknown"


def _resolve_peer_close(
    symbol: str,
    *,
    account_id: str,
    as_of: date | None,
    cache_only: bool,
    manual_prices: Mapping[str, str] | None,
    policy: Any,
) -> _PeerClose:
    """Fetch or cache closing price in USD (compact 10-day window, TD circuit breaker + Yahoo US fallback)."""
    global _TD_RATE_LIMITED_UNTIL
    sym_u = symbol.strip().upper()
    if manual_prices:
        mp = manual_prices.get(sym_u) or manual_prices.get(symbol)
        if mp is not None:
            try:
                d = Decimal(str(mp).strip())
                if d.is_finite() and d > 0:
                    ref_s = (as_of or lifecycle_clock.now().date()).isoformat()
                    return _PeerClose(d, ref_s, "manual")
            except Exception:
                pass

    now_dt = lifecycle_clock.now()
    today = now_dt.date()
    ref_date = as_of or today
    acct_q_key = f"q:acct:{account_id}:{sym_u}:{ref_date.isoformat()}"
    shared_q_key = f"q:{sym_u}:{ref_date.isoformat()}"
    for cache_key in (acct_q_key, shared_q_key):
        cached = PEER_QUOTE_CACHE.get(cache_key)
        if isinstance(cached, Mapping):
            cached_at_raw = cached.get("cached_at")
            stale = False
            if as_of is None and isinstance(cached_at_raw, str):
                try:
                    age = (now_dt - datetime.fromisoformat(cached_at_raw)).total_seconds()
                    stale = age > _peer_quote_ttl_seconds(now_dt)
                except Exception:
                    stale = True
            if not stale and cached.get("price"):
                try:
                    return _PeerClose(
                        Decimal(str(cached["price"])), str(cached.get("as_of_date") or ref_date.isoformat()),
                        str(cached.get("source") or "cache"), str(cached.get("exchange") or "unknown"),
                        str(cached.get("split_basis") or "unknown"),
                    )
                except Exception:
                    pass

    if cache_only:
        return _PeerClose()

    start_d = ref_date - timedelta(days=10)
    price_dec: Decimal | None = None
    as_of_str: str | None = None
    src_name: str | None = None
    exchange = "unknown"
    split_basis = "unknown"

    td_key, td_owner = _resolve_market_key(account_id, policy=policy)
    if td_key and td_owner and monotonic() >= _TD_RATE_LIMITED_UNTIL:
        try:
            from .fin_data.adapters.twelve_data import TwelveDataAdapter
            td = TwelveDataAdapter(
                api_key=td_key,
                credential_owner=td_owner,
                account_id=account_id,
                policy=policy,
                timeout=8.0,
                now_fn=lifecycle_clock.now,
            )
            res = td.bars(sym_u, interval="1day", start=start_d, end=ref_date)
            if res.status == "rate_limited" or "rate" in str(res.reason or "").lower():
                _TD_RATE_LIMITED_UNTIL = monotonic() + 60.0
            bars = [b for b in (res.data or ()) if getattr(b, "close", None) is not None]
            if bars:
                latest = max(bars, key=lambda b: getattr(b, "ts_start", None) or datetime.min.replace(tzinfo=timezone.utc))
                price_dec = Decimal(str(latest.close))
                ts_attr = getattr(latest, "ts_start", None)
                as_of_str = ts_attr.date().isoformat() if isinstance(ts_attr, datetime) else ref_date.isoformat()
                src_name = "twelve_data"
                from .fin_data.models import normalize_exchange
                exchange = normalize_exchange(getattr(latest, "entity_id", "").partition(":")[0]) or "unknown"
                if getattr(latest, "adjustment", None) == "none":
                    split_basis = "unadjusted"
        except Exception:
            price_dec = None

    if price_dec is None:
        try:
            from .fin_data.adapters.yahoo import YahooAdapter
            yh = YahooAdapter(policy=policy, now_fn=lifecycle_clock.now)
            res = yh.bars(sym_u, interval="1day", start=start_d, end=ref_date)
            bars = [b for b in (res.data or ()) if getattr(b, "close", None) is not None]
            if bars:
                latest = max(bars, key=lambda b: getattr(b, "ts_start", None) or datetime.min.replace(tzinfo=timezone.utc))
                price_dec = Decimal(str(latest.close))
                ts_attr = getattr(latest, "ts_start", None)
                as_of_str = ts_attr.date().isoformat() if isinstance(ts_attr, datetime) else ref_date.isoformat()
                src_name = "yahoo"
        except Exception:
            price_dec = None

    if price_dec is not None and price_dec > 0:
        is_user_scoped = src_name == "twelve_data" and td_owner != "platform"
        target_q_key = acct_q_key if is_user_scoped else shared_q_key
        cache_entry: dict[str, Any] = {
            "symbol": sym_u,
            "price": str(price_dec),
            "as_of_date": as_of_str or ref_date.isoformat(),
            "source": src_name or "market",
            "exchange": exchange,
            "split_basis": split_basis,
            "cached_at": lifecycle_clock.now().isoformat(),
        }
        if is_user_scoped:
            cache_entry["account_id"] = account_id
        PEER_QUOTE_CACHE.put(target_q_key, cache_entry)
        return _PeerClose(price_dec, as_of_str, src_name, exchange, split_basis)
    return _PeerClose()


def _resolve_peer_quote_usd(
    symbol: str, *, account_id: str, as_of: date | None, cache_only: bool,
    manual_prices: Mapping[str, str] | None, policy: Any,
) -> tuple[Decimal | None, str | None, str | None]:
    close = _resolve_peer_close(symbol, account_id=account_id, as_of=as_of, cache_only=cache_only,
                                manual_prices=manual_prices, policy=policy)
    return close.price, close.session, close.source

@app.get(
    "/v2/research/peers/suggest",
    response_model=PeerSuggestResponse,
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
    include_in_schema=False,
)
def suggest_research_peers(
    symbol: str = "",
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> PeerSuggestResponse:
    account = _authenticated_account(authorization)
    user_groups = [
        g for _k, g in PEER_GROUPS.items()
        if isinstance(g, UserPeerGroup) and g.account_id == account.account_id
    ]
    user_groups.sort(key=lambda g: g.updated_at, reverse=True)
    return suggest_peers_for_symbol(symbol or "NVDA", user_groups=user_groups)


@app.get(
    "/v2/research/peers/groups",
    response_model=list[UserPeerGroup],
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
    include_in_schema=False,
)
def list_user_peer_groups(
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> list[UserPeerGroup]:
    account = _authenticated_account(authorization)
    out = [
        g for _k, g in PEER_GROUPS.items()
        if isinstance(g, UserPeerGroup) and g.account_id == account.account_id
    ]
    out.sort(key=lambda g: g.updated_at, reverse=True)
    return out


@app.post(
    "/v2/research/peers/groups",
    response_model=UserPeerGroup,
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
    include_in_schema=False,
)
def create_user_peer_group(
    request: PeerGroupCreateRequest,
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> UserPeerGroup:
    account = _authenticated_account(authorization)
    deduped = list(dict.fromkeys(s.strip().upper() for s in request.symbols if s.strip()))
    if len(deduped) < 2 or len(deduped) > 6:
        raise ApiProblem(422, "invalid_request", "Peer group must contain between 2 and 6 unique symbols.")
    grp = UserPeerGroup(account_id=account.account_id, name=request.name.strip(), symbols=deduped)
    PEER_GROUPS.put(grp.group_id, grp)
    return grp


@app.delete(
    "/v2/research/peers/groups/{group_id}",
    responses=ERROR_RESPONSES,
    include_in_schema=False,
)
def delete_user_peer_group(
    group_id: str,
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> dict[str, Any]:
    account = _authenticated_account(authorization)
    grp = PEER_GROUPS.get(group_id)
    if not isinstance(grp, UserPeerGroup) or grp.account_id != account.account_id:
        raise ApiProblem(404, "not_found", "Peer group not found.")
    PEER_GROUPS.delete(group_id)
    return {"deleted": True, "group_id": group_id}


def _build_bank_delta_inputs(
    *,
    cik: str | None,
    symbol: str | None,
    as_of: date | None = None,
    cache_only: bool = False,
) -> tuple[dict[str, Any], str]:
    """Populate observed bank metrics & SEC digest for Direction B Delta Review when V4a qualified."""
    cik_norm = cik10(cik) if (cik and str(cik).strip().isdigit()) else None
    sym_u = (symbol or "").strip().upper() or None
    if cik_norm is None and sym_u:
        sym_ptr = PEER_COMPANY_SNAPSHOTS.get(f"sym:{sym_u}")
        if isinstance(sym_ptr, Mapping) and sym_ptr.get("cik"):
            cik_norm = cik10(sym_ptr["cik"])
    if cik_norm is None:
        return {}, ""
    pol = load_fin_data_policy()
    ua = os.getenv("FORESIGHTNINE_SEC_USER_AGENT") or os.getenv("SEC_EDGAR_USER_AGENT") or "ForesightNine/1.0 research@foresightnine.local"
    lim = SecPacingLimiter.from_env()
    try:
        from .research_peer_compare import PeerCompanySnapshot
        raw_snap = PEER_COMPANY_SNAPSHOTS.get(f"snap:{cik_norm}")
        snap_obj: Any = PeerCompanySnapshot.model_validate(raw_snap) if isinstance(raw_snap, Mapping) else None
        if snap_obj is None and sym_u and not cache_only:
            snap_obj, _ = load_or_fetch_company_snapshot(
                symbol=sym_u,
                cik=cik_norm,
                user_agent=ua,
                limiter=lim,
                snapshot_cache=PEER_COMPANY_SNAPSHOTS,
                min_projection_version=6,
                cache_only=False,
                policy=pol,
            )
        if snap_obj is None:
            return {}, ""
        qual = qualify_bank_sector_applicability(sic=snap_obj.sic, snap=snap_obj, as_of=as_of)
        if not qual.is_bank_v4a:
            return {}, ""
        disclosure, _ = fetch_bank_disclosure_snapshot(
            snap=snap_obj,
            user_agent=ua,
            limiter=lim,
            bank_cache=BANK_DISCLOSURE_SNAPSHOTS,
            as_of=as_of,
            cache_only=cache_only,
            policy=pol,
        )
        if disclosure is None:
            return {}, ""
        diag = evaluate_bank_diagnostics(disclosure, as_of=as_of)
    except Exception:
        return {}, ""

    obs: dict[str, Any] = {}
    for k, v in (
        ("cet1_standardized_pct", disclosure.cet1_standardized_pct),
        ("cet1_buffer_bps", diag.cet1_buffer_bps),
        ("slr_buffer_bps", diag.slr_buffer_bps),
        ("rotce_q_pct", diag.rotce_q_pct),
        ("tbvps_reported_usd", disclosure.tbvps_bridge.tbvps_reported_usd),
        ("tbvps_xbrl_std_usd", disclosure.tbvps_bridge.tbvps_xbrl_std_usd),
        ("efficiency_ratio_gaap_pct", diag.efficiency_ratio_gaap_pct),
        ("htm_loss_pct_of_tce", diag.htm_loss_pct_of_tce),
        ("pro_forma_cet1_ex_htm_pct", diag.pro_forma_cet1_ex_htm_pct),
        ("deposits_qoq_pct", diag.deposits_qoq_pct),
        ("provision_to_ppnr_pct", diag.provision_to_ppnr_pct),
        ("acl_to_loans_pct", diag.acl_to_loans_pct),
    ):
        if v is not None:
            obs[k] = v
    digest = (
        f"{disclosure.symbol} ({disclosure.period_end_date}) Bank Disclosure: "
        f"CET1={disclosure.cet1_standardized_pct}% (buffer={diag.cet1_buffer_bps}bps), "
        f"ROTCE={diag.rotce_q_pct}%, HTM/TCE={diag.htm_loss_pct_of_tce}% "
        f"(ProForma CET1 ex-HTM={diag.pro_forma_cet1_ex_htm_pct}%), "
        f"DepositsQoQ={diag.deposits_qoq_pct}%, Efficiency={diag.efficiency_ratio_gaap_pct}%."
    )
    return obs, digest


def _radar_peer_comparison(sub: FilingWatchSubscription, peers: list[str], *, as_of: date | None,
                           hooks: Mapping[str, Any], cache_only: bool) -> PeerComparisonMatrix | None:
    primary = (sub.symbol or (peers[0] if peers else "")).strip().upper()
    if not primary:
        return None
    symbols = list(dict.fromkeys([primary, *(s.strip().upper() for s in peers if s.strip())]))[:6]
    if len(symbols) < 2:
        symbols = list(dict.fromkeys([primary, *suggest_peers_for_symbol(primary).recommended_peers]))[:5]
    if len(symbols) < 2:
        return None
    return _run_peer_compare_core(account_id=sub.account_id, primary_symbol=primary, symbols=symbols,
                                  as_of=as_of, cache_only=cache_only, hook_dict=hooks)


def _run_peer_compare_core(
    *,
    account_id: str,
    primary_symbol: str,
    symbols: list[str],
    as_of: date | None = None,
    cache_only: bool = False,
    exclude_non_comparable_from_median: bool = True,
    manual_prices: Mapping[str, str] | None = None,
    fx_rates_to_usd: Mapping[str, str] | None = None,
    tbvps_basis: Literal["reported_market_convention", "xbrl_standardized"] = "reported_market_convention",
    bank_coe_pct: Decimal = Decimal("10.0"),
    bank_terminal_g_pct: Decimal = Decimal("3.0"),
    hook_dict: Mapping[str, Any] | None = None,
    symbol_ciks: Mapping[str, str] | None = None,
) -> PeerComparisonMatrix:
    t0 = monotonic()
    hooks = hook_dict or {}
    policy = hooks.get("policy") or load_fin_data_policy()
    user_agent = os.getenv("FORESIGHTNINE_SEC_USER_AGENT") or os.getenv("SEC_EDGAR_USER_AGENT") or "ForesightNine/1.0 research@foresightnine.local"
    limiter = hooks.get("limiter") or SecPacingLimiter.from_env()
    transport = hooks.get("transport")
    stream_transport = hooks.get("stream_transport")
    bank_cache = hooks.get("bank_cache") if hooks.get("bank_cache") is not None else BANK_DISCLOSURE_SNAPSHOTS
    snap_cache = hooks.get("snapshot_cache") if hooks.get("snapshot_cache") is not None else PEER_COMPANY_SNAPSHOTS
    _curated, fpi_meta_map = load_peer_groups_config()

    cache_hits = 0
    cache_misses = 0
    loaded_by_sym: dict[str, tuple[Any, Any, Decimal | None]] = {}
    unverified_quote_symbols: set[str] = set()
    symbol_outcomes: dict[str, dict[str, Any]] = {}
    source_errors: list[SecPacingError] = []

    def _load_one(sym: str) -> tuple[str, Any, Any, Decimal | None, bool]:
        snap, hit = load_or_fetch_company_snapshot(
            symbol=sym,
            cik=(symbol_ciks or {}).get(sym),
            user_agent=user_agent,
            limiter=limiter,
            snapshot_cache=snap_cache,
            min_projection_version=6,
            cache_only=cache_only,
            transport=transport,
            stream_transport=stream_transport,
            policy=policy,
        )
        if snap is None:
            return sym, None, None, None, False
        # An explicit CIK resolves the issuer, but by itself cannot assert that
        # the submitted ticker is the same security at the requested date.
        if (symbol_ciks or {}).get(sym) and not (manual_prices or {}).get(sym):
            unverified_quote_symbols.add(sym)
            p_dec, p_date, p_src = None, None, None
        elif "quote_resolver" in hooks and callable(hooks["quote_resolver"]):
            p_dec, p_date, p_src = hooks["quote_resolver"](sym, as_of)
        else:
            p_dec, p_date, p_src = _resolve_peer_quote_usd(
                sym,
                account_id=account_id,
                as_of=as_of,
                cache_only=cache_only,
                manual_prices=manual_prices,
                policy=policy,
            )
        fx_val: Decimal | None = None
        if fx_rates_to_usd:
            raw_fx = fx_rates_to_usd.get(snap.currency.upper()) or fx_rates_to_usd.get(sym)
            if raw_fx is not None:
                try:
                    fx_val = Decimal(str(raw_fx).strip())
                except Exception:
                    fx_val = None
        metrics = compute_company_metrics_from_snapshot(
            snap,
            price_usd=p_dec,
            price_as_of_date=p_date,
            price_source=p_src,
            as_of=as_of,
            fpi_meta=fpi_meta_map.get(sym),
            fx_to_usd=fx_val,
        )
        return sym, snap, metrics, p_dec, hit

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=min(4, len(symbols))) as pool:
        futs = {pool.submit(_load_one, symbol): symbol for symbol in symbols}
        for fut, symbol in futs.items():
            try:
                sym_k, snap_obj, m_row, px_val, is_hit = fut.result()
                if m_row is not None and snap_obj is not None:
                    loaded_by_sym[sym_k] = (snap_obj, m_row, px_val)
                    if is_hit:
                        cache_hits += 1
                    else:
                        cache_misses += 1
                else:
                    symbol_outcomes[sym_k] = {"symbol": sym_k, "status": "unavailable", "reason": "snapshot_unavailable"}
            except SecPacingError as err:
                symbol_outcomes[symbol] = {"symbol": symbol, "status": "unavailable", "reason": err.reason}
                if err.reason != "ticker_not_found":
                    source_errors.append(err)

    if not loaded_by_sym and source_errors:
        raise _handle_sec_pacing_error(source_errors[0]) from source_errors[0]

    seen_ciks: dict[str, str] = {}
    for sym in symbols:
        if sym not in loaded_by_sym:
            continue
        cik_key = cik10(loaded_by_sym[sym][0].cik)
        if cik_key in seen_ciks:
            del loaded_by_sym[sym]
            symbol_outcomes[sym] = {"symbol": sym, "status": "duplicate", "cik": cik_key, "duplicate_of": seen_ciks[cik_key]}
        else:
            seen_ciks[cik_key] = sym
            symbol_outcomes[sym] = {
                "symbol": sym, "status": "ok", "cik": cik_key,
                **({"gaps": ["security_price_identity_unverified"]} if sym in unverified_quote_symbols else {}),
            }
    from .research_peer_compare import PeerSymbolResult

    def member_results() -> list[PeerSymbolResult]:
        results = []
        for symbol in symbols:
            outcome = symbol_outcomes[symbol]
            identity_source = None
            if outcome.get("cik"):
                identity_source = "caller_cik" if (symbol_ciks or {}).get(symbol) else "current_ticker_index"
            results.append(PeerSymbolResult.model_validate({**outcome, "identity_source": identity_source}))
        return results

    ordered_snaps = [loaded_by_sym[s][0] for s in symbols if s in loaded_by_sym]
    ordered_rows = [loaded_by_sym[s][1] for s in symbols if s in loaded_by_sym]
    ordered_prices = [loaded_by_sym[s][2] for s in symbols if s in loaded_by_sym]

    quals = [qualify_bank_sector_applicability(sic=sn.sic, snap=sn, as_of=as_of) for sn in ordered_snaps]
    all_bank_v4a = bool(ordered_snaps) and all(q.is_bank_v4a for q in quals)

    if all_bank_v4a:
        bank_selection_status: dict[str, dict[str, Any]] = {}
        def _load_bank_metric(idx_item: tuple[Any, Decimal | None]) -> PeerBankMetrics | None:
            sn, px_d = idx_item
            disc_loader = hooks.get("disclosure_loader")
            selection_info: dict[str, Any] = {}
            bank_selection_status[sn.cik] = selection_info
            try:
                if callable(disc_loader):
                    disc, _ = disc_loader(sn, as_of=as_of, cache_only=cache_only)
                else:
                    disc, _ = fetch_bank_disclosure_snapshot(
                        snap=sn,
                        selection_status=selection_info,
                        user_agent=user_agent,
                        limiter=limiter,
                        bank_cache=bank_cache,
                        as_of=as_of,
                        cache_only=cache_only,
                        policy=policy,
                        transport=transport,
                        stream_transport=stream_transport,
                    )
            except SecPacingError as error:
                selection_info.update(status=error.reason)
                return None
            if disc is None:
                return None
            diag = evaluate_bank_diagnostics(disc, as_of=as_of)
            val = evaluate_bank_valuation(
                disc,
                price_usd=px_d,
                coe_pct=bank_coe_pct,
                terminal_g_pct=bank_terminal_g_pct,
                tbvps_basis=tbvps_basis,
                as_of=as_of,
            )
            return PeerBankMetrics(
                symbol=disc.symbol,
                cik=disc.cik,
                company_name=disc.company_name,
                sic=disc.sic,
                bank_subtype=disc.bank_subtype,
                period_end_date=disc.period_end_date,
                fiscal_period_label=disc.fiscal_period_label,
                bank_quality_light=diag.bank_quality_light,
                price_usd=val.price_usd,
                market_cap_usd=val.market_cap_usd,
                tbvps_reported_usd=disc.tbvps_bridge.tbvps_reported_usd if disc.schema_version == BANK_DISCLOSURE_VERSION and disc.tbvps_bridge.tbvps_reported_verified else None,
                tbvps_xbrl_std_usd=disc.tbvps_bridge.tbvps_xbrl_std_usd if disc.schema_version == BANK_DISCLOSURE_VERSION and disc.tbvps_bridge.tbvps_xbrl_std_verified else None,
                tbvps_primary_usd=(
                    (disc.tbvps_bridge.tbvps_xbrl_std_usd if disc.schema_version == BANK_DISCLOSURE_VERSION and disc.tbvps_bridge.tbvps_xbrl_std_verified else None)
                    if val.primary_tbvps_basis in ("xbrl_standardized", "xbrl_std_fallback")
                    else (disc.tbvps_bridge.tbvps_reported_usd if disc.schema_version == BANK_DISCLOSURE_VERSION and disc.tbvps_bridge.tbvps_reported_verified else None)
                ),
                tbvps_basis=val.primary_tbvps_basis,
                tbvps_gap_pct=disc.tbvps_bridge.tbvps_gap_pct if disc.schema_version == BANK_DISCLOSURE_VERSION and disc.tbvps_bridge.tbvps_reported_verified and disc.tbvps_bridge.tbvps_xbrl_std_verified else None,
                p_to_tbv_primary=val.p_to_tbv_primary,
                p_to_tbv_xbrl_std=val.p_to_tbv_xbrl_std,
                p_to_bv=val.p_to_bv,
                p_to_e_ttm=val.p_to_e_ttm,
                p_to_ppnr_ttm=val.p_to_ppnr_ttm,
                rotce_q_pct=diag.rotce_q_pct,
                implied_rotce_pct=val.implied_rotce_pct,
                rotce_spread_vs_implied_pp=val.rotce_spread_vs_implied_pp,
                efficiency_ratio_gaap_pct=diag.efficiency_ratio_gaap_pct,
                ppnr_margin_pct=diag.ppnr_margin_pct,
                nii_share_pct=diag.nii_share_pct,
                cet1_standardized_pct=disc.cet1_standardized_pct,
                cet1_reg_min_pct=disc.cet1_reg_min_pct,
                cet1_buffer_bps=diag.cet1_buffer_bps,
                htm_loss_pct_of_tce=diag.htm_loss_pct_of_tce,
                pro_forma_cet1_ex_htm_pct=diag.pro_forma_cet1_ex_htm_pct,
                provision_to_ppnr_pct=diag.provision_to_ppnr_pct,
                notes=val.notes,
            )

        with ThreadPoolExecutor(max_workers=min(4, len(ordered_snaps))) as bpool:
            bank_results = list(bpool.map(_load_bank_metric, zip(ordered_snaps, ordered_prices)))
        bank_rows = [r for r in bank_results if r is not None]
        for sn, row in zip(ordered_snaps, bank_results):
            if row is None:
                for sym in symbols:
                    if sym in loaded_by_sym and loaded_by_sym[sym][0] is sn:
                        selection = bank_selection_status[sn.cik]
                        symbol_outcomes[sym].update(
                            status="unavailable", reason=selection.get("status", "bank_disclosure_unavailable"),
                            gaps=[*symbol_outcomes[sym].get("gaps", []), *selection.get("gaps", [])],
                        )
        elapsed_ms = int((monotonic() - t0) * 1000)
        matrix = assemble_bank_peer_matrix(
            primary_symbol=primary_symbol,
            rows=ordered_rows,
            bank_rows=bank_rows,
            tbvps_display_mode=tbvps_basis,
            coe_pct=bank_coe_pct,
            terminal_g_pct=bank_terminal_g_pct,
            as_of=as_of,
            exclude_non_comparable_from_median=exclude_non_comparable_from_median,
            cache_hits=cache_hits,
            cache_misses=cache_misses,
            elapsed_ms=elapsed_ms,
        )
        return matrix.model_copy(update={"symbol_results": member_results()})

    elapsed_ms = int((monotonic() - t0) * 1000)
    matrix = assemble_peer_matrix(
        primary_symbol=primary_symbol,
        rows=ordered_rows,
        as_of=as_of,
        exclude_non_comparable_from_median=exclude_non_comparable_from_median,
        cache_hits=cache_hits,
        cache_misses=cache_misses,
        elapsed_ms=elapsed_ms,
    )
    return matrix.model_copy(update={"symbol_results": member_results()})


@app.post(
    "/v2/research/peers/compare",
    response_model=PeerComparisonMatrix,
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
    include_in_schema=False,
)
def compare_research_peers(
    request: PeerCompareApiRequest,
    http_request: Request,
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> PeerComparisonMatrix:
    """Layer 1 0-LLM deterministic peer alignment & relative valuation matrix (supports V4a US Major Banks)."""
    account = _authenticated_account(authorization)
    prim = request.primary_symbol.strip().upper()
    raw_syms = [s.strip().upper() for s in (request.symbols or []) if s.strip()]
    if not raw_syms:
        sugg = suggest_peers_for_symbol(prim)
        raw_syms = [prim, *sugg.recommended_peers][:6]
    if prim not in raw_syms:
        raw_syms = [prim, *raw_syms]
    symbols = list(dict.fromkeys(raw_syms))[:6]
    if any(not re.fullmatch(r"[0-9]{1,10}", v) for v in (request.symbol_ciks or {}).values()):
        raise ApiProblem(422, "invalid_request", "symbol_ciks values must be numeric SEC CIKs of at most 10 digits.")
    if len(symbols) < 2:
        raise ApiProblem(422, "invalid_request", "At least 2 unique symbols are required for peer comparison.")
    try:
        coe_dec = Decimal(str(request.bank_coe_pct))
        g_dec = Decimal(str(request.bank_terminal_g_pct))
    except Exception as err:
        raise ApiProblem(422, "invalid_request", f"Invalid Gordon assumptions: {err}") from err
    if coe_dec <= g_dec:
        raise ApiProblem(422, "invalid_request", "bank_coe_pct must be strictly greater than bank_terminal_g_pct.")

    hooks = getattr(http_request.app.state, "peer_compare_hooks", None)
    hook_dict = hooks if isinstance(hooks, Mapping) else {}
    matrix = _run_peer_compare_core(
        account_id=account.account_id,
        primary_symbol=prim,
        symbols=symbols,
        symbol_ciks={k.strip().upper(): v for k, v in (request.symbol_ciks or {}).items()},
        as_of=request.as_of,
        cache_only=request.cache_only,
        exclude_non_comparable_from_median=request.exclude_non_comparable_from_median,
        manual_prices=request.manual_prices,
        fx_rates_to_usd=request.fx_rates_to_usd,
        tbvps_basis=request.tbvps_basis,
        bank_coe_pct=coe_dec,
        bank_terminal_g_pct=g_dec,
        hook_dict=hook_dict,
    )
    if matrix.companies or matrix.bank_companies:
        PEER_COMPARE_CACHE.put(
            matrix.comparison_id,
            {"account_id": account.account_id, "matrix": matrix.model_dump(mode="json")},
        )
    return matrix


@app.post(
    "/v2/research/peers/compare/brief",
    response_model=PeerAttributionBrief,
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
    include_in_schema=False,
)
def generate_research_peer_brief(
    request: PeerCompareBriefApiRequest,
    http_request: Request,
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> PeerAttributionBrief:
    """Layer 2 on-demand single-turn LLM attribution grounded strictly in Layer 1 matrix."""
    account = _authenticated_account(authorization)
    matrix = request.matrix
    if matrix is None and request.comparison_id:
        cached = PEER_COMPARE_CACHE.get(request.comparison_id)
        if isinstance(cached, Mapping) and cached.get("account_id") == account.account_id:
            matrix = PeerComparisonMatrix.model_validate(cached["matrix"])
    if matrix is None:
        raise ApiProblem(404, "not_found", "Provide a valid comparison_id or PeerComparisonMatrix.")
    if matrix.comparison_mode == "us_large_banks" and matrix.bank_basis_validation_version != BANK_VALUATION_VERSION:
        raise ApiProblem(422, "invalid_request", "Bank comparison predates basis validation; run a new comparison.")

    hooks = getattr(http_request.app.state, "peer_compare_hooks", None)
    hook_dict = hooks if isinstance(hooks, Mapping) else {}
    from types import SimpleNamespace
    pseudo_req = SimpleNamespace(slot_overrides=request.slot_overrides)
    model_runner, _bindings, resolved_slots = _resolve_sec_events_runtime(
        account=account,
        request=pseudo_req,  # type: ignore[arg-type]
        http_request=http_request,
        hook_dict=hook_dict,
        budget=None,
    )
    model_name: str | None = None
    if resolved_slots is not None and hasattr(resolved_slots, "for_slot"):
        try:
            model_name = resolved_slots.for_slot("deep_reasoner").model
        except Exception:
            model_name = None
    if not model_name:
        def_prov = getattr(model_runner, "_default_provider", None)
        model_name = (
            getattr(def_prov, "model", None)
            or getattr(getattr(def_prov, "config", None), "model", None)
            or getattr(getattr(def_prov, "settings", None), "model", None)
            or os.getenv("FORESIGHTNINE_RESEARCH_LLM_MODEL")
            or os.getenv("FORESIGHTNINE_LLM_MODEL")
            or getattr(def_prov, "name", None)
        )
    return generate_peer_attribution_brief(
        matrix,
        runner=model_runner,
        slot="deep_reasoner",
        model_name=str(model_name) if model_name else None,
    )


class PeerWatchCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    primary_symbol: str = Field(min_length=1, max_length=16)
    symbols: list[str] = Field(min_length=2, max_length=6)
    topic_id: str | None = None
    metric_key: Literal[
        "peer_reverse_dcf_spread_bps",
        "peer_revenue_yoy_rank",
        "peer_fcf_margin_vs_median_pp",
        "peer_ptbv_vs_median_x",
        "peer_rotce_spread_pp",
        "peer_cet1_buffer_bps",
    ] = "peer_reverse_dcf_spread_bps"
    operator: Literal["<=", ">=", "<", ">"] = "<="
    threshold_decimal: str = "1500"
    description: str | None = Field(default=None, max_length=300)


@app.post(
    "/v2/research/peers/watch",
    response_model=FilingWatchSubscription,
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
    include_in_schema=False,
)
def upsert_peer_relative_watch(
    request: PeerWatchCreateRequest,
    http_request: Request,
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> FilingWatchSubscription:
    """Create or update a radar WatchSubscription with the 0-LLM ``peer_relative`` channel enabled."""
    account = _authenticated_account(authorization)
    prim = request.primary_symbol.strip().upper()
    syms = list(dict.fromkeys([prim, *(s.strip().upper() for s in request.symbols if s.strip())]))[:6]
    if len(syms) < 2:
        raise ApiProblem(422, "invalid_request", "At least 2 unique symbols are required.")

    # Resolve CIK via PEER_COMPANY_SNAPSHOTS cache first, then injected hooks or SEC ticker resolver
    cik_val: str | None = None
    company_name: str | None = None
    sym_ptr = PEER_COMPANY_SNAPSHOTS.get(f"sym:{prim}")
    if isinstance(sym_ptr, Mapping) and sym_ptr.get("cik"):
        cik_val = str(sym_ptr["cik"])
        snap_cached = PEER_COMPANY_SNAPSHOTS.get(f"snap:{cik10(cik_val)}")
        if isinstance(snap_cached, Mapping) and snap_cached.get("company_name"):
            company_name = str(snap_cached["company_name"])
    if cik_val is None:
        hooks = getattr(http_request.app.state, "peer_compare_hooks", None)
        hook_dict = hooks if isinstance(hooks, Mapping) else {}
        ua = os.getenv("FORESIGHTNINE_SEC_USER_AGENT") or os.getenv("SEC_EDGAR_USER_AGENT") or "ForesightNine/1.0 research@foresightnine.local"
        lim = hook_dict.get("limiter") or SecPacingLimiter.from_env()
        pol = hook_dict.get("policy") or load_fin_data_policy()
        transport = hook_dict.get("transport")
        try:
            cik_val, company_name = resolve_ticker_to_cik(
                prim, user_agent=ua, limiter=lim, policy=pol, transport=transport,
            )
        except SecPacingError as err:
            raise _handle_sec_pacing_error(err) from err
    cik_norm = cik10(cik_val)

    desc = request.description or f"{prim} 相对估值监控（健康边界 {request.metric_key} {request.operator} {request.threshold_decimal}）"
    new_trg = WatchTrigger(
        kind="metric_rule",
        description=desc,
        metric_key=request.metric_key,
        operator=request.operator,
        threshold_decimal=request.threshold_decimal,
    )

    existing_sub: FilingWatchSubscription | None = None
    for _k, s in account_items(WATCH_SUBSCRIPTIONS, account.account_id):
        if isinstance(s, FilingWatchSubscription) and s.account_id == account.account_id and s.cik == cik_norm:
            existing_sub = s
            break

    if existing_sub is not None:
        channels = list(existing_sub.watched_channels)
        if "peer_relative" not in channels:
            channels.append("peer_relative")
        prev_trgs = list(existing_sub.peer_watch_config.triggers) if existing_sub.peer_watch_config else []
        prev_trgs = [t for t in prev_trgs if t.metric_key != new_trg.metric_key]
        prev_trgs.append(new_trg)
        updated = existing_sub.model_copy(
            update={
                "enabled": True,
                "symbol": existing_sub.symbol or prim,
                "company_name": existing_sub.company_name or company_name,
                "topic_id": existing_sub.topic_id or request.topic_id,
                "watched_channels": channels,
                "peer_watch_config": PeerWatchConfig(symbols=syms, triggers=prev_trgs),
                "updated_at": lifecycle_clock.now(),
            }
        )
        WATCH_SUBSCRIPTIONS.put(updated.subscription_id, updated)
        return updated

    sub = FilingWatchSubscription(
        account_id=account.account_id,
        topic_id=request.topic_id,
        cik=cik_norm,
        symbol=prim,
        company_name=company_name,
        enabled=True,
        watched_channels=["v1_events", "earnings_delta", "governance_audit", "peer_relative"],
        peer_watch_config=PeerWatchConfig(symbols=syms, triggers=[new_trg]),
    )
    WATCH_SUBSCRIPTIONS.put(sub.subscription_id, sub)
    return sub


def _run_bank_analyze_core(
    *,
    account_id: str,
    symbol: str,
    cik: str | None = None,
    as_of: date | None = None,
    cache_only: bool = False,
    force_refresh: bool = False,
    tbvps_basis: Literal["reported_market_convention", "xbrl_standardized"] = "reported_market_convention",
    coe_pct: Decimal = Decimal("10.0"),
    terminal_g_pct: Decimal = Decimal("3.0"),
    manual_price: str | None = None,
    hook_dict: Mapping[str, Any] | None = None,
) -> BankAnalysisResponse:
    """Shared deterministic V4a bank disclosure, diagnostics & Gordon valuation pipeline."""
    t0 = monotonic()
    sym_u = symbol.strip().upper()
    hooks = hook_dict or {}
    policy = hooks.get("policy") or load_fin_data_policy()
    user_agent = os.getenv("FORESIGHTNINE_SEC_USER_AGENT") or os.getenv("SEC_EDGAR_USER_AGENT") or "ForesightNine/1.0 research@foresightnine.local"
    limiter = hooks.get("limiter") or SecPacingLimiter.from_env()
    transport = hooks.get("transport")
    stream_transport = hooks.get("stream_transport")
    snap_cache = hooks.get("snapshot_cache") if hooks.get("snapshot_cache") is not None else PEER_COMPANY_SNAPSHOTS
    bank_cache = hooks.get("bank_cache") if hooks.get("bank_cache") is not None else BANK_DISCLOSURE_SNAPSHOTS

    cik_norm = cik10(cik) if (cik and str(cik).strip().isdigit()) else None
    if callable(hooks.get("snap_loader")):
        snap = hooks["snap_loader"](cik_norm, sym_u, cache_only=cache_only)
    else:
        try:
            snap, _hit = load_or_fetch_company_snapshot(
                symbol=sym_u,
                cik=cik_norm,
                user_agent=user_agent,
                limiter=limiter,
                snapshot_cache=snap_cache,
                min_projection_version=6,
                cache_only=cache_only,
                policy=policy,
                transport=transport,
                stream_transport=stream_transport,
            )
        except SecPacingError as err:
            raise _handle_sec_pacing_error(err) from err
    if snap is None:
        raise ApiProblem(404, "not_found", f"SEC snapshot unavailable for {sym_u}.")

    qual = qualify_bank_sector_applicability(sic=snap.sic, snap=snap, as_of=as_of)
    if not qual.is_bank_v4a:
        raise ApiProblem(
            422,
            "invalid_request",
            f"Issuer {sym_u} is ineligible for V4a US Major Bank Plugin ({qual.reason}).",
            details=[
                {
                    "location": "body/symbol",
                    "message": f"{qual.reason} (is_bank_v4a=False, sic={qual.sic}, bank_subtype={qual.bank_subtype})",
                }
            ],
        )

    disc_loader = hooks.get("disclosure_loader")
    selection: dict[str, Any] = {}
    if callable(disc_loader):
        disclosure, hit = disc_loader(snap, as_of=as_of, cache_only=cache_only, force_refresh=force_refresh)
    else:
        try:
            disclosure, hit = fetch_bank_disclosure_snapshot(
                snap=snap,
                selection_status=selection,
                user_agent=user_agent,
                limiter=limiter,
                bank_cache=bank_cache,
                as_of=as_of,
                cache_only=cache_only,
                policy=policy,
                transport=transport,
                stream_transport=stream_transport,
                force_refresh=force_refresh,
            )
        except SecPacingError as err:
            raise _handle_sec_pacing_error(err) from err
    if disclosure is None:
        if selection.get("status") == "partial":
            raise ApiProblem(503, "internal_error", f"Historical SEC submissions could not be verified for {sym_u}.",
                retryable=True, details=[ErrorDetail(location="sec_edgar", message=g) for g in selection.get("gaps", [])])
        reason = selection.get("status", "bank_disclosure_unavailable")
        raise ApiProblem(404, "not_found", f"Bank disclosure snapshot unavailable for {sym_u}.",
            details=[ErrorDetail(location="sec_edgar", message=reason)])

    manual_map = {sym_u: manual_price} if manual_price else None
    if cik_norm and not manual_map:
        p_dec = None
    elif callable(hooks.get("quote_resolver")):
        p_dec, _p_dt, _p_src = hooks["quote_resolver"](sym_u, as_of)
    else:
        p_dec, _p_dt, _p_src = _resolve_peer_quote_usd(
            sym_u,
            account_id=account_id,
            as_of=as_of,
            cache_only=cache_only,
            manual_prices=manual_map,
            policy=policy,
        )
    diag = evaluate_bank_diagnostics(disclosure, as_of=as_of)
    val = evaluate_bank_valuation(
        disclosure,
        price_usd=p_dec,
        coe_pct=coe_pct,
        terminal_g_pct=terminal_g_pct,
        tbvps_basis=tbvps_basis,
        as_of=as_of,
    )
    return BankAnalysisResponse(
        symbol=disclosure.symbol,
        cik=disclosure.cik,
        qualification=qual,
        disclosure=disclosure,
        diagnostics=diag,
        valuation=val,
        cache_hit=hit,
        elapsed_ms=int((monotonic() - t0) * 1000),
    )


@app.post(
    "/v2/research/banks/analyze",
    response_model=BankAnalysisResponse,
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
    include_in_schema=False,
)
def analyze_us_major_bank(
    request: BankAnalyzeApiRequest,
    http_request: Request,
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> BankAnalysisResponse:
    """0-LLM V4a US Major Bank 5-pillar diagnostics, segment reconciliation & Gordon P/TBV engine."""
    account = _authenticated_account(authorization)
    try:
        coe_dec = Decimal(str(request.coe_pct))
        g_dec = Decimal(str(request.terminal_g_pct))
    except Exception as err:
        raise ApiProblem(422, "invalid_request", f"Invalid Gordon assumptions: {err}") from err
    if coe_dec <= g_dec:
        raise ApiProblem(422, "invalid_request", "coe_pct must be strictly greater than terminal_g_pct.")
    hooks = getattr(http_request.app.state, "bank_analysis_hooks", None)
    hook_dict = hooks if isinstance(hooks, Mapping) else {}
    return _run_bank_analyze_core(
        account_id=account.account_id,
        symbol=request.symbol,
        cik=request.cik,
        as_of=request.as_of,
        cache_only=request.cache_only,
        force_refresh=request.force_refresh,
        tbvps_basis=request.tbvps_basis,
        coe_pct=coe_dec,
        terminal_g_pct=g_dec,
        manual_price=request.manual_price,
        hook_dict=hook_dict,
    )


@app.get(
    "/v2/research/banks/segments",
    response_model=BankSegmentSnapshot,
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
    include_in_schema=False,
)
def get_us_major_bank_segments(
    http_request: Request,
    symbol: str = Query(min_length=1, max_length=16),
    cik: str | None = Query(default=None, max_length=20),
    as_of: date | None = Query(default=None),
    cache_only: bool = Query(default=False),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> BankSegmentSnapshot:
    """Return GAAP/FTE reconciled 10-Q/10-K bank segment table for qualified V4a issuers."""
    account = _authenticated_account(authorization)
    hooks = getattr(http_request.app.state, "bank_analysis_hooks", None)
    hook_dict = hooks if isinstance(hooks, Mapping) else {}
    res = _run_bank_analyze_core(
        account_id=account.account_id,
        symbol=symbol,
        cik=cik,
        as_of=as_of,
        cache_only=cache_only,
        hook_dict=hook_dict,
    )
    if res.disclosure.segments is None:
        raise ApiProblem(404, "not_found", f"Bank segment table unavailable for {res.symbol}.")
    return res.disclosure.segments


# --------------------------------------------------------------------------- V2.5 Governance, Capital Allocation & Credibility API


def _prewarm_v25_layer1_async(dossier_dict: Mapping[str, Any]) -> None:
    """Silently extract Track A guidance + prewarm 0-LLM Layer 1 snapshots when Direction A locks a dossier."""
    sym = str(dossier_dict.get("symbol") or "").strip().upper()
    cik_raw = str(dossier_dict.get("cik") or "").strip()
    if not sym or not cik_raw:
        return
    try:
        cik_norm = cik10(cik_raw)
        recs = extract_guidance_records_from_dossier(dossier_dict)
        if recs:
            upsert_guidance_ledger_records(GUIDANCE_CREDIBILITY_LEDGER, cik=cik_norm, symbol=sym, new_records=recs)
    except Exception:
        pass

    def _bg_prewarm() -> None:
        try:
            pol = load_fin_data_policy()
            ua = os.getenv("FORESIGHTNINE_SEC_USER_AGENT") or os.getenv("SEC_EDGAR_USER_AGENT") or "ForesightNine/1.0 research@foresightnine.local"
            lim = SecPacingLimiter.from_env()
            from .fin_data.adapters.sec_events.pacing import fetch_company_submissions
            subs = fetch_company_submissions(cik_norm, user_agent=ua, max_pages=0, limiter=lim, policy=pol, use_ttl_cache=True)
            load_or_fetch_company_snapshot(
                symbol=sym,
                cik=cik_norm,
                user_agent=ua,
                limiter=lim,
                snapshot_cache=PEER_COMPANY_SNAPSHOTS,
                min_projection_version=3,
                submissions=subs,
                policy=pol,
            )
            load_or_fetch_def14a_snapshots(
                cik=cik_norm,
                symbol=sym,
                user_agent=ua,
                limiter=lim,
                def14a_cache=DEF14A_FACT_SNAPSHOTS,
                submissions=subs,
                policy=pol,
            )
        except Exception:
            return

    Thread(target=_bg_prewarm, name=f"v25-prewarm-{sym}", daemon=True).start()


class GovernanceAuditApiRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(min_length=1, max_length=16)
    cik: str | None = Field(default=None, max_length=20)
    as_of: date | None = None
    cache_only: bool = False


class GovernanceCdaBriefApiRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(min_length=1, max_length=16)
    cik: str | None = Field(default=None, max_length=20)
    as_of: date | None = None
    force_refresh: bool = False
    slot_overrides: dict[str, str] | None = None


class GuidanceBackfillApiRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(min_length=1, max_length=16)
    cik: str | None = Field(default=None, max_length=20)
    max_quarters: int = Field(default=6, ge=1, le=8)
    slot_overrides: dict[str, str] | None = None


class GuidanceBackfillApiResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cik: str
    symbol: str
    extracted_records: int
    tokens_used: int
    open_gaps: list[str] = Field(default_factory=list)
    guidance_credibility: GuidanceCredibilityAudit


def _run_v25_layer1_audit(
    *,
    account_id: str,
    symbol: str,
    cik: str | None,
    as_of: date | None,
    cache_only: bool,
    hook_dict: Mapping[str, Any],
) -> tuple[GovernanceAuditReport | None, Def14aFactSnapshot | None]:
    t0 = monotonic()
    sym_u = symbol.strip().upper()
    policy = load_fin_data_policy()
    ua = os.getenv("FORESIGHTNINE_SEC_USER_AGENT") or os.getenv("SEC_EDGAR_USER_AGENT") or "ForesightNine/1.0 research@foresightnine.local"
    limiter = hook_dict.get("limiter") or SecPacingLimiter.from_env()
    transport = hook_dict.get("transport")
    stream_transport = hook_dict.get("stream_transport")

    cik_norm: str | None = cik10(cik) if cik else None
    if cik_norm is None and not cache_only:
        resolved, _name = resolve_ticker_to_cik(sym_u, user_agent=ua, limiter=limiter, policy=policy, transport=transport)
        cik_norm = cik10(resolved)

    subs = None
    if not cache_only and cik_norm is not None:
        from .fin_data.adapters.sec_events.pacing import fetch_company_submissions
        subs = fetch_company_submissions(
            cik_norm,
            user_agent=ua,
            max_pages=0,
            limiter=limiter,
            policy=policy,
            transport=transport,
            stream_transport=stream_transport,
            use_ttl_cache=True,
        )

    snap, _hit = load_or_fetch_company_snapshot(
        symbol=sym_u,
        cik=cik_norm,
        user_agent=ua,
        limiter=limiter,
        snapshot_cache=PEER_COMPANY_SNAPSHOTS,
        cache_only=cache_only,
        min_projection_version=3,
        submissions=subs,
        transport=transport,
        stream_transport=stream_transport,
        policy=policy,
    )
    if snap is None:
        return None, None

    d_latest, d_prior = load_or_fetch_def14a_snapshots(
        cik=snap.cik,
        symbol=sym_u,
        user_agent=ua,
        limiter=limiter,
        def14a_cache=DEF14A_FACT_SNAPSHOTS,
        submissions=subs,
        as_of=as_of,
        cache_only=cache_only,
        policy=policy,
        transport=transport,
        stream_transport=stream_transport,
    )
    raw_gl = GUIDANCE_CREDIBILITY_LEDGER.get(f"gcl:{snap.cik}")
    g_ledger = GuidanceCredibilityLedger.model_validate(raw_gl) if isinstance(raw_gl, Mapping) else None

    if "quote_resolver" in hook_dict and callable(hook_dict["quote_resolver"]):
        p_dec, _p_date, _p_src = hook_dict["quote_resolver"](sym_u, as_of)
    else:
        p_dec, _p_date, _p_src = _resolve_peer_quote_usd(
            sym_u,
            account_id=account_id,
            as_of=as_of,
            cache_only=cache_only,
            manual_prices=None,
            policy=policy,
        )

    report = assemble_governance_audit_report(
        snap=snap,
        def14a_latest=d_latest,
        def14a_prior=d_prior,
        guidance_ledger=g_ledger,
        price_usd=p_dec,
        as_of=as_of,
        elapsed_ms=int((monotonic() - t0) * 1000),
    )
    return report, d_latest


@app.post(
    "/v2/research/governance/audit",
    response_model=GovernanceAuditReport | None,
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
    include_in_schema=False,
)
def run_governance_audit(
    request: GovernanceAuditApiRequest,
    http_request: Request,
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> GovernanceAuditReport | None:
    """Layer 1 (0-LLM) V2.5 Governance, Capital Allocation & Guidance Credibility audit."""
    account = _authenticated_account(authorization)
    hooks = getattr(http_request.app.state, "governance_audit_hooks", None)
    hook_dict = hooks if isinstance(hooks, Mapping) else {}
    try:
        report, _d_latest = _run_v25_layer1_audit(
            account_id=account.account_id,
            symbol=request.symbol,
            cik=request.cik,
            as_of=request.as_of,
            cache_only=request.cache_only,
            hook_dict=hook_dict,
        )
    except SecPacingError as err:
        raise _handle_sec_pacing_error(err) from err
    if report is None and not request.cache_only:
        raise ApiProblem(404, "not_found", f"Could not load SEC governance facts for {request.symbol}.")
    return report


@app.post(
    "/v2/research/governance/audit/cda-brief",
    response_model=CdaAttributionBrief,
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
    include_in_schema=False,
)
def generate_governance_cda_brief(
    request: GovernanceCdaBriefApiRequest,
    http_request: Request,
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> CdaAttributionBrief:
    """Layer 2 on-demand DEF 14A CD&A attribution brief with built-in Skeptic & dual server verification."""
    account = _authenticated_account(authorization)
    hooks = getattr(http_request.app.state, "governance_audit_hooks", None)
    hook_dict = hooks if isinstance(hooks, Mapping) else {}
    report, d_latest = _run_v25_layer1_audit(
        account_id=account.account_id,
        symbol=request.symbol,
        cik=request.cik,
        as_of=request.as_of,
        cache_only=False,
        hook_dict=hook_dict,
    )
    if report is None:
        raise ApiProblem(404, "not_found", f"Could not load Layer 1 governance audit for {request.symbol}.")

    accn = report.incentive_governance.latest_accession or "none"
    cache_key = f"cda:{report.cik}:{accn}:{report.rules_sha256}:v2.5.1"
    if not request.force_refresh:
        cached = GOVERNANCE_L2_CACHE.get(cache_key)
        if isinstance(cached, Mapping):
            return CdaAttributionBrief.model_validate(cached)

    # Fetch DEF 14A primary HTML (<= 8MB) and stream-strip to plain text immediately
    cda_text = str(hook_dict.get("cda_excerpt") or "")
    if not cda_text and d_latest is not None and d_latest.primary_doc_url:
        try:
            from .fin_data.adapters.sec_events.pacing import sec_get_text
            from .research_governance_audit import _MAX_DEF14A_HTML_BYTES, _strip_html_to_text
            ua = os.getenv("FORESIGHTNINE_SEC_USER_AGENT") or os.getenv("SEC_EDGAR_USER_AGENT") or "ForesightNine/1.0 research@foresightnine.local"
            raw_html, _sha, _ct = sec_get_text(
                d_latest.primary_doc_url,
                category="filings",
                user_agent=ua,
                limiter=hook_dict.get("limiter") or SecPacingLimiter.from_env(),
                policy=load_fin_data_policy(),
                max_bytes=_MAX_DEF14A_HTML_BYTES,
                transport=hook_dict.get("transport"),
                stream_transport=hook_dict.get("stream_transport"),
            )
            cda_text = _strip_html_to_text(raw_html)
            del raw_html
        except Exception:
            cda_text = ""

    from types import SimpleNamespace
    pseudo_req = SimpleNamespace(slot_overrides=request.slot_overrides)
    model_runner, _bindings, resolved_slots = _resolve_sec_events_runtime(
        account=account,
        request=pseudo_req,  # type: ignore[arg-type]
        http_request=http_request,
        hook_dict=hook_dict,
        budget=None,
    )
    model_name: str | None = None
    if resolved_slots is not None and hasattr(resolved_slots, "for_slot"):
        try:
            model_name = resolved_slots.for_slot("deep_reasoner").model
        except Exception:
            model_name = None
    if not model_name:
        def_prov = getattr(model_runner, "_default_provider", None)
        model_name = (
            getattr(def_prov, "model", None)
            or getattr(getattr(def_prov, "config", None), "model", None)
            or os.getenv("FORESIGHTNINE_RESEARCH_LLM_MODEL")
            or os.getenv("FORESIGHTNINE_LLM_MODEL")
            or getattr(def_prov, "name", None)
        )

    brief = generate_cda_attribution_brief(
        report,
        cda_excerpt=cda_text,
        runner=model_runner,
        model_name=str(model_name) if model_name else None,
    )
    GOVERNANCE_L2_CACHE.put(cache_key, brief.model_dump(mode="json"))
    return brief


@app.post(
    "/v2/research/governance/guidance/backfill",
    response_model=GuidanceBackfillApiResponse,
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
    include_in_schema=False,
)
def backfill_governance_guidance(
    request: GuidanceBackfillApiRequest,
    http_request: Request,
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> GuidanceBackfillApiResponse:
    """Track B on-demand 6-quarter 8-K Item 2.02 Exhibit 99.1 guidance backfill (1 LLM call + quote gate)."""
    account = _authenticated_account(authorization)
    hooks = getattr(http_request.app.state, "governance_audit_hooks", None)
    hook_dict = hooks if isinstance(hooks, Mapping) else {}
    sym_u = request.symbol.strip().upper()
    policy = load_fin_data_policy()
    ua = os.getenv("FORESIGHTNINE_SEC_USER_AGENT") or os.getenv("SEC_EDGAR_USER_AGENT") or "ForesightNine/1.0 research@foresightnine.local"
    limiter = hook_dict.get("limiter") or SecPacingLimiter.from_env()

    cik_norm = cik10(request.cik) if request.cik else cik10(
        resolve_ticker_to_cik(sym_u, user_agent=ua, limiter=limiter, policy=policy, transport=hook_dict.get("transport"))[0]
    )

    releases: list[tuple[str, str, str]] = list(hook_dict.get("releases") or [])
    if not releases:
        from .fin_data.adapters.sec_events.pacing import fetch_company_submissions, sec_get_json, sec_get_text
        from .research_governance_audit import _MAX_8K_EX991_BYTES, _strip_html_to_text
        subs = fetch_company_submissions(cik_norm, user_agent=ua, max_pages=0, limiter=limiter, policy=policy, use_ttl_cache=True)
        rows_8k = [
            r for r in subs.rows
            if r.form.upper() in ("8-K", "8-K/A") and any("2.02" in str(it) for it in (r.items or ()))
        ][: request.max_quarters]
        cik_int = str(int(cik_norm))
        for r in rows_8k:
            acc_nodash = r.accession.replace("-", "")
            base_dir = f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{acc_nodash}"
            ex_url = f"{base_dir}/{r.primary_document}" if r.primary_document else None
            try:
                idx_doc, _ = sec_get_json(f"{base_dir}/index.json", category="filings", user_agent=ua, limiter=limiter, policy=policy)
                items = ((idx_doc or {}).get("directory") or {}).get("item") or []
                cand_html: list[tuple[int, int, str]] = []
                prim_low = str(r.primary_document or "").lower()
                for it in items:
                    nm = str(it.get("name") or "")
                    nl = nm.lower()
                    if not nl.endswith((".htm", ".html")):
                        continue
                    if "index" in nl or "header" in nl or nl == prim_low or re.fullmatch(r"r\d+\.htm", nl):
                        continue
                    sz = int(it.get("size") or 0) if str(it.get("size") or "").isdigit() else 0
                    if re.search(r"(?:ex|exhibit)[-_.]?99[-_.]?1|99[-_.]?1|ex99", nl):
                        prio = 0
                    elif re.search(r"(?:q[1-4]fy\d+pr|pr\.htm|press|earningsrelease|release)", nl):
                        prio = 1
                    elif "cfo" in nl or "supplement" in nl:
                        prio = 3
                    else:
                        prio = 2
                    cand_html.append((prio, -sz, nm))
                if cand_html:
                    cand_html.sort()
                    ex_url = f"{base_dir}/{cand_html[0][2]}"
            except Exception:
                pass
            if not ex_url:
                continue
            try:
                raw_txt, _sha, _ct = sec_get_text(ex_url, category="filings", user_agent=ua, limiter=limiter, policy=policy, max_bytes=_MAX_8K_EX991_BYTES)
                plain = _strip_html_to_text(raw_txt)
                del raw_txt
                if plain:
                    releases.append((r.accession, r.filed_at.isoformat(), plain))
            except Exception:
                continue

    from types import SimpleNamespace
    pseudo_req = SimpleNamespace(slot_overrides=request.slot_overrides)
    model_runner, _bindings, _resolved_slots = _resolve_sec_events_runtime(
        account=account,
        request=pseudo_req,  # type: ignore[arg-type]
        http_request=http_request,
        hook_dict=hook_dict,
        budget=None,
    )
    recs, tokens, gaps = backfill_guidance_from_8k_releases(
        cik=cik_norm,
        symbol=sym_u,
        releases=releases,
        runner=model_runner,
        ledger_repo=GUIDANCE_CREDIBILITY_LEDGER,
    )
    raw_gl = GUIDANCE_CREDIBILITY_LEDGER.get(f"gcl:{cik_norm}")
    g_ledger = GuidanceCredibilityLedger.model_validate(raw_gl) if isinstance(raw_gl, Mapping) else None
    raw_snap = PEER_COMPANY_SNAPSHOTS.get(f"snap:{cik_norm}")
    from .research_peer_compare import PeerCompanySnapshot
    snap_obj = PeerCompanySnapshot.model_validate(raw_snap) if isinstance(raw_snap, Mapping) else None
    rules, _sha, _comp = load_v25_governance_rules()
    gc_audit = evaluate_guidance_credibility(g_ledger, rules=rules, snap=snap_obj)
    return GuidanceBackfillApiResponse(
        cik=cik_norm,
        symbol=sym_u,
        extracted_records=len(recs),
        tokens_used=tokens,
        open_gaps=gaps,
        guidance_credibility=gc_audit,
    )


# --------------------------------------------------------------------------- V3a Call Verification & Collision Engine API


class CallAuditPreviewApiRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    source_ids: list[str] = Field(min_length=1, max_length=20)
    topic_id: str | None = Field(default=None, max_length=120)


class CallAuditRunApiRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    source_ids: list[str] = Field(min_length=1, max_length=20)
    topic_id: str | None = Field(default=None, max_length=120)
    entity_key: str | None = Field(default=None, max_length=80)
    symbol: str | None = Field(default=None, max_length=32)
    cik: str | None = Field(default=None, pattern=r"^\d{1,10}$")
    fiscal_year: int | None = Field(default=None, ge=2000, le=2050)
    fiscal_quarter: int | None = Field(default=None, ge=1, le=4)
    as_of: date | None = None
    slot_overrides: dict[str, Any] | None = None
    force_refresh: bool = False
    retry_lane: Literal["remarks", "qa"] | None = None


class CallAuditCommitmentPatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entity_key: str = Field(min_length=1, max_length=80)
    muted: bool


class CallAuditEntityMergeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    source_entity_key: str = Field(min_length=1, max_length=80)
    target_entity_key: str = Field(min_length=1, max_length=80)
    aliases: list[str] = Field(default_factory=list, max_length=20)


class CallAuditCheckFilingsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    topic_id: str | None = Field(default=None, max_length=120)
    entity_keys: list[str] | None = Field(default=None, max_length=10)
    force: bool = False
    async_dispatch: bool = False


class CallAuditOperationView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    operation_id: str
    status: Literal["queued", "running", "completed", "failed", "cancelled"]
    entity_key: str | None = None
    topic_id: str | None = None
    stage: str | None = None
    stages: list[dict[str, Any]] = Field(default_factory=list)
    report: dict[str, Any] | None = None
    ledger: dict[str, Any] | None = None
    markdown: str | None = None
    error: str | None = None
    updated_at: str | None = None


_CALL_AUDIT_OP_ENDPOINT = "/v1/research/call-audit/run"


_V3A_FAST_REPORT_CACHE_LOCK = RLock()
_V3A_FAST_REPORT_CACHE: dict[tuple[Any, ...], tuple[float, dict[str, Any]]] = {}
_V3A_FAST_REPORT_CACHE_MAX = 128


def _v3a_fast_cache_ttl_seconds() -> float:
    raw = os.environ.get("FORESIGHTNINE_V3A_FAST_CACHE_TTL_SECONDS", "900").strip()
    try:
        return max(0.0, float(raw))
    except ValueError:
        return 900.0


def _v3a_fast_cache_get(key: tuple[Any, ...]) -> dict[str, Any] | None:
    ttl = _v3a_fast_cache_ttl_seconds()
    if ttl <= 0:
        return None
    now = monotonic()
    with _V3A_FAST_REPORT_CACHE_LOCK:
        entry = _V3A_FAST_REPORT_CACHE.get(key)
        if entry is None:
            return None
        ts, payload = entry
        if (now - ts) > ttl:
            _V3A_FAST_REPORT_CACHE.pop(key, None)
            return None
        return payload


def _v3a_fast_cache_put(key: tuple[Any, ...], payload: dict[str, Any]) -> None:
    ttl = _v3a_fast_cache_ttl_seconds()
    if ttl <= 0:
        return
    with _V3A_FAST_REPORT_CACHE_LOCK:
        if len(_V3A_FAST_REPORT_CACHE) >= _V3A_FAST_REPORT_CACHE_MAX and key not in _V3A_FAST_REPORT_CACHE:
            oldest = next(iter(_V3A_FAST_REPORT_CACHE))
            _V3A_FAST_REPORT_CACHE.pop(oldest, None)
        _V3A_FAST_REPORT_CACHE[key] = (monotonic(), payload)


def _v3a_fast_cache_invalidate(*, account_id: str | None = None, entity_key: str | None = None) -> None:
    with _V3A_FAST_REPORT_CACHE_LOCK:
        if account_id is None and entity_key is None:
            _V3A_FAST_REPORT_CACHE.clear()
            return
        drop = [
            k
            for k in _V3A_FAST_REPORT_CACHE
            if (account_id is None or k[0] == account_id) and (entity_key is None or k[1] == entity_key)
        ]
        for k in drop:
            _V3A_FAST_REPORT_CACHE.pop(k, None)


def _v3a_account_alias_map(account_id: str) -> dict[str, str]:
    raw = V3A_ENTITY_ALIASES.get(f"v3a_alias:{account_id}")
    if isinstance(raw, Mapping) and isinstance(raw.get("aliases"), Mapping):
        return {str(k): str(v) for k, v in raw["aliases"].items()}
    return {}


def _v3a_resolve_sources_for_account(account_id: str, source_ids: Sequence[str]) -> list[ResearchSource]:
    dedup_ids: list[str] = []
    seen: set[str] = set()
    for sid in source_ids:
        s = str(sid or "").strip()
        if not s or s in seen:
            continue
        seen.add(s)
        dedup_ids.append(s)
    if not dedup_ids:
        return []
    found_map = {src.source_id: src for src in research_sources.get_many(account_id, dedup_ids)}
    return [found_map[sid] for sid in dedup_ids if sid in found_map]


def _v3a_sec_loaders(
    *,
    cache_only: bool,
    hook_dict: Mapping[str, Any] | None = None,
) -> tuple[Any, Any, Any, Any]:
    """Build SEC snapshot/submissions, 64KB streaming 10-Q redline, capital allocation & V2.5 credibility loaders."""
    from .fin_data.adapters.sec_events.pacing import fetch_company_submissions
    from .research_call_collision import compute_streaming_10q_redline
    from .research_peer_compare import PeerCompanySnapshot, load_or_fetch_company_snapshot

    hooks = hook_dict or {}
    pol = load_fin_data_policy()
    ua = os.getenv("FORESIGHTNINE_SEC_USER_AGENT") or os.getenv("SEC_EDGAR_USER_AGENT") or "ForesightNine/1.0 research@foresightnine.local"
    lim = hooks.get("limiter") or SecPacingLimiter.from_env()
    transport = hooks.get("transport")
    stream_transport = hooks.get("stream_transport")

    def _snap_loader(cik_in: str | None, sym_in: str | None) -> tuple[PeerCompanySnapshot | None, Mapping[str, Any] | None]:
        if callable(hooks.get("snap_loader")):
            return hooks["snap_loader"](cik_in, sym_in)
        cik_norm = cik10(cik_in) if (cik_in and str(cik_in).isdigit()) else None
        if cik_norm is None and sym_in:
            # First check O(1) sym pointer in cache (zero network on cache_only!)
            sym_ptr = PEER_COMPANY_SNAPSHOTS.get(f"sym:{sym_in.strip().upper()}")
            if isinstance(sym_ptr, Mapping) and sym_ptr.get("cik"):
                cik_norm = cik10(sym_ptr["cik"])
            elif not cache_only:
                try:
                    cik_norm = cik10(
                        resolve_ticker_to_cik(
                            sym_in.strip().upper(),
                            user_agent=ua,
                            limiter=lim,
                            policy=pol,
                            transport=transport,
                        )[0]
                    )
                except Exception:
                    return None, None
        if cik_norm is None:
            return None, None
        if cache_only:
            raw_snap = PEER_COMPANY_SNAPSHOTS.get(f"snap:{cik_norm}")
            if isinstance(raw_snap, Mapping):
                try:
                    return PeerCompanySnapshot.model_validate(raw_snap), None
                except Exception:
                    return None, None
            return None, None
        try:
            subs = fetch_company_submissions(
                cik_norm,
                user_agent=ua,
                max_pages=0,
                limiter=lim,
                policy=pol,
                transport=transport,
                use_ttl_cache=True,
            )
            snap, _hit = load_or_fetch_company_snapshot(
                symbol=(sym_in or "").strip().upper() or cik_norm,
                cik=cik_norm,
                user_agent=ua,
                limiter=lim,
                snapshot_cache=PEER_COMPANY_SNAPSHOTS,
                min_projection_version=6,
                submissions=subs,
                policy=pol,
                transport=transport,
                stream_transport=stream_transport,
            )
            subs_columnar: dict[str, Any] = {
                "filings": {
                    "recent": {
                        "form": [r.form for r in subs.rows],
                        "accessionNumber": [r.accession for r in subs.rows],
                        "filingDate": [r.filed_at.isoformat() for r in subs.rows],
                        "reportDate": [r.period_of_report.isoformat() if r.period_of_report else "" for r in subs.rows],
                        "primaryDocument": [r.primary_document or "" for r in subs.rows],
                    }
                }
            }
            return snap, subs_columnar
        except Exception:
            raw_snap = PEER_COMPANY_SNAPSHOTS.get(f"snap:{cik_norm}")
            if isinstance(raw_snap, Mapping):
                try:
                    return PeerCompanySnapshot.model_validate(raw_snap), None
                except Exception:
                    pass
            return None, None

    def _redline_loader(
        cik_in: str,
        subs_doc: Mapping[str, Any] | None,
        call_date_iso: str | None,
        as_of_in: date | None = None,
    ) -> tuple[list[dict[str, Any]], str | None, str | None]:
        if callable(hooks.get("redline_loader")):
            try:
                return hooks["redline_loader"](cik_in, subs_doc, call_date_iso, as_of_in)
            except TypeError:
                return hooks["redline_loader"](cik_in, subs_doc, call_date_iso)
        if cache_only or not isinstance(subs_doc, Mapping):
            return [], None, None
        recent = (subs_doc.get("filings") or {}).get("recent") if isinstance(subs_doc.get("filings"), Mapping) else None
        if not isinstance(recent, Mapping):
            return [], None, None
        forms = recent.get("form") or []
        accns = recent.get("accessionNumber") or []
        docs = recent.get("primaryDocument") or []
        filed_dates = recent.get("filingDate") or []
        cutoffs: list[str] = []
        if isinstance(call_date_iso, str) and len(call_date_iso.strip()) >= 10:
            try:
                cutoffs.append((date.fromisoformat(call_date_iso.strip()[:10]) + timedelta(days=45)).isoformat())
            except ValueError:
                pass
        if as_of_in is not None:
            cutoffs.append(as_of_in.isoformat())
        eff_cutoff: str | None = min(cutoffs) if cutoffs else None
        periodic = [
            (
                str(forms[i]).upper(),
                str(accns[i]),
                str(docs[i]),
                str(filed_dates[i])[:10] if i < len(filed_dates) and filed_dates[i] else "",
            )
            for i in range(min(len(forms), len(accns), len(docs)))
            if str(forms[i]).upper() in ("10-Q", "10-K") and str(docs[i]).strip()
        ]
        # Strict point-in-time anti-lookahead guard: NEVER fall back to future filings when <2 anchored filings exist!
        if eff_cutoff:
            periodic = [p for p in periodic if p[3] and p[3] <= eff_cutoff]
        if len(periodic) < 2:
            return [], None, None
        cur_form, cur_accn, cur_doc, _cur_f = periodic[0]
        # Strict same-form pairing: 10-K diffs prior 10-K; 10-Q diffs prior 10-Q (eliminates cross-form false yellows!)
        pri_hit = next((p for p in periodic[1:] if p[0] == cur_form), None)
        if pri_hit is None:
            return [], None, None
        pri_form, pri_accn, pri_doc, _pri_f = pri_hit
        try:
            added = compute_streaming_10q_redline(
                cik=cik_in,
                current_accession=cur_accn,
                current_primary_doc=cur_doc,
                prior_accession=pri_accn,
                prior_primary_doc=pri_doc,
                current_form=cur_form,
                prior_form=pri_form,
                user_agent=ua,
                limiter=lim,
                policy=pol,
                transport=transport,
                cache_repo=SEC_10Q_REDLINE_CACHE,
            )
            return added, cur_accn, pri_accn
        except Exception as exc_rl:
            logging.getLogger("foresightnine.v3a").warning(
                "v3a_redline_loader_failed cik=%s cur=%s pri=%s exc=%s:%s",
                cik_in, cur_accn, pri_accn, type(exc_rl).__name__, str(exc_rl)[:160],
            )
            return [], None, None

    def _cap_alloc_loader(cik_in: str) -> Mapping[str, Any] | None:
        raw_snap = PEER_COMPANY_SNAPSHOTS.get(f"snap:{cik10(cik_in)}")
        if not isinstance(raw_snap, Mapping):
            return None
        try:
            snap_obj = PeerCompanySnapshot.model_validate(raw_snap)
            rules_v25, _sha, _comp = load_v25_governance_rules()
            ca = compute_capital_allocation_audit(snap_obj, rules=rules_v25)
            return {
                "overall_light": ca.quality_light,
                "headline": (
                    f"3Y Net Dilution {ca.net_diluted_share_change_3y_pct}% | SBC/FCF {ca.sbc_pct_of_fcf}% | "
                    f"Buyback/SBC {ca.buyback_to_sbc_ratio}x | FakeBuyback={ca.fake_buyback_flag}"
                ),
            }
        except Exception:
            return None

    def _v25_cred_loader(cik_in: str) -> list[dict[str, Any]]:
        raw_gl = GUIDANCE_CREDIBILITY_LEDGER.get(f"gcl:{cik10(cik_in)}")
        if not isinstance(raw_gl, Mapping):
            return []
        recs = raw_gl.get("records")
        return [dict(r) for r in recs if isinstance(r, Mapping)] if isinstance(recs, list) else []

    return _snap_loader, _redline_loader, _cap_alloc_loader, _v25_cred_loader


def _v3a_bank_disclosure_loader(
    *,
    cache_only: bool,
    hook_dict: Mapping[str, Any] | None = None,
) -> Any:
    """Build V4a BankDisclosureSnapshot loader for V3a Track 1 segment call collision."""
    hooks = hook_dict or {}
    if callable(hooks.get("bank_disclosure_loader")):
        return hooks["bank_disclosure_loader"]
    pol = load_fin_data_policy()
    ua = os.getenv("FORESIGHTNINE_SEC_USER_AGENT") or os.getenv("SEC_EDGAR_USER_AGENT") or "ForesightNine/1.0 research@foresightnine.local"
    lim = hooks.get("limiter") or SecPacingLimiter.from_env()
    transport = hooks.get("transport")
    stream_transport = hooks.get("stream_transport")

    def _loader(snap: Any, submissions: Mapping[str, Any] | None, as_of_in: date | None) -> BankDisclosureSnapshot | None:
        if snap is None:
            return None
        disc, _hit = fetch_bank_disclosure_snapshot(
            snap=snap,
            user_agent=ua,
            limiter=lim,
            bank_cache=BANK_DISCLOSURE_SNAPSHOTS,
            submissions=submissions,
            as_of=as_of_in,
            cache_only=cache_only,
            policy=pol,
            transport=transport,
            stream_transport=stream_transport,
        )
        return disc

    return _loader


def _extract_reg_g_tables_markdown(raw_html: str, *, max_tables: int = 2, max_chars: int = 1200) -> list[str]:
    """Stdlib HTMLParser extraction of Reg-G GAAP-to-Non-GAAP reconciliation tables (reference only, never auto-red!)."""
    from html.parser import HTMLParser

    class _RegGTableParser(HTMLParser):
        def __init__(self) -> None:
            super().__init__()
            self.tables: list[list[list[str]]] = []
            self._in_table = False
            self._in_row = False
            self._in_cell = False
            self._cur_table: list[list[str]] = []
            self._cur_row: list[str] = []
            self._cell_parts: list[str] = []

        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            t = tag.lower()
            if t == "table" and not self._in_table:
                self._in_table = True
                self._cur_table = []
            elif t == "tr" and self._in_table:
                self._in_row = True
                self._cur_row = []
            elif t in ("td", "th") and self._in_row:
                self._in_cell = True
                self._cell_parts = []

        def handle_data(self, data: str) -> None:
            if self._in_cell:
                self._cell_parts.append(data)

        def handle_endtag(self, tag: str) -> None:
            t = tag.lower()
            if t in ("td", "th") and self._in_cell:
                self._in_cell = False
                cell = re.sub(r"\s+", " ", "".join(self._cell_parts)).strip()
                self._cur_row.append(cell[:120])
            elif t == "tr" and self._in_row:
                self._in_row = False
                if any(c for c in self._cur_row):
                    self._cur_table.append(self._cur_row[:10])
            elif t == "table" and self._in_table:
                self._in_table = False
                if 2 <= len(self._cur_table) <= 40:
                    self.tables.append(self._cur_table)

    if not raw_html:
        return []
    parser = _RegGTableParser()
    try:
        parser.feed(raw_html[:512_000])
    except Exception:
        pass
    out: list[str] = []
    for tbl in parser.tables:
        flat = " ".join(" ".join(r) for r in tbl).casefold()
        if not ("non-gaap" in flat or "reconciliation" in flat):
            continue
        if not ("gaap" in flat and re.search(r"\d", flat)):
            continue
        md_rows = [" | ".join(c for c in r if c) for r in tbl[:18]]
        md_str = "\n".join(r for r in md_rows if r)[:max_chars]
        if md_str:
            out.append(md_str)
        if len(out) >= max_tables:
            break
    return out


def _v3a_aux_loaders(
    *,
    cache_only: bool,
    hook_dict: Mapping[str, Any] | None = None,
) -> tuple[Any, Any]:
    """Build optional 8-K Ex-99.1 (Zone C dedup + Reg-G reference) & R*.htm footnote fallback loaders."""
    hooks = hook_dict or {}
    pol = load_fin_data_policy()
    ua = os.getenv("FORESIGHTNINE_SEC_USER_AGENT") or os.getenv("SEC_EDGAR_USER_AGENT") or "ForesightNine/1.0 research@foresightnine.local"
    lim = hooks.get("limiter") or SecPacingLimiter.from_env()
    transport = hooks.get("transport")

    def _eight_k_loader(cik_in: str, subs_doc: Mapping[str, Any] | None, call_date_iso: str | None) -> tuple[str | None, list[str]]:
        if callable(hooks.get("eight_k_loader")):
            return hooks["eight_k_loader"](cik_in, subs_doc, call_date_iso)
        if cache_only or not isinstance(subs_doc, Mapping):
            return None, []
        recent = (subs_doc.get("filings") or {}).get("recent") if isinstance(subs_doc.get("filings"), Mapping) else None
        if not isinstance(recent, Mapping):
            return None, []
        forms = recent.get("form") or []
        accns = recent.get("accessionNumber") or []
        fdates = recent.get("filingDate") or []
        pdocs = recent.get("primaryDocument") or []
        target_dt: date | None = None
        if isinstance(call_date_iso, str) and len(call_date_iso.strip()) >= 10:
            try:
                target_dt = date.fromisoformat(call_date_iso.strip()[:10])
            except ValueError:
                target_dt = None
        chosen: tuple[str, str] | None = None
        for i in range(min(len(forms), len(accns), len(fdates))):
            if str(forms[i]).upper() not in ("8-K", "8-K/A"):
                continue
            f_str = str(fdates[i])[:10]
            if target_dt is not None and f_str:
                try:
                    fd = date.fromisoformat(f_str)
                    if abs((fd - target_dt).days) > 7:
                        continue
                except ValueError:
                    continue
            chosen = (str(accns[i]), str(pdocs[i]) if i < len(pdocs) else "")
            break
        if chosen is None:
            return None, []
        accn_val, prim_doc = chosen
        try:
            from .fin_data.adapters.sec_events.pacing import sec_get_json, sec_get_text
            from .research_governance_audit import _MAX_8K_EX991_BYTES, _strip_html_to_text

            cik_int = str(int(cik10(cik_in)))
            acc_nodash = accn_val.replace("-", "")
            base_dir = f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{acc_nodash}"
            ex_url = f"{base_dir}/{prim_doc}" if prim_doc else None
            try:
                idx_doc, _ = sec_get_json(f"{base_dir}/index.json", category="filings", user_agent=ua, limiter=lim, policy=pol, transport=transport)
                items = ((idx_doc or {}).get("directory") or {}).get("item") or []
                cand_html: list[tuple[int, int, str]] = []
                prim_low = prim_doc.lower()
                for it in items:
                    nm = str(it.get("name") or "")
                    nl = nm.lower()
                    if not nl.endswith((".htm", ".html")):
                        continue
                    if "index" in nl or "header" in nl or nl == prim_low or re.fullmatch(r"r\d+\.htm", nl):
                        continue
                    sz = int(it.get("size") or 0) if str(it.get("size") or "").isdigit() else 0
                    if re.search(r"(?:ex|exhibit)[-_.]?99[-_.]?1|99[-_.]?1|ex99", nl):
                        prio = 0
                    elif re.search(r"(?:q[1-4]fy\d+pr|pr\.htm|press|earningsrelease|release)", nl):
                        prio = 1
                    elif "cfo" in nl or "supplement" in nl:
                        prio = 3
                    else:
                        prio = 2
                    cand_html.append((prio, -sz, nm))
                if cand_html:
                    cand_html.sort()
                    ex_url = f"{base_dir}/{cand_html[0][2]}"
            except Exception:
                pass
            if not ex_url:
                return None, []
            raw_html, _sha, _ct = sec_get_text(
                ex_url,
                category="filings",
                user_agent=ua,
                limiter=lim,
                policy=pol,
                transport=transport,
                max_bytes=_MAX_8K_EX991_BYTES,
            )
            reg_g = _extract_reg_g_tables_markdown(raw_html)
            plain = _strip_html_to_text(raw_html)
            del raw_html
            return (plain or None), reg_g
        except Exception:
            return None, []

    def _footnote_fallback_loader(
        cik_in: str,
        accn_in: str,
        keywords: Sequence[str] | None = None,
    ) -> list[dict[str, Any]]:
        if callable(hooks.get("footnote_fallback_loader")):
            try:
                return hooks["footnote_fallback_loader"](cik_in, accn_in, keywords=keywords)
            except TypeError:
                return hooks["footnote_fallback_loader"](cik_in, accn_in)
        if cache_only:
            return []
        try:
            from .research_call_collision import fetch_footnote_fallback_tables

            kw_args = (
                tuple(keywords)
                if keywords
                else (
                    "remaining performance",
                    "commitment",
                    "purchase obligation",
                    "deferred revenue",
                    "contract",
                    "segment",
                    "disaggregated revenue",
                    "backlog",
                )
            )
            return fetch_footnote_fallback_tables(
                cik=cik10(cik_in),
                accession=accn_in,
                keywords=kw_args,
                max_tables=4,
                user_agent=ua,
                limiter=lim,
                policy=pol,
                transport=transport,
                cache_repo=SEC_10Q_REDLINE_CACHE,
            )
        except Exception as exc_fn:
            logging.getLogger("foresightnine.v3a").warning(
                "v3a_footnote_loader_failed cik=%s accn=%s exc=%s:%s",
                cik_in, accn_in, type(exc_fn).__name__, str(exc_fn)[:160],
            )
            return []

    return _eight_k_loader, _footnote_fallback_loader


def _resolve_v3a_runtime_for_account_id(
    account_id: str,
    *,
    slot_overrides: Mapping[str, Any] | None = None,
    hook_dict: Mapping[str, Any] | None = None,
    cancel_event: Any = None,
) -> tuple[Any, Any]:
    """Request-less per-account Layer 2 runner resolver (safe for HTTP routes & background sweeps)."""
    hooks = hook_dict or {}
    if hooks.get("model_runner") is not None:
        return hooks["model_runner"], hooks.get("slot_binding")
    try:
        primary_provider, is_personal, _resolved_cfg = _model_provider_for_account_id(account_id, research=True)
        settings, config = model_settings.runtime_configuration(account_id)
    except Exception:
        return None, None
    stored_slots = model_settings.model_slots(account_id)
    primary_profile = model_settings.primary_slot_profile(account_id)
    if not is_personal and primary_profile is None:
        primary_profile = _platform_primary_slot_profile(primary_provider)
    eff_overrides = slot_overrides if slot_overrides is not None else stored_slots
    resolved_slots = None
    if primary_profile is not None:
        try:
            resolved_slots = resolve_model_slots(primary_profile, eff_overrides, strict=False)
        except Exception:
            resolved_slots = None
    slot_providers, slot_max_tokens = _build_slot_providers_and_caps(
        account_id=account_id,
        slot_names=("deep_reasoner", "fast_extractor"),
        resolved_slots=resolved_slots,
        settings=settings,
        config=config,
    )
    # R3-D3: Optional platform-level fast_extractor env slot binding (protocol-first, zero hardcoded model brands)
    if not is_personal and "fast_extractor" not in slot_providers:
        fe_base = os.environ.get("FORESIGHTNINE_FAST_EXTRACTOR_BASE_URL", "").strip()
        fe_model = os.environ.get("FORESIGHTNINE_FAST_EXTRACTOR_MODEL", "").strip()
        fe_key = (
            os.environ.get("FORESIGHTNINE_FAST_EXTRACTOR_API_KEY", "").strip()
            or os.environ.get("FORESIGHTNINE_RESEARCH_LLM_API_KEY", "").strip()
        )
        if fe_base and fe_model and fe_key:
            try:
                fe_proto = os.environ.get("FORESIGHTNINE_FAST_EXTRACTOR_PROTOCOL", "anthropic_messages").strip()
                fe_allowed = (
                    os.environ.get("FORESIGHTNINE_FAST_EXTRACTOR_ALLOWED_HOSTS", "").strip()
                    or os.environ.get("FORESIGHTNINE_RESEARCH_LLM_ALLOWED_HOSTS", "").strip()
                )
                fe_settings = OpenAICompatibleSettings.from_values(
                    base_url=fe_base,
                    model=fe_model,
                    api_key=fe_key,
                    allowlist=fe_allowed or None,
                )
                fe_max_out = int(os.environ.get("FORESIGHTNINE_FAST_EXTRACTOR_MAX_OUTPUT_TOKENS", "8192") or "8192")
                fe_timeout = float(os.environ.get("FORESIGHTNINE_FAST_EXTRACTOR_TIMEOUT_SECONDS", "120") or "120")
                if fe_proto == "anthropic_messages":
                    from .anthropic_messages import AnthropicMessagesProvider
                    from .phase3 import ProviderPolicy

                    fe_ver = os.environ.get("FORESIGHTNINE_FAST_EXTRACTOR_ANTHROPIC_VERSION", os.environ.get("FORESIGHTNINE_MESSAGES_VERSION", "2023-06-01")).strip()
                    fe_auth = os.environ.get("FORESIGHTNINE_FAST_EXTRACTOR_AUTH_SCHEME", os.environ.get("FORESIGHTNINE_MESSAGES_AUTH_SCHEME", "x-api-key")).strip()
                    fe_effort = os.environ.get("FORESIGHTNINE_FAST_EXTRACTOR_EFFORT", "").strip() or None
                    fe_stream = os.environ.get("FORESIGHTNINE_FAST_EXTRACTOR_STREAM", "true").strip().lower() in ("1", "true", "yes")
                    slot_providers["fast_extractor"] = AnthropicMessagesProvider(
                        fe_settings,
                        ProviderPolicy(max_output_tokens=fe_max_out, timeout_seconds=fe_timeout),
                        anthropic_version=fe_ver,
                        auth_scheme=fe_auth,
                        max_tokens=fe_max_out,
                        stream_enabled=fe_stream,
                        effort=fe_effort,
                    )
                else:
                    from .phase3 import ProviderPolicy

                    slot_providers["fast_extractor"] = OpenAICompatibleLlmProvider(
                        fe_settings,
                        policy=ProviderPolicy(max_output_tokens=fe_max_out, timeout_seconds=fe_timeout),
                    )
                slot_max_tokens["fast_extractor"] = fe_max_out
            except Exception as exc_fe:
                logging.getLogger("foresightnine.v3a").warning(
                    "v3a_fast_extractor_env_init_failed exc=%s:%s",
                    type(exc_fe).__name__, str(exc_fe)[:160],
                )
    eff_v3a_effort = os.environ.get("FORESIGHTNINE_V3A_EXTRACT_EFFORT", "").strip() or None
    default_prov = _with_squad_provider_timeout_floor(primary_provider)
    if eff_v3a_effort and hasattr(default_prov, "effort") and getattr(default_prov, "effort", None) is None:
        try:
            import copy as _copy

            default_prov = _copy.copy(default_prov)
            default_prov.effort = eff_v3a_effort
        except Exception:
            pass
    gate_bucket = "v3a_platform"
    prov_settings = getattr(default_prov, "settings", None)
    if prov_settings is not None:
        gate_bucket = f"{getattr(prov_settings, 'base_url', '')}|{getattr(prov_settings, 'model', '')}"
    runner = _AccountSlotModelRunner(
        providers_by_slot=slot_providers,
        default_provider=default_prov,
        cancel_event=cancel_event,
        slot_max_output_tokens=slot_max_tokens,
        concurrency_gate=None if is_personal else _platform_llm_concurrency_gate(gate_bucket),
    )
    return runner, None


def _auto_upsert_call_verify_subscription(
    *,
    account_id: str,
    cik: str | None,
    symbol: str | None,
    company_name: str | None,
    topic_id: str | None,
    baseline_accessions: Sequence[str] = (),
) -> None:
    """D4/D5/D7: Ensure awaiting-10-Q companies have ``call_commitment_verify`` enabled on radar subscription."""
    if not cik or not str(cik).isdigit():
        return
    cik_val = cik10(cik)
    pre_seen: dict[str, dict[str, str]] = {}
    for acc in baseline_accessions:
        if isinstance(acc, str) and acc.strip():
            pre_seen.setdefault(acc.strip(), {})["call_verify"] = "pre_call_baseline"
    # Also seed cached snapshot's latest_periodic_accession so brand-new subscriptions never re-alert on pre-call 10-Q!
    raw_snap = PEER_COMPANY_SNAPSHOTS.get(f"snap:{cik_val}")
    if isinstance(raw_snap, Mapping):
        l_acc = raw_snap.get("latest_periodic_accession")
        if isinstance(l_acc, str) and l_acc.strip():
            pre_seen.setdefault(l_acc.strip(), {})["call_verify"] = "pre_call_baseline"
    for existing in _account_subscriptions(account_id):
        if existing.cik == cik_val:
            channels = list(existing.watched_channels)
            changed = False
            if "call_commitment_verify" not in channels:
                channels.append("call_commitment_verify")
                changed = True
            if not existing.enabled:
                changed = True
            if topic_id and not existing.topic_id:
                changed = True
            merged_seen = {k: dict(v) for k, v in existing.seen_accessions.items()}
            for acc, ch_map in pre_seen.items():
                if "call_verify" not in merged_seen.get(acc, {}):
                    merged_seen.setdefault(acc, {}).update(ch_map)
                    changed = True
            if changed:
                WATCH_SUBSCRIPTIONS.put(
                    existing.subscription_id,
                    existing.model_copy(
                        update={
                            "watched_channels": channels,
                            "enabled": True,
                            "topic_id": existing.topic_id or topic_id,
                            "seen_accessions": merged_seen,
                            "updated_at": lifecycle_clock.now(),
                        }
                    ),
                )
            return
    sub = FilingWatchSubscription(
        account_id=account_id,
        topic_id=topic_id,
        cik=cik_val,
        symbol=symbol,
        company_name=company_name,
        enabled=True,
        watched_channels=["v1_events", "earnings_delta", "governance_audit", "call_commitment_verify"],
        seen_accessions=pre_seen,
    )
    WATCH_SUBSCRIPTIONS.put(sub.subscription_id, sub)


def _find_latest_v3a_index_for_topic_or_entity(
    account_id: str,
    *,
    topic_id: str | None = None,
    entity_key: str | None = None,
    symbol: str | None = None,
) -> dict[str, Any] | None:
    if entity_key:
        hit = V3A_ACCOUNT_COMPANY_INDEX.get(f"v3a_idx:{account_id}:{entity_key}")
        if isinstance(hit, Mapping) and hit.get("owner_id") == account_id:
            return dict(hit)
    sym_u = symbol.strip().upper() if symbol else None
    cands: list[dict[str, Any]] = []
    for _k, row in account_items(V3A_ACCOUNT_COMPANY_INDEX, account_id):
        if not isinstance(row, Mapping) or row.get("owner_id") != account_id:
            continue
        if topic_id and row.get("topic_id") == topic_id:
            cands.append(dict(row))
        elif sym_u and str(row.get("symbol") or "").upper() == sym_u:
            cands.append(dict(row))
    if not cands:
        return None
    cands.sort(key=lambda r: str(r.get("updated_at") or ""), reverse=True)
    return cands[0]


def _load_v3a_report_for_tool(
    account_id: str,
    *,
    entity_key: str | None = None,
    symbol: str | None = None,
    topic_id: str | None = None,
    as_of: date | None = None,
) -> dict[str, Any] | None:
    """Zero-network (<80ms) Layer 3 re-eval loader for FinDataToolbox.call_qa_verification & Topic digest."""
    from .research_call_collision import render_call_verification_markdown
    from .research_call_verification import run_call_verification_pipeline

    idx = _find_latest_v3a_index_for_topic_or_entity(
        account_id, topic_id=topic_id, entity_key=entity_key, symbol=symbol
    )
    if idx is None:
        return None
    src_ids = list(dict.fromkeys([*(idx.get("latest_mgmt_source_ids") or []), *(idx.get("latest_sellside_source_ids") or [])]))
    if not src_ids:
        return None
    loaded = _v3a_resolve_sources_for_account(account_id, src_ids)
    if not loaded:
        return None
    # Enforce as_of cutoff on local account call_date
    if as_of is not None and idx.get("latest_call_date"):
        try:
            if date.fromisoformat(str(idx["latest_call_date"])[:10]) > as_of:
                return None
        except ValueError:
            pass
    snap_loader, redline_loader, cap_loader, v25_loader = _v3a_sec_loaders(cache_only=True)
    bank_loader = _v3a_bank_disclosure_loader(cache_only=True)
    report, ledger, _vcl = run_call_verification_pipeline(
        account_id=account_id,
        sources=loaded,
        entity_key_override=str(idx.get("entity_key") or ""),
        symbol_override=idx.get("symbol"),
        cik_override=idx.get("cik"),
        topic_id=idx.get("topic_id"),
        as_of=as_of,
        cache_only=True,
        snap_loader=snap_loader,
        redline_loader=redline_loader,
        capital_allocation_loader=cap_loader,
        v25_credibility_loader=v25_loader,
        bank_disclosure_loader=bank_loader,
        doc_facts_repo=V3A_DOC_PARSED_FACTS,
        l2_mgmt_repo=V3A_CALL_L2_EXTRACTIONS,
        l2_sellside_repo=V3A_SELLSIDE_EXTRACTIONS,
        commitment_ledger_repo=V3A_VERBAL_COMMITMENT_LEDGER,
        company_index_repo=V3A_ACCOUNT_COMPANY_INDEX,
        entity_aliases_repo=V3A_ENTITY_ALIASES,
        manifest_repo=V3A_ACCOUNT_MANIFEST,
    )
    perms_map = {s.source_id: s.permissions.model_dump(mode="json") for s in loaded}
    return {
        "entity_key": report.entity_key,
        "symbol": report.symbol,
        "fiscal_period_key": report.fiscal_period_key,
        "headline": report.headline,
        "overall_light": report.overall_light,
        "exportable": all(p.get("export") is not False for p in perms_map.values()),
        "markdown": render_call_verification_markdown(report, source_permissions=perms_map),
        "report": report.model_dump(mode="json", exclude_none=True),
        "ledger": ledger.model_dump(mode="json", exclude_none=True),
    }


def _build_topic_v3a_digest_for_account(
    *,
    account_id: str,
    topic_id: str,
    topic_source_ids: set[str],
    as_of: datetime | date | None,
) -> dict[str, Any] | None:
    """R2-D5: Build <=2,500-char verified V3a call digest for Topic Turn 1 and all subsequent turns."""
    from .research_call_collision import CallVerificationReport
    from .research_call_verification import build_topic_call_verification_digest

    as_of_d = as_of.date() if isinstance(as_of, datetime) else as_of
    loaded = _load_v3a_report_for_tool(account_id, topic_id=topic_id, as_of=as_of_d)
    if loaded is None or not isinstance(loaded.get("report"), Mapping):
        return None
    report = CallVerificationReport.model_validate(loaded["report"])
    owner_srcs = {s.source_id: s for s in research_sources.get_many(account_id, list(report.source_ids))}
    return build_topic_call_verification_digest(
        report,
        topic_source_ids=topic_source_ids,
        all_owner_sources_by_id=owner_srcs,
        as_of=as_of,
    )


def _run_v3a_phase2c_for_subscription(
    *,
    account_id: str,
    sub: FilingWatchSubscription,
    new_periodic_filings: Sequence[Any],
    ledger: ThesisLedger | None,
    model_runner: Any,
    as_of: date | None,
    cfg: Mapping[str, Any] | None = None,
) -> list[ChangeInboxItem]:
    from .research_call_verification import evaluate_call_commitment_verify_phase2c

    hooks = cfg or {}
    if sub.cik:
        _v3a_fast_cache_invalidate(account_id=account_id, entity_key=cik10(sub.cik))
    snap_loader, redline_loader, _cap_loader, _v25_loader = _v3a_sec_loaders(cache_only=False, hook_dict=hooks)
    snap, subs_doc = snap_loader(sub.cik, sub.symbol)
    return evaluate_call_commitment_verify_phase2c(
        account_id=account_id,
        subscription=sub,
        new_periodic_filings=new_periodic_filings,
        confirmed_ledger=ledger,
        snap=snap,
        submissions=subs_doc,
        sources_loader=lambda sids: _v3a_resolve_sources_for_account(account_id, sids),
        doc_facts_repo=V3A_DOC_PARSED_FACTS,
        l2_mgmt_repo=V3A_CALL_L2_EXTRACTIONS,
        l2_sellside_repo=V3A_SELLSIDE_EXTRACTIONS,
        commitment_ledger_repo=V3A_VERBAL_COMMITMENT_LEDGER,
        company_index_repo=V3A_ACCOUNT_COMPANY_INDEX,
        entity_aliases_repo=V3A_ENTITY_ALIASES,
        manifest_repo=V3A_ACCOUNT_MANIFEST,
        redline_loader=redline_loader,
        model_runner=model_runner,
        as_of=as_of,
    )


def _reconcile_orphaned_call_audits() -> int:
    """Reconcile orphaned 'running'/'queued' V3a call audit operations after an API restart."""
    reconciled = 0
    if hasattr(V3A_CALL_AUDIT_STATES, "items_with_status"):
        rows = [
            *V3A_CALL_AUDIT_STATES.items_with_status("queued"),
            *V3A_CALL_AUDIT_STATES.items_with_status("running"),
        ]
    else:
        rows = list(V3A_CALL_AUDIT_STATES.items())
    for op_id, row in rows:
        if not isinstance(row, Mapping) or row.get("status") not in ("queued", "running"):
            continue
        with _ACTIVE_CALL_AUDIT_LOCK:
            active = _ACTIVE_CALL_AUDIT_RUNS.get(op_id)
            th = active.get("thread") if isinstance(active, Mapping) else None
            is_live = active is not None and (th is None or (callable(getattr(th, "is_alive", None)) and th.is_alive()))
        if is_live:
            continue
        updated = dict(row)
        updated["status"] = "failed"
        updated["error"] = "Call verification job interrupted by API restart. Retry to resume from Layer 0/2 cache."
        updated["updated_at"] = lifecycle_clock.now().isoformat()
        V3A_CALL_AUDIT_STATES.put(op_id, updated)
        reconciled += 1
        try:
            research_live_broker.publish_terminal(op_id, operation_status="failed", version_id=None, progress={"stage": "failed"})
        except Exception:
            pass
    return reconciled


def _radar_bg_sweep_enabled() -> bool:
    raw = os.environ.get("FORESIGHTNINE_RADAR_BG_ENABLED", "").strip().lower()
    if raw in ("0", "false", "no", "off"):
        return False
    if raw in ("1", "true", "yes", "on"):
        return True
    if os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("FORESIGHTNINE_ENV", "").strip().lower() == "test":
        return False
    return True


def _radar_bg_sweep_interval_seconds() -> float:
    raw = os.environ.get("FORESIGHTNINE_RADAR_BG_INTERVAL_SECONDS", "30").strip()
    try:
        val = float(raw)
        return max(30.0, min(86400.0, val))
    except ValueError:
        return 30.0


_RADAR_WORKERS_LOCK = RLock()
_RADAR_WORKERS: dict[str, Thread] = {}


def _wait_radar_workers(timeout: float = 30.0) -> bool:
    deadline = monotonic() + timeout
    while True:
        with _RADAR_WORKERS_LOCK:
            workers = list(_RADAR_WORKERS.values())
        if not workers:
            return True
        remaining = deadline - monotonic()
        if remaining <= 0:
            return False
        workers[0].join(min(remaining, 1.0))


def _radar_fenced(task_name: str, holder_id: str, action: Callable[[], Any]) -> Any:
    def guarded() -> Any:
        lease = RUNTIME_MAINTENANCE_LEASES.get(f"lease:{task_name}")
        if (not isinstance(lease, Mapping) or lease.get("holder_id") != holder_id
                or float(lease.get("lease_expires_ts") or 0) <= lifecycle_clock.now().timestamp()):
            raise RuntimeError("radar lease lost")
        result = action()
        if float(lease.get("lease_expires_ts") or 0) <= lifecycle_clock.now().timestamp():
            raise RuntimeError("radar lease expired during commit")
        return result
    return RUNTIME_MAINTENANCE_LEASES.with_advisory_lock(f"maint:{task_name}", guarded)


def _run_background_radar_sweep_once(*, max_subs_per_sweep: int = 20) -> int:
    """Claim only available worker slots; slow issuers do not hold up later sweeps."""
    from .research_radar_due import due_subscriptions
    launched = 0
    with _RADAR_WORKERS_LOCK:
        slots = max(0, min(4, max_subs_per_sweep) - len(_RADAR_WORKERS))
        if not slots:
            return 0
        candidates = due_subscriptions(WATCH_SUBSCRIPTIONS, lifecycle_clock.now(), slots, RUNTIME_MAINTENANCE_LEASES)
        for sub in candidates:
            if sub.subscription_id in _RADAR_WORKERS:
                continue
            task_name = f"radar_sub:{sub.subscription_id}"
            holder = _claim_maintenance_lease(task_name, ttl_seconds=300.0)
            if not holder:
                continue
            def run(s=sub, name=task_name, token=holder):
                try:
                    _run_background_radar_subscription(s, name, token)
                finally:
                    with _RADAR_WORKERS_LOCK:
                        _RADAR_WORKERS.pop(s.subscription_id, None)
            worker = Thread(target=run, daemon=True, name=f"radar-{sub.subscription_id}")
            _RADAR_WORKERS[sub.subscription_id] = worker
            worker.start()
            launched += 1
    return launched


def _run_background_radar_subscription(sub: FilingWatchSubscription, task_name: str, holder_id: str) -> int:
    stop_renewal = Event()
    def renew() -> None:
        while not stop_renewal.wait(60):
            if not _renew_maintenance_lease(task_name, holder_id, ttl_seconds=300.0):
                return
    heartbeat = Thread(target=renew, daemon=True, name=f"radar-lease-{sub.subscription_id}")
    heartbeat.start()
    t0 = monotonic()
    processed = 0
    inbox_created_total = 0
    last_err: str | None = None
    try:
        current = WATCH_SUBSCRIPTIONS.get(sub.subscription_id)
        batch = [current] if isinstance(current, FilingWatchSubscription) and current.enabled else []
        if not batch:
            _release_maintenance_lease(
                task_name,
                holder_id=holder_id,
                completed=True,
                stats={"last_processed_count": 0, "last_inbox_created": 0, "last_duration_ms": int((monotonic() - t0) * 1000), "last_error": None},
            )
            return 0

        by_account: dict[str, list[FilingWatchSubscription]] = {}
        for sub in batch:
            by_account.setdefault(sub.account_id, []).append(sub)

        bg_hook = getattr(app.state, "sec_events_hook", None)
        hook_dict = dict(bg_hook) if isinstance(bg_hook, Mapping) else {}
        if not _radar_external_fetch_authorized(current):
            guard = lambda action: _radar_fenced(task_name, holder_id, action)
            started = lifecycle_clock.now()
            _refresh_core_research(current.account_id, [current], {**hook_dict, "radar_guard": guard})
            guard(lambda: _save_radar_check_subscription(current.model_copy(update={
                "last_checked_at": started, "next_check_at": started + timedelta(minutes=current.check_interval_minutes),
                "updated_at": started,
            })))
            _release_maintenance_lease(task_name, holder_id=holder_id, completed=True,
                stats={"last_processed_count": 1, "last_inbox_created": 0,
                       "last_duration_ms": int((monotonic() - t0) * 1000), "last_error": None})
            return 1
        cfg = _sec_events_config_from_hook(hook_dict)
        ua = cfg["user_agent"]
        lim = cfg["limiter"]
        pol = cfg["policy"]
        for acct_id, acct_subs in by_account.items():
            if not _renew_maintenance_lease(task_name, holder_id, ttl_seconds=300.0):
                break
            from .fin_data.adapters.sec_events import PacingTelemetry
            telemetry = PacingTelemetry()
            started = lifecycle_clock.now()
            due_count = len(acct_subs)
            guard = lambda action: _radar_fenced(task_name, holder_id, action)
            delivery = _refresh_core_research(acct_id, acct_subs, {**hook_dict, "limiter": lim, "policy": pol, "radar_guard": guard})
            for sub in acct_subs:
                if not _radar_external_fetch_authorized(sub):
                    guard(lambda: _save_radar_check_subscription(sub.model_copy(update={
                        "last_checked_at": started, "next_check_at": started + timedelta(minutes=sub.check_interval_minutes),
                        "updated_at": started,
                    })))
            acct_subs = [sub for sub in acct_subs if _radar_external_fetch_authorized(sub)]
            if not acct_subs:
                processed += due_count
                continue
            inbox_created_total += delivery.get("created", 0)
            sw_res = None
            account_error = None
            try:
                # Strict per-account runtime resolution (zero cross-account credential sharing!)
                acct_runner, _slot_b = _resolve_v3a_runtime_for_account_id(acct_id)

                def _scan_bg(sub: FilingWatchSubscription, seen_v1: list[str]) -> tuple[SecEventScanResult, dict[str, str]]:
                    guard(lambda: None)
                    current = WATCH_SUBSCRIPTIONS.get(sub.subscription_id)
                    if not isinstance(current, FilingWatchSubscription) or not _radar_external_fetch_authorized(current):
                        raise PermissionError("radar fetch no longer authorized")
                    seen_map = {acc: {"sec_events": "seen"} for acc in seen_v1} if seen_v1 else None
                    scan_res, texts = scan_sec_material_events(
                        sub.cik,
                        user_agent=ua,
                        **radar_scan_options(sub),
                        telemetry=telemetry,
                        seen_accessions=seen_map,
                        l1_cache=cfg["l1_cache"],
                        rules=cfg["rules"],
                        limiter=lim,
                        policy=pol,
                        symbol=sub.symbol,
                        transport=cfg["transport"],
                        stream_transport=cfg["stream_transport"],
                        now_fn=cfg["now_fn"],
                    )
                    return scan_res, texts

                def _peer_bg(sub: FilingWatchSubscription, peer_syms: list[str]) -> PeerComparisonMatrix | None:
                    guard(lambda: None)
                    _require_radar_external_fetch(sub)
                    return _radar_peer_comparison(sub, peer_syms, as_of=None, hooks=hook_dict, cache_only=True)

                def _gov_bg(sub: FilingWatchSubscription) -> Any:
                    from .fin_data.adapters.sec_events.pacing import fetch_company_submissions
                    guard(lambda: None)
                    _require_radar_external_fetch(sub)
                    sym_i = sub.symbol or sub.cik
                    try:
                        subs_g = fetch_company_submissions(sub.cik, user_agent=ua, max_pages=0, limiter=lim, policy=pol,
                            transport=cfg["transport"], stream_transport=cfg["stream_transport"], telemetry=telemetry)
                        snap_g, _ = load_or_fetch_company_snapshot(
                            symbol=sym_i,
                            cik=sub.cik,
                            user_agent=ua,
                            limiter=lim,
                            snapshot_cache=PEER_COMPANY_SNAPSHOTS,
                            submissions=subs_g,
                            policy=pol,
                            cache_only=False,
                            transport=cfg["transport"], stream_transport=cfg["stream_transport"],
                        )
                        if snap_g is None:
                            return None
                        d_lat, d_pri = load_or_fetch_def14a_snapshots(
                            cik=sub.cik,
                            symbol=sym_i,
                            user_agent=ua,
                            limiter=lim,
                            def14a_cache=DEF14A_FACT_SNAPSHOTS,
                            submissions=subs_g,
                            as_of=None,
                            policy=pol,
                            transport=cfg["transport"], stream_transport=cfg["stream_transport"],
                        )
                        raw_gl = GUIDANCE_CREDIBILITY_LEDGER.get(f"gcl:{cik10(sub.cik)}")
                        g_lg = GuidanceCredibilityLedger.model_validate(raw_gl) if isinstance(raw_gl, Mapping) else None
                        return assemble_governance_audit_report(
                            snap=snap_g,
                            def14a_latest=d_lat,
                            def14a_prior=d_pri,
                            guidance_ledger=g_lg,
                            as_of=None,
                        )
                    except Exception:
                        return None

                def _delta_bg(sub: FilingWatchSubscription, new_accs: list[str], led: ThesisLedger | None) -> list[ChangeInboxItem]:
                    guard(lambda: None)
                    _require_radar_external_fetch(sub)
                    return guard(lambda: _execute_earnings_delta_for_sub(
                        account_id=acct_id,
                        sub=sub,
                        new_accs=new_accs,
                        ledger=led,
                        runner=acct_runner,
                        as_of=None,
                        cache_only=False,
                        record_guidance=False,
                    ))

                def _call_bg(sub: FilingWatchSubscription, new_pf: list[Any], led: ThesisLedger | None) -> list[ChangeInboxItem]:
                    guard(lambda: None)
                    _require_radar_external_fetch(sub)
                    return guard(lambda: _run_v3a_phase2c_for_subscription(
                        account_id=acct_id,
                        sub=sub,
                        new_periodic_filings=new_pf,
                        ledger=led,
                        model_runner=acct_runner,
                        as_of=None,
                        cfg=cfg,
                    ))

                sw_res = run_p1b_radar_sweep(
                    subscriptions=acct_subs,
                    scan_fn=_scan_bg,
                    analyze_v1_fn=lambda s, sr, st, af, tc: analyze_sec_events(
                        scan_result=sr,
                        source_texts=st,
                        runner=acct_runner,
                        slot_bindings=None,
                        resolved_slots=None,
                        lazy_fetcher=lambda ref: (_require_radar_external_fetch(s), fetch_lazy_attachment(
                            ref, user_agent=ua, limiter=lim, policy=pol,
                            transport=cfg["transport"], stream_transport=cfg["stream_transport"], telemetry=telemetry
                        ).text)[1],
                        l2_cache=cfg["l2_cache"],
                        rules=cfg["rules"],
                        active_red_yellow_flags=af,
                        thesis_context=tc,
                    ),
                    ledger_loader=lambda s: _latest_confirmed_ledger(acct_id, s.topic_id),
                    existing_inbox_loader=_account_inbox_items,
                    save_subscription=lambda result: guard(lambda: _save_radar_check_subscription(result)),
                    save_inbox_item=lambda it: guard(lambda: (_require_radar_external_fetch(sub),
                        CHANGE_INBOX_ITEMS.put(it.inbox_item_id, it))[1]),
                    earnings_delta_fn=_delta_bg,
                    peer_compare_fn=_peer_bg,
                    governance_audit_fn=_gov_bg,
                    call_commitment_verify_fn=_call_bg,
                )
                processed += due_count
                inbox_created_total += int(getattr(sw_res, "inbox_items_created", 0) or 0)
                try:
                    sc_created = guard(lambda: _project_supply_chain_for_account(acct_id))
                    inbox_created_total += len(sc_created)
                except Exception as sc_exc:
                    logging.getLogger(__name__).warning(
                        "radar_bg_supply_chain_failed account=%s error=%s",
                        acct_id,
                        sc_exc,
                    )
            except Exception as acct_exc:
                account_error = last_err = type(acct_exc).__name__
                failed_at = lifecycle_clock.now()
                for failed_sub in acct_subs:
                    guard(lambda: _save_radar_check_subscription(failed_sub.model_copy(update={
                        "health_status": "error", "last_error": account_error,
                        "last_checked_at": failed_at,
                        "next_check_at": failed_at + timedelta(minutes=failed_sub.check_interval_minutes),
                    })))
                logging.getLogger(__name__).warning(
                    "radar_bg_sweep_account_failed account=%s error=%s", acct_id, last_err
                )
            # Keep a per-run, account-scoped receipt. Do not persist URLs, prices, raw errors or credentials.
            finished = lifecycle_clock.now()
            receipt = {
                "account_id": acct_id, "started_at": started.isoformat(), "finished_at": finished.isoformat(),
                "subscriptions_due": len(acct_subs), "topic_delivery": delivery,
                "event_scan_requests": telemetry.requests_sent, "http_429_count": telemetry.http_429_count,
                "event_scan_responses": dict(telemetry.response_counts),
                "pacing_wait_ms": telemetry.pacing_wait_ms, "http_429_wait_ms": telemetry.http_429_wait_ms,
                "raw_created": getattr(sw_res, "inbox_items_created", 0),
                "raw_updated": getattr(sw_res, "inbox_items_updated", 0),
                "error": account_error,
            }
            guard(lambda: CONTINUOUS_RESEARCH_EVENTS.put(f"radar_receipt:{acct_id}:{holder_id}", receipt))
        _release_maintenance_lease(
            task_name,
            holder_id=holder_id,
            completed=True,
            stats={
                "last_processed_count": processed,
                "last_inbox_created": inbox_created_total,
                "last_duration_ms": int((monotonic() - t0) * 1000),
                "last_error": last_err,
            },
        )
        return processed
    except Exception as exc:
        try:
            failed_at = lifecycle_clock.now()
            _radar_fenced(task_name, holder_id, lambda: _save_radar_check_subscription(sub.model_copy(update={
                "health_status": "error", "last_error": type(exc).__name__, "last_checked_at": failed_at,
                "next_check_at": failed_at + timedelta(minutes=sub.check_interval_minutes),
            })))
        except Exception:
            pass
        _release_maintenance_lease(
            task_name,
            holder_id=holder_id,
            completed=False,
            stats={
                "last_processed_count": processed,
                "last_inbox_created": inbox_created_total,
                "last_duration_ms": int((monotonic() - t0) * 1000),
                "last_error": f"{type(exc).__name__}: {exc}"[:300],
            },
        )
        raise
    finally:
        stop_renewal.set()


@app.post(
    "/v2/research/call-audit/preview",
    response_model=dict[str, Any],
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
)
def preview_call_audit(
    request: CallAuditPreviewApiRequest,
    http_request: Request,
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> dict[str, Any]:
    """R2-D1: <150ms 0-LLM preview passing ONLY source_ids (respects max_body_bytes + negative archetype filters)."""
    from .research_call_verification import build_call_audit_preview

    account = _authenticated_account(authorization)
    loaded = _v3a_resolve_sources_for_account(account.account_id, request.source_ids)
    if not loaded:
        raise ApiProblem(404, "not_found", "No accessible sources found for preview.")
    alias_map = _v3a_account_alias_map(account.account_id)

    def _cache_only_cik(sym: str) -> tuple[str, str] | None:
        ptr = PEER_COMPANY_SNAPSHOTS.get(f"sym:{sym.strip().upper()}")
        if isinstance(ptr, Mapping) and ptr.get("cik"):
            return str(ptr["cik"]), str(ptr.get("company_name") or sym)
        return None

    preview = build_call_audit_preview(
        sources=loaded,
        alias_map=alias_map,
        cik_resolver=_cache_only_cik,
    )
    return preview.model_dump(mode="json", exclude_none=True)


@app.post(
    "/v2/research/call-audit/run",
    responses=ERROR_RESPONSES,
)
def run_call_audit_endpoint(
    request: CallAuditRunApiRequest,
    http_request: Request,
    response: Response,
    idempotency_key: IdempotencyKey,
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> JSONResponse:
    """Start V3a 4-layer call verification (202 async + 3-stage SSE + account-scoped Singleflight)."""
    from .research_call_collision import render_call_verification_markdown
    from .research_call_verification import (
        L2_PROMPT_VERSION,
        _register_manifest_key,
        build_call_audit_preview,
        run_call_verification_pipeline,
    )
    from .research_radar_scheduler import merge_v3a_item_into_inbox, seen_accessions_for_channel
    from .research_transcript_parser import load_v3a_call_rules, normalize_entity_key

    account = _authenticated_account(authorization)
    loaded = _v3a_resolve_sources_for_account(account.account_id, request.source_ids)
    if not loaded:
        raise ApiProblem(404, "not_found", "No accessible sources found for call audit.")

    hooks = getattr(http_request.app.state, "v3a_call_audit_hooks", None)
    hook_dict = hooks if isinstance(hooks, Mapping) else {}
    compiled_rules = load_v3a_call_rules()

    alias_map = _v3a_account_alias_map(account.account_id)
    bundle_seed = "|".join(sorted(f"{s.source_id}:{s.content_sha256}" for s in loaded))
    bundle_sha = sha256(bundle_seed.encode("utf-8")).hexdigest()

    # Pre-preview 15m TTL fast cache check: avoids parse_transcript_v2 CPU work on hot repeat calls (<20ms even on 60KB calls!)
    pre_fast_cache_key = (
        "pre",
        account.account_id,
        bundle_sha,
        compiled_rules.rules_sha256,
        request.entity_key,
        (request.symbol or "").strip().upper() or None,
        cik10(request.cik) if request.cik else None,
        request.fiscal_year,
        request.fiscal_quarter,
        request.as_of.isoformat() if request.as_of else None,
    )
    if (
        not request.force_refresh
        and request.retry_lane is None
        and not hook_dict.get("force_async")
    ):
        pre_hit = _v3a_fast_cache_get(pre_fast_cache_key)
        if pre_hit is not None:
            return JSONResponse(pre_hit, status_code=200)

    def _cache_only_cik_run(sym: str) -> tuple[str, str] | None:
        ptr = PEER_COMPANY_SNAPSHOTS.get(f"sym:{sym.strip().upper()}")
        if isinstance(ptr, Mapping) and ptr.get("cik"):
            return str(ptr["cik"]), str(ptr.get("company_name") or sym)
        return None

    preview = build_call_audit_preview(sources=loaded, alias_map=alias_map, cik_resolver=_cache_only_cik_run)
    eff_symbol = (request.symbol or preview.detected_symbol or "").strip().upper() or None
    eff_cik = cik10(request.cik) if request.cik else preview.detected_cik
    if eff_cik is None and eff_symbol:
        hit_c = _cache_only_cik_run(eff_symbol)
        if hit_c is not None:
            eff_cik = cik10(hit_c[0])
    eff_entity = request.entity_key or normalize_entity_key(cik=eff_cik, symbol=eff_symbol, alias_map=alias_map)
    eff_period = (
        f"FY{request.fiscal_year}-Q{request.fiscal_quarter}"
        if (request.fiscal_year and request.fiscal_quarter)
        else (preview.fiscal_period_key or "unspecified")
    )
    mgmt_id_set = set(preview.management_source_ids)
    mgmt_loaded = [s for s in loaded if s.source_id in mgmt_id_set]
    mgmt_bundle_seed = "|".join(sorted(f"{s.source_id}:{s.content_sha256}" for s in mgmt_loaded))
    mgmt_bundle_sha = sha256(mgmt_bundle_seed.encode("utf-8")).hexdigest() if mgmt_loaded else sha256(b"empty").hexdigest()
    sf_key = (account.account_id, eff_entity, eff_period, bundle_sha)

    # Check Singleflight: if identical audit is already running for this account, return existing operation_id!
    with _ACTIVE_CALL_AUDIT_LOCK:
        existing_op = _V3A_SINGLEFLIGHT_MAP.get(sf_key)
        if existing_op and existing_op in _ACTIVE_CALL_AUDIT_RUNS:
            st = V3A_CALL_AUDIT_STATES.get(existing_op) or {}
            return JSONResponse(
                {
                    "operation_id": existing_op,
                    "status": st.get("status", "running"),
                    "entity_key": eff_entity,
                    "replayed": True,
                },
                status_code=202,
            )

    # R3-D5: 15-minute TTL <100ms zero-outbound fast report cache (invalidated on force_refresh, retry_lane, commitment PATCH, merge, or Radar Phase 2c)
    fast_cache_key = (
        account.account_id,
        eff_entity,
        bundle_sha,
        compiled_rules.rules_sha256,
        request.fiscal_year,
        request.fiscal_quarter,
        request.as_of.isoformat() if request.as_of else None,
    )
    if (
        not request.force_refresh
        and request.retry_lane is None
        and not hook_dict.get("force_async")
    ):
        cached_fast_payload = _v3a_fast_cache_get(fast_cache_key)
        if cached_fast_payload is not None:
            return JSONResponse(cached_fast_payload, status_code=200)

    # Warm L2 cache hit (0-LLM): if L2 management cache already warm AND no pending OCR AND all sell-side cached, return 200 immediately!
    l2_cache_key = (
        f"v3a_l2:{account.account_id}:{eff_entity}:{mgmt_bundle_sha}:"
        f"{L2_PROMPT_VERSION}:{compiled_rules.context_budget_version}"
    )
    raw_warm_l2 = V3A_CALL_L2_EXTRACTIONS.get(l2_cache_key)
    warm_l2_complete = isinstance(raw_warm_l2, Mapping) and not any(
        v == "failed" for v in ((raw_warm_l2.get("partial_lane_status") or {}) if isinstance(raw_warm_l2.get("partial_lane_status"), Mapping) else {}).values()
    )
    if (
        not request.force_refresh
        and request.retry_lane is None
        and not hook_dict.get("force_async")
        and preview.total_pending_ocr_pages == 0
        and not preview.sellside_source_ids
        and warm_l2_complete
    ):
        snap_loader, redline_loader, cap_loader, v25_loader = _v3a_sec_loaders(cache_only=True, hook_dict=hook_dict)
        bank_loader = _v3a_bank_disclosure_loader(cache_only=True, hook_dict=hook_dict)
        thesis_lg = _latest_confirmed_ledger(account.account_id, request.topic_id) if request.topic_id else None
        pillars = [{"pillar": c.pillar, "keywords": [c.pillar, c.claim_text[:60]]} for c in (thesis_lg.claims if thesis_lg else [])]
        report, ledger, _vcl = run_call_verification_pipeline(
            account_id=account.account_id,
            sources=loaded,
            entity_key_override=eff_entity,
            symbol_override=eff_symbol,
            cik_override=eff_cik,
            fiscal_year_override=request.fiscal_year,
            fiscal_quarter_override=request.fiscal_quarter,
            topic_id=request.topic_id,
            as_of=request.as_of,
            cache_only=True,
            snap_loader=snap_loader,
            redline_loader=redline_loader,
            capital_allocation_loader=cap_loader,
            v25_credibility_loader=v25_loader,
            bank_disclosure_loader=bank_loader,
            thesis_pillars=pillars,
            doc_facts_repo=V3A_DOC_PARSED_FACTS,
            l2_mgmt_repo=V3A_CALL_L2_EXTRACTIONS,
            l2_sellside_repo=V3A_SELLSIDE_EXTRACTIONS,
            commitment_ledger_repo=V3A_VERBAL_COMMITMENT_LEDGER,
            company_index_repo=V3A_ACCOUNT_COMPANY_INDEX,
            entity_aliases_repo=V3A_ENTITY_ALIASES,
            manifest_repo=V3A_ACCOUNT_MANIFEST,
            rules=compiled_rules,
        )
        perms_map = {s.source_id: s.permissions.model_dump(mode="json") for s in loaded}
        fast_body = {
            "operation_id": f"cached_{bundle_sha[:16]}",
            "status": "completed",
            "cached": True,
            "entity_key": report.entity_key,
            "report": report.model_dump(mode="json", exclude_none=True),
            "ledger": ledger.model_dump(mode="json", exclude_none=True),
            "markdown": render_call_verification_markdown(report, source_permissions=perms_map),
        }
        _v3a_fast_cache_put(fast_cache_key, fast_body)
        _v3a_fast_cache_put(pre_fast_cache_key, fast_body)
        return JSONResponse(fast_body, status_code=200)

    # Idempotency replay check for async operation
    owner_subject = f"account:{account.account_id}"
    req_payload = request.model_dump(mode="json", exclude_unset=True)
    replay_existing = operations.replay_async(
        endpoint=_CALL_AUDIT_OP_ENDPOINT,
        idempotency_key=idempotency_key,
        owner_subject=owner_subject,
        request_payload=req_payload,
    )
    if replay_existing is not None:
        _mark_replay(response, True)
        return JSONResponse(
            {
                "operation_id": replay_existing.operation.operation_id,
                "status": replay_existing.operation.status,
                "entity_key": eff_entity,
                "replayed": True,
            },
            status_code=202,
        )

    model_runner, slot_binding = _resolve_v3a_runtime_for_account_id(
        account.account_id,
        slot_overrides=request.slot_overrides,
        hook_dict=hook_dict,
    )
    thesis_lg = _latest_confirmed_ledger(account.account_id, request.topic_id) if request.topic_id else None
    pillars = [{"pillar": c.pillar, "keywords": [c.pillar, c.claim_text[:60]]} for c in (thesis_lg.claims if thesis_lg else [])]

    def _find_existing_ocr_ver(old: ResearchSource, target_pages: list[int]) -> ResearchSource | None:
        # O(1) lookup by deterministic ocr_source_id to skip Tesseract & preserve Layer 2 cache!
        cand_digest = sha256(
            json.dumps([account.account_id, old.source_id, sorted(target_pages), "default"]).encode()
        ).hexdigest()
        cand_id = "source_" + sha256(f"ocr-version:{cand_digest}".encode()).hexdigest()[:32]
        hits = research_sources.get_many(account.account_id, [cand_id])
        return hits[0] if hits else None

    def _persist_ocr_ver(old: ResearchSource, new_source_id: str, text: str, provenance: dict[str, Any]) -> ResearchSource:
        existing_hits = research_sources.get_many(account.account_id, [new_source_id])
        if existing_hits:
            return existing_hits[0]
        created = research_sources.create(
            account.account_id,
            SourceInput(
                title=old.title,
                text=text,
                url=str(old.url) if old.url is not None else None,
                kind=old.kind,
                is_simulated=old.is_simulated,
                published_at=old.published_at,
                event_at=old.event_at,
                revised_at=old.revised_at,
                permissions=old.permissions,
            ),
            retrieval_method=old.retrieval_method,
            response_sha256=old.response_sha256,
            response_content_type=old.response_content_type,
            provenance=provenance,
            source_id=new_source_id,
        )
        # Attach new immutable OCR source version to topic if topic is unlocked
        if request.topic_id:
            try:
                research_topics.attach_sources(account.account_id, request.topic_id, [created.source_id])
            except Exception as exc_att:
                logging.getLogger("foresightnine.v3a").warning(
                    "v3a_ocr_attach_topic_failed topic_id=%s src=%s exc=%s",
                    request.topic_id, created.source_id, type(exc_att).__name__,
                )
        return created

    def build_call_audit_operation(operation_id: str) -> tuple[BaseModel, str]:
        op_cancel = operations.cancel_event(operation_id)
        if callable(getattr(model_runner, "bind_runtime", None)):
            model_runner.bind_runtime(cancel_event=op_cancel)

        stages_log: list[dict[str, Any]] = []
        seq_counter = [0]
        stage_lock = RLock()

        def _write_state(status_val: str, *, stage: str | None = None, report_d: dict[str, Any] | None = None, ledger_d: dict[str, Any] | None = None, md: str | None = None, err: str | None = None, ent: str | None = None) -> None:
            V3A_CALL_AUDIT_STATES.put(
                operation_id,
                {
                    "owner_id": account.account_id,
                    "operation_id": operation_id,
                    "status": status_val,
                    "entity_key": ent or eff_entity,
                    "topic_id": request.topic_id,
                    "stage": stage,
                    "stages": list(stages_log),
                    "report": report_d,
                    "ledger": ledger_d,
                    "markdown": md,
                    "error": err,
                    "updated_at": lifecycle_clock.now().isoformat(),
                },
            )

        def _on_stage(stage_name: str, payload: dict[str, Any]) -> None:
            with stage_lock:
                seq_counter[0] += 1
                seq_now = seq_counter[0]
                ev_obj = {
                    "sequence": seq_now,
                    "stage": stage_name,
                    "payload": payload,
                    "timestamp": lifecycle_clock.now().isoformat(),
                }
                stages_log.append(ev_obj)
                _write_state("running", stage=stage_name, ent=payload.get("entity_key") or eff_entity)
            try:
                operations.renew_lease(operation_id)
            except Exception:
                pass
            try:
                research_live_broker.publish_stage_event(
                    operation_id,
                    event_name=stage_name,
                    payload=ev_obj,
                    event_id=str(seq_now),
                )
            except Exception as exc_pub:
                logging.getLogger("foresightnine.v3a").warning(
                    "v3a_sse_publish_stage_failed op=%s stage=%s exc=%s",
                    operation_id, stage_name, type(exc_pub).__name__,
                )

        with _ACTIVE_CALL_AUDIT_LOCK:
            _ACTIVE_CALL_AUDIT_RUNS[operation_id] = {
                "account_id": account.account_id,
                "cancel_event": op_cancel,
                "sf_key": sf_key,
            }
            _V3A_SINGLEFLIGHT_MAP[sf_key] = operation_id
        _write_state("running", stage="starting")

        try:
            snap_loader, redline_loader, cap_loader, v25_loader = _v3a_sec_loaders(cache_only=False, hook_dict=hook_dict)
            eight_k_loader, footnote_loader = _v3a_aux_loaders(cache_only=False, hook_dict=hook_dict)
            bank_loader = _v3a_bank_disclosure_loader(cache_only=False, hook_dict=hook_dict)
            report, ledger, _vcl = run_call_verification_pipeline(
                account_id=account.account_id,
                sources=loaded,
                entity_key_override=request.entity_key,
                symbol_override=eff_symbol,
                cik_override=eff_cik,
                fiscal_year_override=request.fiscal_year,
                fiscal_quarter_override=request.fiscal_quarter,
                topic_id=request.topic_id,
                as_of=request.as_of,
                cache_only=False,
                model_runner=model_runner,
                slot_binding=slot_binding,
                snap_loader=snap_loader,
                redline_loader=redline_loader,
                capital_allocation_loader=cap_loader,
                v25_credibility_loader=v25_loader,
                bank_disclosure_loader=bank_loader,
                eight_k_loader=eight_k_loader,
                footnote_fallback_loader=footnote_loader,
                thesis_pillars=pillars,
                doc_facts_repo=V3A_DOC_PARSED_FACTS,
                l2_mgmt_repo=V3A_CALL_L2_EXTRACTIONS,
                l2_sellside_repo=V3A_SELLSIDE_EXTRACTIONS,
                commitment_ledger_repo=V3A_VERBAL_COMMITMENT_LEDGER,
                company_index_repo=V3A_ACCOUNT_COMPANY_INDEX,
                entity_aliases_repo=V3A_ENTITY_ALIASES,
                manifest_repo=V3A_ACCOUNT_MANIFEST,
                operation_id=operation_id,
                persist_ocr_version=_persist_ocr_ver if hook_dict.get("enable_layer0b_ocr", True) else None,
                find_existing_ocr_version=_find_existing_ocr_ver if hook_dict.get("enable_layer0b_ocr", True) else None,
                cancel_event=op_cancel,
                on_stage=_on_stage,
                rules=compiled_rules,
                retry_lane=request.retry_lane,
                emit_completed=False,
            )
            # Resolve permissions across report.source_ids (including newly created Layer 0b OCR immutable source versions!)
            final_srcs = _v3a_resolve_sources_for_account(account.account_id, list(dict.fromkeys([*(s.source_id for s in loaded), *report.source_ids])))
            perms_map = {s.source_id: s.permissions.model_dump(mode="json") for s in final_srcs}
            rep_d = report.model_dump(mode="json", exclude_none=True)
            led_d = ledger.model_dump(mode="json", exclude_none=True)
            md = render_call_verification_markdown(report, source_permissions=perms_map)
            completed_payload = {
                "entity_key": report.entity_key,
                "overall_light": report.overall_light,
                "headline": report.headline,
                "red_count": report.red_count,
                "yellow_count": report.yellow_count,
                "awaiting_current_10q": report.awaiting_current_10q,
            }
            # Persist completed state FIRST (zero read-after-write race), then emit completed + run.terminal back-to-back (<5ms!)
            with stage_lock:
                seq_counter[0] += 1
                final_seq = seq_counter[0]
                comp_ev = {
                    "sequence": final_seq,
                    "stage": "completed",
                    "payload": completed_payload,
                    "timestamp": lifecycle_clock.now().isoformat(),
                }
                stages_log.append(comp_ev)
                _write_state("completed", stage="completed", report_d=rep_d, ledger_d=led_d, md=md, ent=report.entity_key)
            # Warm 15m TTL fast report cache (both full & pre-preview keys) only when no lane failed
            if not any(v == "failed" for v in (report.partial_lane_status or {}).values()):
                fast_payload = {
                    "operation_id": f"cached_{bundle_sha[:16]}",
                    "status": "completed",
                    "cached": True,
                    "entity_key": report.entity_key,
                    "report": rep_d,
                    "ledger": led_d,
                    "markdown": md,
                }
                _v3a_fast_cache_put(fast_cache_key, fast_payload)
                _v3a_fast_cache_put(pre_fast_cache_key, fast_payload)
            try:
                research_live_broker.publish_stage_event(
                    operation_id,
                    event_name="completed",
                    payload=comp_ev,
                    event_id=str(final_seq),
                )
                research_live_broker.publish_terminal(
                    operation_id,
                    operation_status="completed",
                    version_id=None,
                    progress={
                        "final_sequence": final_seq,
                        "stage": "completed",
                        "entity_key": report.entity_key,
                        "overall_light": report.overall_light,
                    },
                )
            except Exception as exc_term:
                logging.getLogger("foresightnine.v3a").warning(
                    "v3a_sse_publish_terminal_failed op=%s exc=%s",
                    operation_id, type(exc_term).__name__,
                )
            # D4/D5/D7: Auto-activate call_commitment_verify subscription AFTER terminal SSE push (zero latency overhead!)
            if report.awaiting_current_10q and report.cik:
                baseline_accs = [a for a in (ledger.latest_10q_accession, ledger.initial_10q_accession) if a]
                _auto_upsert_call_verify_subscription(
                    account_id=account.account_id,
                    cik=report.cik,
                    symbol=report.symbol,
                    company_name=report.company_name,
                    topic_id=request.topic_id,
                    baseline_accessions=baseline_accs,
                )
            return CallAuditOperationView(
                operation_id=operation_id,
                status="completed",
                entity_key=report.entity_key,
                topic_id=request.topic_id,
                stage="completed",
                stages=stages_log,
                report=rep_d,
                ledger=led_d,
                markdown=md,
            ), f"call_audit:{operation_id}"
        except Exception as exc:
            is_cancel = "cancel" in str(exc).lower() or op_cancel.is_set()
            term_st: Literal["cancelled", "failed"] = "cancelled" if is_cancel else "failed"
            _write_state(term_st, stage=term_st, err=str(exc)[:500])
            try:
                research_live_broker.publish_terminal(
                    operation_id,
                    operation_status=term_st,
                    version_id=None,
                    progress={"stage": term_st, "error": str(exc)[:300]},
                )
            except Exception:
                pass
            raise
        finally:
            with _ACTIVE_CALL_AUDIT_LOCK:
                _ACTIVE_CALL_AUDIT_RUNS.pop(operation_id, None)
                if _V3A_SINGLEFLIGHT_MAP.get(sf_key) == operation_id:
                    _V3A_SINGLEFLIGHT_MAP.pop(sf_key, None)

    def admit_call_audit_operation(operation_id: str) -> None:
        V3A_CALL_AUDIT_STATES.put(
            operation_id,
            {
                "owner_id": account.account_id,
                "operation_id": operation_id,
                "status": "queued",
                "entity_key": eff_entity,
                "topic_id": request.topic_id,
                "stage": "queued",
                "stages": [],
                "updated_at": lifecycle_clock.now().isoformat(),
            },
        )
        _register_manifest_key(V3A_ACCOUNT_MANIFEST, account.account_id, "v3a_call_audit_states", operation_id)

    op_resp, replayed = operations.submit_async(
        endpoint=_CALL_AUDIT_OP_ENDPOINT,
        idempotency_key=idempotency_key,
        owner_subject=owner_subject,
        request_payload=req_payload,
        result_field="research",
        build_result=build_call_audit_operation,
        before_accept=admit_call_audit_operation,
        commit_result=lambda _op_id, _res: None,
        rollback_result=lambda _op_id, _res: None,
    )
    _mark_replay(response, replayed)
    return JSONResponse(
        {
            "operation_id": op_resp.operation.operation_id,
            "status": op_resp.operation.status,
            "entity_key": eff_entity,
            "replayed": replayed,
        },
        status_code=202,
    )


@app.get(
    "/v2/research/call-audit/operations/{operation_id}",
    response_model=CallAuditOperationView,
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
)
def get_call_audit_operation(
    operation_id: str,
    http_request: Request,
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> CallAuditOperationView:
    account = _authenticated_account(authorization)
    row = V3A_CALL_AUDIT_STATES.get(operation_id)
    if not isinstance(row, Mapping) or row.get("owner_id") != account.account_id:
        raise ApiProblem(404, "not_found", "Call audit operation not found.")
    return CallAuditOperationView(
        operation_id=operation_id,
        status=row.get("status", "running"),
        entity_key=row.get("entity_key"),
        topic_id=row.get("topic_id"),
        stage=row.get("stage"),
        stages=list(row.get("stages") or []),
        report=row.get("report"),
        ledger=row.get("ledger"),
        markdown=row.get("markdown"),
        error=row.get("error"),
        updated_at=row.get("updated_at"),
    )


@app.post(
    "/v2/research/call-audit/operations/{operation_id}/cancel",
    responses=ERROR_RESPONSES,
)
def cancel_call_audit_operation(
    operation_id: str,
    http_request: Request,
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> dict[str, Any]:
    account = _authenticated_account(authorization)
    row = V3A_CALL_AUDIT_STATES.get(operation_id)
    if not isinstance(row, Mapping) or row.get("owner_id") != account.account_id:
        raise ApiProblem(404, "not_found", "Call audit operation not found.")
    with _ACTIVE_CALL_AUDIT_LOCK:
        active = _ACTIVE_CALL_AUDIT_RUNS.get(operation_id)
        if active and active.get("cancel_event") is not None:
            active["cancel_event"].set()
    try:
        operations.cancel(operation_id)
    except Exception:
        pass
    if row.get("status") in ("queued", "running"):
        updated = dict(row)
        updated["status"] = "cancelled"
        updated["stage"] = "cancelled"
        updated["updated_at"] = lifecycle_clock.now().isoformat()
        V3A_CALL_AUDIT_STATES.put(operation_id, updated)
        try:
            research_live_broker.publish_terminal(
                operation_id,
                operation_status="cancelled",
                version_id=None,
                progress={"stage": "cancelled"},
            )
        except Exception as exc_ct:
            logging.getLogger("foresightnine.v3a").warning(
                "v3a_cancel_publish_terminal_failed op=%s exc=%s",
                operation_id, type(exc_ct).__name__,
            )
    return {"operation_id": operation_id, "status": "cancelled"}


@app.get(
    "/v2/research/call-audit/operations/{operation_id}/events",
    response_class=StreamingResponse,
    include_in_schema=False,
)
async def stream_call_audit_events(
    operation_id: str,
    http_request: Request,
    after: Annotated[int, Query(ge=0)] = 0,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
) -> StreamingResponse:
    """3-stage progressive SSE stream (layer0_ready -> layer0b_ocr -> layer1_ready -> layer2_extracting -> completed) + 15s heartbeat."""
    account = _authenticated_account(http_request.headers.get("Authorization"))
    row = V3A_CALL_AUDIT_STATES.get(operation_id)
    if not isinstance(row, Mapping) or row.get("owner_id") != account.account_id:
        raise ApiProblem(404, "not_found", "Call audit operation not found.")

    cursor_after = after
    if last_event_id and last_event_id.strip().isdigit():
        cursor_after = max(cursor_after, int(last_event_id.strip()))

    sse_headers = {
        "Cache-Control": "no-cache, no-transform",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }

    def _snapshot(seq_floor: int) -> tuple[str, list[dict[str, Any]]]:
        cur = V3A_CALL_AUDIT_STATES.get(operation_id) or row
        st_now = str(cur.get("status") or "completed")
        evs = [e for e in (cur.get("stages") or []) if isinstance(e, Mapping) and int(e.get("sequence") or 0) > seq_floor]
        evs.sort(key=lambda e: int(e.get("sequence") or 0))
        return st_now, evs

    loop = asyncio.get_running_loop()
    subscriber = research_live_broker.subscribe(operation_id, account_id=account.account_id, loop=loop)
    try:
        st_init, replay_init = await asyncio.to_thread(_snapshot, cursor_after)
    except BaseException:
        research_live_broker.unsubscribe(subscriber)
        raise

    if st_init in ("completed", "failed", "cancelled"):
        research_live_broker.unsubscribe(subscriber)

        async def _term_gen():
            for ev in replay_init:
                yield format_sse_frame(str(ev.get("stage") or "progress"), dict(ev), event_id=str(ev.get("sequence") or ""))
            yield format_sse_frame("run.terminal", {"operation_id": operation_id, "status": st_init, "operation_status": st_init})

        return StreamingResponse(_term_gen(), media_type="text/event-stream", headers=sse_headers)

    async def _live_gen():
        last_seq = cursor_after
        try:
            for ev in replay_init:
                last_seq = max(last_seq, int(ev.get("sequence") or 0))
                yield format_sse_frame(str(ev.get("stage") or "progress"), dict(ev), event_id=str(ev.get("sequence") or ""))
            while True:
                if getattr(subscriber, "needs_resync", False):
                    subscriber.needs_resync = False
                    st_sync, missed = await asyncio.to_thread(_snapshot, last_seq)
                    for ev in missed:
                        last_seq = max(last_seq, int(ev.get("sequence") or 0))
                        yield format_sse_frame(str(ev.get("stage") or "progress"), dict(ev), event_id=str(ev.get("sequence") or ""))
                    if st_sync in ("completed", "failed", "cancelled"):
                        yield format_sse_frame("run.terminal", {"operation_id": operation_id, "status": st_sync, "operation_status": st_sync})
                        return
                try:
                    frame = await asyncio.wait_for(subscriber.queue.get(), timeout=15.0)
                except asyncio.TimeoutError:
                    if await http_request.is_disconnected():
                        return
                    st_hb, missed_hb = await asyncio.to_thread(_snapshot, last_seq)
                    for ev in missed_hb:
                        last_seq = max(last_seq, int(ev.get("sequence") or 0))
                        yield format_sse_frame(str(ev.get("stage") or "progress"), dict(ev), event_id=str(ev.get("sequence") or ""))
                    if st_hb in ("completed", "failed", "cancelled"):
                        yield format_sse_frame("run.terminal", {"operation_id": operation_id, "status": st_hb, "operation_status": st_hb})
                        return
                    yield ": heartbeat\n\n"
                    continue
                ev_name = str(frame.get("event") or "progress")
                data = frame.get("data") or {}
                if ev_name == "run.terminal":
                    final_seq_hint = data.get("final_sequence") if isinstance(data, Mapping) else None
                    if not isinstance(final_seq_hint, int) or final_seq_hint > last_seq:
                        _, tail = await asyncio.to_thread(_snapshot, last_seq)
                        for ev in tail:
                            last_seq = max(last_seq, int(ev.get("sequence") or 0))
                            yield format_sse_frame(str(ev.get("stage") or "progress"), dict(ev), event_id=str(ev.get("sequence") or ""))
                    yield format_sse_frame("run.terminal", data, event_id=frame.get("id"))
                    return
                seq_v = data.get("sequence") if isinstance(data, Mapping) else None
                if isinstance(seq_v, int):
                    if seq_v <= last_seq:
                        continue
                    last_seq = seq_v
                stage_ev = str(data.get("stage") or ev_name) if isinstance(data, Mapping) else ev_name
                yield format_sse_frame(stage_ev, data if isinstance(data, Mapping) else {"data": data}, event_id=str(seq_v or frame.get("id") or ""))
        finally:
            research_live_broker.unsubscribe(subscriber)

    return StreamingResponse(_live_gen(), media_type="text/event-stream", headers=sse_headers)


@app.get(
    "/v2/research/call-audit/report",
    responses=ERROR_RESPONSES,
)
def get_call_audit_report(
    http_request: Request,
    topic_id: str | None = Query(default=None),
    entity_key: str | None = Query(default=None),
    symbol: str | None = Query(default=None),
    cache_only: bool = Query(default=True),
    as_of: date | None = Query(default=None),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> dict[str, Any]:
    """<80ms zero-outbound (``cache_only=true``) live Layer 3 report using latest evaluation_rules_version."""
    del cache_only  # GET /report is strictly read-only zero-outbound; live fetches go via POST /run or /check-filings
    account = _authenticated_account(authorization)
    idx = _find_latest_v3a_index_for_topic_or_entity(
        account.account_id, topic_id=topic_id, entity_key=entity_key, symbol=symbol
    )
    if idx is None:
        return {
            "available": False,
            "awaiting_current_10q": False,
            "report": None,
            "ledger": None,
            "markdown": None,
            "last_filing_fingerprint_check_at": None,
        }
    loaded = _load_v3a_report_for_tool(
        account.account_id,
        entity_key=str(idx.get("entity_key") or ""),
        symbol=idx.get("symbol"),
        topic_id=topic_id,
        as_of=as_of,
    )
    if loaded is None:
        return {
            "available": False,
            "awaiting_current_10q": bool(idx.get("awaiting_current_10q", False)),
            "report": None,
            "ledger": None,
            "markdown": None,
            "last_filing_fingerprint_check_at": idx.get("last_filing_fingerprint_check_at"),
        }
    return {
        "available": True,
        "awaiting_current_10q": bool((loaded.get("report") or {}).get("awaiting_current_10q", False)),
        "last_filing_fingerprint_check_at": idx.get("last_filing_fingerprint_check_at"),
        **loaded,
    }


@app.post(
    "/v2/research/call-audit/check-filings",
    responses=ERROR_RESPONSES,
)
def check_call_audit_filings(
    request: CallAuditCheckFilingsRequest,
    http_request: Request,
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> Any:
    """D4/D5 Insurance 1: 30m-cooldown 0-LLM SEC submissions fingerprint check for awaiting-10-Q companies (<=5 CIKs)."""
    from .research_radar_scheduler import merge_v3a_item_into_inbox, seen_accessions_for_channel
    from .research_transcript_parser import load_v3a_call_rules, normalize_entity_key

    account = _authenticated_account(authorization)
    compiled = load_v3a_call_rules()
    cooldown_min = compiled.rules.radar_alert_thresholds.check_filings_cooldown_minutes
    max_ciks = compiled.rules.radar_alert_thresholds.check_filings_max_ciks_per_call
    now = lifecycle_clock.now()

    hooks = getattr(http_request.app.state, "v3a_call_audit_hooks", None)
    hook_dict = hooks if isinstance(hooks, Mapping) else {}
    cfg = _sec_events_config_from_hook(hook_dict)

    awaiting_entries: list[tuple[str, dict[str, Any]]] = []
    wanted_eks = set(request.entity_keys or [])
    for k, row in account_items(V3A_ACCOUNT_COMPANY_INDEX, account.account_id):
        if not isinstance(row, Mapping) or row.get("owner_id") != account.account_id:
            continue
        if not row.get("cik") or not row.get("awaiting_current_10q"):
            continue
        if request.topic_id and row.get("topic_id") != request.topic_id:
            continue
        if wanted_eks and row.get("entity_key") not in wanted_eks:
            continue
        # Enforce 30m cooldown per company index entry
        last_chk = row.get("last_filing_fingerprint_check_at")
        if not request.force and isinstance(last_chk, str) and last_chk:
            try:
                last_dt = datetime.fromisoformat(last_chk)
                if (now - last_dt).total_seconds() < cooldown_min * 60:
                    continue
            except ValueError:
                pass
        awaiting_entries.append((k, dict(row)))

    checked_ciks: list[str] = []
    triggered_ciks: list[str] = []
    created_inbox_ids: list[str] = []
    triggered_op_ids: list[str] = []
    runner_cache: list[Any] = []
    pending_async_jobs: list[tuple[FilingWatchSubscription, list[Any], ThesisLedger | None]] = []

    for idx_key, row in awaiting_entries[:max_ciks]:
        cik_val = cik10(str(row["cik"]))
        checked_ciks.append(cik_val)
        row["last_filing_fingerprint_check_at"] = now.isoformat()
        V3A_ACCOUNT_COMPANY_INDEX.put(idx_key, row)

        # Find or synthesize subscription for this CIK
        sub = next((s for s in _account_subscriptions(account.account_id) if s.cik == cik_val), None)
        if sub is None:
            sub = FilingWatchSubscription(
                account_id=account.account_id,
                topic_id=row.get("topic_id"),
                cik=cik_val,
                symbol=row.get("symbol"),
                company_name=row.get("company_name"),
                watched_channels=["call_commitment_verify"],
            )
        seen_call = set(seen_accessions_for_channel(sub, "call_verify"))
        try:
            scan_res, _ = scan_sec_material_events(
                cik_val,
                user_agent=cfg["user_agent"],
                lookback_days=max(sub.lookback_days, 120),
                l1_cache=cfg["l1_cache"],
                rules=cfg["rules"],
                transport=cfg["transport"],
                stream_transport=cfg["stream_transport"],
                limiter=cfg["limiter"],
                policy=cfg["policy"],
                symbol=sub.symbol,
                submissions_override=cfg["submissions_override"],
                facts_override=cfg["facts_override"],
            )
        except Exception:
            continue

        new_pf = [pf for pf in scan_res.periodic_filings if pf.accession not in seen_call]
        # Never fire Phase 2c on pre-call prior-quarter 10-Qs!
        call_dt_str = row.get("latest_call_date")
        if isinstance(call_dt_str, str) and len(call_dt_str.strip()) >= 10:
            try:
                call_dt = date.fromisoformat(call_dt_str.strip()[:10])
                new_pf = [
                    pf
                    for pf in new_pf
                    if (pf.filed_at.date() if isinstance(pf.filed_at, datetime) else pf.filed_at) >= call_dt
                ]
            except ValueError:
                pass
        if not new_pf:
            continue

        triggered_ciks.append(cik_val)
        ledger = _latest_confirmed_ledger(account.account_id, sub.topic_id)
        if request.async_dispatch:
            pending_async_jobs.append((sub, new_pf, ledger))
            continue

        if not runner_cache:
            r_obj, _sb = _resolve_v3a_runtime_for_account_id(account.account_id, hook_dict=hook_dict)
            runner_cache.append(r_obj)
        try:
            items = _run_v3a_phase2c_for_subscription(
                account_id=account.account_id,
                sub=sub,
                new_periodic_filings=new_pf,
                ledger=ledger,
                model_runner=runner_cache[0],
                as_of=None,
                cfg=cfg,
            )
        except Exception as p2c_exc:
            if "xbrl_indexing_lag" in str(p2c_exc):
                new_failed_c = {k_f: dict(v_f) for k_f, v_f in sub.failed_accessions.items()}
                for pf in new_pf:
                    new_failed_c.setdefault(pf.accession, {})["call_verify"] = "xbrl_indexing_lag"
                _save_radar_check_subscription(sub.model_copy(update={"failed_accessions": new_failed_c, "updated_at": now}))
            continue
        existing_inbox = _account_inbox_items(account.account_id)
        latest_pf_date = max((pf.filed_at for pf in new_pf), default=None)
        for v_it in items:
            persisted, is_new, is_mod = merge_v3a_item_into_inbox(v_it, existing_inbox, filing_date=latest_pf_date)
            if is_new or is_mod:
                CHANGE_INBOX_ITEMS.put(persisted.inbox_item_id, persisted)
                created_inbox_ids.append(persisted.inbox_item_id)
        # Mark periodic accessions as seen for call_verify
        new_seen = {k_s: dict(v_s) for k_s, v_s in sub.seen_accessions.items()}
        for pf in new_pf:
            new_seen.setdefault(pf.accession, {})["call_verify"] = "checked"
        _save_radar_check_subscription(sub.model_copy(update={"seen_accessions": new_seen, "updated_at": now}))

    if request.async_dispatch and pending_async_jobs:
        acct_id = account.account_id
        for job_sub, job_pf, job_ledger in pending_async_jobs:
            op_id_p2c = f"op_p2c_{uuid4().hex[:12]}"
            triggered_op_ids.append(op_id_p2c)

            def _bg_p2c(
                _sub: FilingWatchSubscription = job_sub,
                _pf: list[Any] = job_pf,
                _led: ThesisLedger | None = job_ledger,
            ) -> None:
                try:
                    r_bg, _sb_bg = _resolve_v3a_runtime_for_account_id(acct_id, hook_dict=hook_dict)
                    items_bg = _run_v3a_phase2c_for_subscription(
                        account_id=acct_id,
                        sub=_sub,
                        new_periodic_filings=_pf,
                        ledger=_led,
                        model_runner=r_bg,
                        as_of=None,
                        cfg=cfg,
                    )
                    now_bg = lifecycle_clock.now()
                    ex_inb = _account_inbox_items(acct_id)
                    lat_d = max((pf.filed_at for pf in _pf), default=None)
                    for v_it in items_bg:
                        pers, is_n, is_m = merge_v3a_item_into_inbox(v_it, ex_inb, filing_date=lat_d)
                        if is_n or is_m:
                            CHANGE_INBOX_ITEMS.put(pers.inbox_item_id, pers)
                    ns = {k_s: dict(v_s) for k_s, v_s in _sub.seen_accessions.items()}
                    for pf in _pf:
                        ns.setdefault(pf.accession, {})["call_verify"] = "checked"
                    _save_radar_check_subscription(_sub.model_copy(update={"seen_accessions": ns, "updated_at": now_bg}))
                except Exception as exc_bg:
                    if "xbrl_indexing_lag" in str(exc_bg):
                        nf = {k_f: dict(v_f) for k_f, v_f in _sub.failed_accessions.items()}
                        for pf in _pf:
                            nf.setdefault(pf.accession, {})["call_verify"] = "xbrl_indexing_lag"
                        _save_radar_check_subscription(_sub.model_copy(update={"failed_accessions": nf, "updated_at": lifecycle_clock.now()}))

            Thread(target=_bg_p2c, daemon=True, name=f"v3a-p2c-{op_id_p2c}").start()

        return JSONResponse(
            {
                "status": "accepted",
                "checked_ciks": checked_ciks,
                "triggered_ciks": triggered_ciks,
                "inbox_item_ids": [],
                "triggered_operation_ids": triggered_op_ids,
                "cooldown_minutes": cooldown_min,
            },
            status_code=202,
        )

    return {
        "checked_ciks": checked_ciks,
        "triggered_ciks": triggered_ciks,
        "inbox_item_ids": created_inbox_ids,
        "triggered_operation_ids": triggered_op_ids,
        "cooldown_minutes": cooldown_min,
    }


@app.patch(
    "/v2/research/call-audit/commitments/{commitment_id}",
    responses=ERROR_RESPONSES,
)
def patch_call_audit_commitment(
    commitment_id: str,
    request: CallAuditCommitmentPatchRequest,
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> dict[str, Any]:
    """D7 opt-out: mute or unmute a specific verbal commitment in the account-isolated V3a ledger."""
    from .research_call_collision import AccountVerbalCommitmentLedger

    account = _authenticated_account(authorization)
    vcl_key = f"v3a_vcl:{account.account_id}:{request.entity_key}"
    raw = V3A_VERBAL_COMMITMENT_LEDGER.get(vcl_key)
    if not isinstance(raw, Mapping) or raw.get("owner_id") != account.account_id:
        raise ApiProblem(404, "not_found", "Verbal commitment ledger not found.")
    ledger_obj = AccountVerbalCommitmentLedger.model_validate(raw)
    found = False
    new_cmts = []
    for c in ledger_obj.commitments:
        if c.commitment_id == commitment_id:
            found = True
            new_cmts.append(c.model_copy(update={"muted": request.muted, "status": "muted" if request.muted else ("pending_10q" if c.status == "muted" else c.status)}))
        else:
            new_cmts.append(c)
    if not found:
        raise ApiProblem(404, "not_found", "Commitment not found.")
    updated = ledger_obj.model_copy(update={"commitments": new_cmts, "updated_at": lifecycle_clock.now()})
    V3A_VERBAL_COMMITMENT_LEDGER.put(vcl_key, updated.model_dump(mode="json", exclude_none=True))
    _v3a_fast_cache_invalidate(account_id=account.account_id, entity_key=request.entity_key)
    return {"commitment_id": commitment_id, "entity_key": request.entity_key, "muted": request.muted}


@app.post(
    "/v2/research/call-audit/entities/merge",
    responses=ERROR_RESPONSES,
)
def merge_call_audit_entities(
    request: CallAuditEntityMergeRequest,
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> dict[str, Any]:
    """D1: Atomically merge a non-SEC alias entity_key into a canonical target_entity_key (advisory locked)."""
    from .research_call_collision import AccountVerbalCommitmentLedger
    from .research_call_verification import _register_manifest_key

    account = _authenticated_account(authorization)
    src_ek = request.source_entity_key.strip()
    tgt_ek = request.target_entity_key.strip()
    if src_ek == tgt_ek:
        raise ApiProblem(422, "invalid_request", "source_entity_key and target_entity_key must differ.")

    m_key = f"v3a_man:{account.account_id}"
    merged_commitments = [0]

    def _do_merge() -> None:
        # 1. Update v3a_entity_aliases
        alias_key = f"v3a_alias:{account.account_id}"
        raw_al = V3A_ENTITY_ALIASES.get(alias_key)
        al_doc = dict(raw_al) if isinstance(raw_al, Mapping) else {"owner_id": account.account_id, "aliases": {}}
        al_map = dict(al_doc.get("aliases") or {})
        al_map[src_ek.casefold()] = tgt_ek
        for a in request.aliases:
            if a.strip():
                al_map[a.strip().casefold()] = tgt_ek
        # Re-point any existing aliases that pointed to src_ek -> tgt_ek
        for k_a, v_a in list(al_map.items()):
            if v_a == src_ek:
                al_map[k_a] = tgt_ek
        al_doc["owner_id"] = account.account_id
        al_doc["aliases"] = al_map
        al_doc["updated_at"] = lifecycle_clock.now().isoformat()
        V3A_ENTITY_ALIASES.put(alias_key, al_doc)

        # 2. Merge v3a_verbal_commitment_ledger
        src_vcl_key = f"v3a_vcl:{account.account_id}:{src_ek}"
        tgt_vcl_key = f"v3a_vcl:{account.account_id}:{tgt_ek}"
        raw_src_v = V3A_VERBAL_COMMITMENT_LEDGER.get(src_vcl_key)
        raw_tgt_v = V3A_VERBAL_COMMITMENT_LEDGER.get(tgt_vcl_key)
        if isinstance(raw_src_v, Mapping) and raw_src_v.get("owner_id") == account.account_id:
            src_v = AccountVerbalCommitmentLedger.model_validate(raw_src_v)
            tgt_v = (
                AccountVerbalCommitmentLedger.model_validate(raw_tgt_v)
                if isinstance(raw_tgt_v, Mapping) and raw_tgt_v.get("owner_id") == account.account_id
                else AccountVerbalCommitmentLedger(owner_id=account.account_id, entity_key=tgt_ek)
            )
            by_cid = {c.commitment_id: c for c in tgt_v.commitments}
            for c in src_v.commitments:
                if c.commitment_id not in by_cid:
                    by_cid[c.commitment_id] = c.model_copy(update={"entity_key": tgt_ek})
                    merged_commitments[0] += 1
            by_bl = {(b.executive_name.casefold(), b.fiscal_period_key): b for b in tgt_v.executive_baselines}
            for b in src_v.executive_baselines:
                by_bl.setdefault((b.executive_name.casefold(), b.fiscal_period_key), b)
            new_tgt = tgt_v.model_copy(
                update={
                    "commitments": list(by_cid.values()),
                    "executive_baselines": list(by_bl.values()),
                    "updated_at": lifecycle_clock.now(),
                }
            )
            V3A_VERBAL_COMMITMENT_LEDGER.put(tgt_vcl_key, new_tgt.model_dump(mode="json", exclude_none=True))
            V3A_VERBAL_COMMITMENT_LEDGER.delete(src_vcl_key)
            _register_manifest_key(V3A_ACCOUNT_MANIFEST, account.account_id, "v3a_verbal_commitment_ledger", tgt_vcl_key)

        # 3. Merge v3a_account_company_index
        src_idx_key = f"v3a_idx:{account.account_id}:{src_ek}"
        tgt_idx_key = f"v3a_idx:{account.account_id}:{tgt_ek}"
        raw_si = V3A_ACCOUNT_COMPANY_INDEX.get(src_idx_key)
        raw_ti = V3A_ACCOUNT_COMPANY_INDEX.get(tgt_idx_key)
        if isinstance(raw_si, Mapping) and raw_si.get("owner_id") == account.account_id:
            if isinstance(raw_ti, Mapping) and raw_ti.get("owner_id") == account.account_id:
                merged_runs = list(raw_ti.get("recent_runs") or []) + list(raw_si.get("recent_runs") or [])
                merged_ti = dict(raw_ti)
                merged_ti["recent_runs"] = merged_runs[:20]
                merged_ti["updated_at"] = lifecycle_clock.now().isoformat()
                V3A_ACCOUNT_COMPANY_INDEX.put(tgt_idx_key, merged_ti)
            else:
                moved = dict(raw_si)
                moved["entity_key"] = tgt_ek
                moved["updated_at"] = lifecycle_clock.now().isoformat()
                V3A_ACCOUNT_COMPANY_INDEX.put(tgt_idx_key, moved)
                _register_manifest_key(V3A_ACCOUNT_MANIFEST, account.account_id, "v3a_account_company_index", tgt_idx_key)
            V3A_ACCOUNT_COMPANY_INDEX.delete(src_idx_key)

    V3A_ACCOUNT_MANIFEST.with_advisory_lock(m_key, _do_merge)
    _v3a_fast_cache_invalidate(account_id=account.account_id, entity_key=src_ek)
    _v3a_fast_cache_invalidate(account_id=account.account_id, entity_key=tgt_ek)
    return {
        "merged": True,
        "source_entity_key": src_ek,
        "target_entity_key": tgt_ek,
        "merged_commitments": merged_commitments[0],
    }


def _operation_owner_subject(request: Request) -> str:
    """Return the non-secret subject used to namespace operation receipts."""
    account = getattr(request.state, "model_account", None)
    if account is None:
        authorization = request.headers.get("Authorization")
        if authorization:
            account = _authenticated_account(authorization)
    return f"account:{account.account_id}" if account is not None else "anonymous"


def _require_operation_owner(request: Request, operation_id: str) -> str:
    subject = _operation_owner_subject(request)
    operations.require_owner(operation_id, subject)
    return subject


def _require_session_owner(request: Request, session_id: str) -> str:
    subject = _operation_owner_subject(request)
    if operations.owner_for_session(session_id) != subject:
        raise ApiProblem(404, "not_found", "Session not found.")
    return subject


def _market_credential_problem(error: MarketCredentialError) -> ApiProblem:
    return ApiProblem(
        error.status_code,
        error.code,
        error.message,
        retryable=error.status_code == 503,
        retry_after=30 if error.status_code == 503 else None,
    )


def _test_tushare_token(account_id: str, token: str | None) -> str:
    """One bounded daily-bar read through the account's own Tushare token; no diagnostics are returned."""
    if not token:
        return "unavailable"
    from .fin_data.reachability import default_probe
    if not default_probe().reachable("tushare"):  # mainland-only host: fail fast instead of waiting for a timeout
        return "unavailable"
    from .fin_data.adapters.tushare import TushareAdapter
    from .fin_data.cn import CnCode
    end = lifecycle_clock.now().date()
    adapter = TushareAdapter(token=token, credential_owner="user_byok", account_id=account_id, timeout=10.0, now_fn=lifecycle_clock.now)
    result = adapter.bars(CnCode("600519", "SSE", False), start=end - timedelta(days=10), end=end)
    return "ready" if result.status in ("ok", "partial", "empty") else "unavailable"


@app.get("/v1/account/market-data-config", response_model=MarketDataConfigResponse, include_in_schema=False)
def get_market_data_config(
    response: Response,
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> MarketDataConfigResponse:
    """Return account provider order and masked credential metadata only."""
    account = _authenticated_account(authorization)
    response.headers["Cache-Control"] = "no-store"
    return market_data_settings.snapshot(account.account_id)


@app.put("/v1/account/market-data-config", response_model=MarketDataConfigResponse, include_in_schema=False)
def update_market_data_config(
    request: MarketDataConfigUpdate,
    response: Response,
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> MarketDataConfigResponse:
    """Encrypt account-owned provider keys and update the bounded fallback order."""
    account = _authenticated_account(authorization)
    response.headers["Cache-Control"] = "no-store"
    try:
        return market_data_settings.update(account.account_id, request, now=lifecycle_clock.now())
    except MarketCredentialError as error:
        raise _market_credential_problem(error) from error


@app.post("/v1/account/market-data-config/test", response_model=MarketProviderTestResponse, include_in_schema=False)
def test_market_data_provider(
    request: MarketProviderTestRequest,
    response: Response,
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> MarketProviderTestResponse:
    """Perform one bounded read through a saved provider without exposing diagnostics."""
    account = _authenticated_account(authorization)
    response.headers["Cache-Control"] = "no-store"
    try:
        _order, credentials = market_data_settings.runtime(account.account_id)
    except MarketCredentialError as error:
        raise _market_credential_problem(error) from error
    if request.provider_id == "tushare":
        return MarketProviderTestResponse(provider_id="tushare", status=_test_tushare_token(account.account_id, credentials.get("tushare")))
    cutoff = lifecycle_clock.now().date() - timedelta(days=1)
    month_start = cutoff.replace(day=1)
    year_start = cutoff.replace(month=1, day=1)
    probe = MarketSnapshotRequest(
        assetIds=["GRID"],
        anchors={
            "year_start": year_start.isoformat(),
            "latest_month_start": month_start.isoformat(),
            "latest_completed_session": cutoff.isoformat(),
        },
        cutoff=cutoff.isoformat(),
        timezone="UTC",
        requestedAt=lifecycle_clock.now().isoformat(),
    )
    payload = build_snapshot_response(
        probe,
        provider_order=(request.provider_id,),
        provider_credentials={request.provider_id: credentials[request.provider_id]} if request.provider_id in credentials else {},
    )
    ready = any(item.get("status") in {"ok", "stale"} for item in payload.get("snapshots", []))
    return MarketProviderTestResponse(provider_id=request.provider_id, status="ready" if ready else "unavailable")


def _model_credential_problem(error: ModelCredentialError) -> ApiProblem:
    return ApiProblem(
        error.status_code,
        error.code,
        error.message,
        retryable=error.status_code == 503,
        retry_after=30 if error.status_code == 503 else None,
    )


@app.get("/v1/account/model-config", response_model=ModelConfigResponse, response_model_exclude_none=True, include_in_schema=False)
def get_model_config(
    response: Response,
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> ModelConfigResponse:
    """Return account model mode and masked personal configuration only."""
    account = _authenticated_account(authorization)
    response.headers["Cache-Control"] = "no-store"
    return model_settings.snapshot(account.account_id)


@app.put("/v1/account/model-config", response_model=ModelConfigResponse, response_model_exclude_none=True, include_in_schema=False)
def update_model_config(
    request: ModelConfigUpdate,
    response: Response,
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> ModelConfigResponse:
    """Encrypt and validate account-owned OpenAI-compatible credentials."""
    account = _authenticated_account(authorization)
    response.headers["Cache-Control"] = "no-store"
    try:
        return model_settings.update(account.account_id, request, now=lifecycle_clock.now())
    except ModelCredentialError as error:
        raise _model_credential_problem(error) from error


@app.delete("/v1/account/model-config", response_model=ModelConfigResponse, response_model_exclude_none=True, include_in_schema=False)
def delete_model_config(
    response: Response,
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> ModelConfigResponse:
    """Delete every account-owned model configuration field and ciphertext."""
    account = _authenticated_account(authorization)
    response.headers["Cache-Control"] = "no-store"
    model_settings.delete(account.account_id)
    return model_settings.snapshot(account.account_id)


@app.post("/v1/account/model-config/models", response_model=ModelCatalog, response_model_exclude_none=True, include_in_schema=False)
def discover_personal_models(request: ModelDiscoveryRequest, response: Response,
                             authorization: str | None = Header(default=None, alias="Authorization")) -> ModelCatalog:
    account = _authenticated_account(authorization)
    response.headers["Cache-Control"] = "no-store"
    try:
        return discover_models(account.account_id, request, model_settings)
    except ModelCredentialError as error:
        raise _model_credential_problem(error) from error


@app.post("/v1/account/model-config/test", response_model=ModelConfigTestResponse, response_model_exclude_none=True, include_in_schema=False)
def test_model_config(
    response: Response,
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> ModelConfigTestResponse:
    """Verify the selected model can issue a native tool call using a synthetic question."""
    from .chat_research_adapter import ChatResearchAdapter
    from .model_protocol import ModelToolDefinition, ModelTurnInput
    account = _authenticated_account(authorization)
    response.headers["Cache-Control"] = "no-store"
    try:
        settings, config = model_settings.runtime_configuration(account.account_id)
        if settings is None or config is None:
            return ModelConfigTestResponse(status="unavailable")
        # Only this synthetic call may try the capability before it is verified.
        provider = _personal_model_provider(dataclass_replace(settings, tools_verified=True), config, research=True)
        chat = config.protocol == "openai_chat_completions"
        adapter = ChatResearchAdapter(provider) if chat else provider
        tool = ModelToolDefinition("verify_connection", "Verify research tool support.", {
            "type": "object", "properties": {"value": {"type": "string"}}, "required": ["value"],
        })
        turn = ModelTurnInput("Use the provided tool.", "Call verify_connection with value ok.", (tool,), ())
        # Chat output-limit field support varies by endpoint. Use the same
        # minimal wire fields as a normal uncapped Chat turn.
        result = adapter.complete_turn(turn, timeout_seconds=30, max_output_tokens=256 if config.protocol == "anthropic_messages" else None)
        verified = (result.stop_class == "tool_calls" and len(result.tool_calls) == 1
                    and result.tool_calls[0].name == tool.name and result.tool_calls[0].arguments == {"value": "ok"})
    except ProviderFailure as error:
        return ModelConfigTestResponse(status="unavailable", upstream_status=error.upstream_status, parameter=error.parameter)
    except (ModelCredentialError, ApiProblem):
        return ModelConfigTestResponse(status="unavailable")
    recorded = model_settings.record_tools_result(config, verified)
    ready = verified and recorded
    return ModelConfigTestResponse(status="ready" if ready else "unavailable")


@app.get("/v1/account", include_in_schema=False)
def account_summary(authorization: str | None = Header(default=None, alias="Authorization")) -> JSONResponse:
    """Return server-authoritative plan and token quota state for the session."""

    account = _authenticated_account(authorization)
    return JSONResponse(
        {"account": {"account_id": account.account_id, "email": account.email}, **billing_ledger.snapshot(account.account_id, now=lifecycle_clock.now()),
         "research_model": configured_research_model()},
        headers={"Cache-Control": "no-store"},
    )


@app.post("/v1/billing/google-play/verify", include_in_schema=False)
def verify_google_play_subscription(
    request: GooglePlayVerifyRequest,
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> JSONResponse:
    """Verify a Play purchase server-side before granting subscription access."""

    account = _authenticated_account(authorization)
    credentials_path = os.getenv(
        "FORESIGHTNINE_GOOGLE_PLAY_CREDENTIALS",
        "/home/lxx/.config/google-play/service-account.json",
    ).strip()
    verifier = GooglePlaySubscriptionVerifier(credentials_path)
    try:
        expected_obfuscated_account_id = sha256(account.account_id.encode("utf-8")).hexdigest()
        verified = verifier.fetch(
            request.purchase_token,
            expected_product_id=request.product_id,
            expected_base_plan_id=request.base_plan_id,
            expected_obfuscated_account_id=expected_obfuscated_account_id,
        )
        snapshot = billing_ledger.apply_google_purchase(
            account.account_id,
            request.purchase_token,
            verified,
            now=lifecycle_clock.now(),
        )
        # Grant the verified entitlement before acknowledgement. A retry is
        # idempotent if the acknowledgement call transiently fails after the
        # durable entitlement write.
        if (
            verified.subscription_state not in {"pending", "on_hold", "canceled", "expired"}
            and verified.acknowledgement_state == "pending"
        ):
            verifier.acknowledge(request.purchase_token, verified.product_id)
    except BillingError as error:
        response = JSONResponse(
            {"schema_version": "v1", "error_code": error.code, "message": error.message, "retryable": error.status_code in {502, 503}},
            status_code=error.status_code,
            headers={"Cache-Control": "no-store"},
        )
        if error.retry_after is not None:
            response.headers["Retry-After"] = str(error.retry_after)
        return response
    return JSONResponse(
        jsonable_encoder({"verified": True, "purchase_state": verified.subscription_state, **snapshot}),
        headers={"Cache-Control": "no-store"},
    )


@app.post("/v1/billing/google-play/restore", include_in_schema=False)
def restore_google_play_subscription(
    request: GooglePlayVerifyRequest,
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> JSONResponse:
    """Use the same idempotent server verification path when restoring access."""

    return verify_google_play_subscription(request, authorization)


@app.get("/v1/search/candidates", response_model=SearchCandidatesResponse, response_model_exclude_none=True, responses=ERROR_RESPONSES, operation_id="searchEvidenceCandidates")
def search_evidence_candidates(
    http_request: Request,
    query: Annotated[str, Query(min_length=1, max_length=70)],
    limit: Annotated[int, Query(ge=1, le=10)] = 5,
) -> SearchCandidatesResponse:
    """Return unverified project-search candidates or an explicit client fallback.

    The endpoint never fetches a candidate URL, does not send candidate text to
    the challenge model, and does not create an EvidenceItem.  A user selection
    must take the normal canonical evidence-submission path.
    """
    return _search_candidates(query, limit, http_request)


@app.post("/v1/sessions", response_model=SessionOperationResponse, response_model_exclude_none=True, status_code=201, responses=ERROR_RESPONSES, operation_id="createSession")
def create_session(request: CreateSessionRequest, response: Response, idempotency_key: IdempotencyKey, http_request: Request) -> SessionOperationResponse:
    _validate_request(request, "CreateSessionRequest")
    prepared: dict[str, ResearchSession] = {}

    def build(operation_id: str) -> tuple[ResearchSession, str]:
        session_id = deterministic_id("session", operation_id)
        payload = {"session_id": session_id, "status": "DRAFT", "expires_at": lifecycle_clock.now() + timedelta(hours=24)}
        metadata = _metadata(payload, "mock:session", "Deterministic anonymous session")
        metadata["created_at"] = lifecycle_clock.now()
        session = ResearchSession(**metadata, **payload)
        validate_payload(session, "ResearchSession")
        prepared[operation_id] = session
        return session, session_id

    def commit(operation_id: str, _result: BaseModel) -> None:
        session = prepared[operation_id]
        SESSIONS[session.session_id] = session
        operations.associate_session(operation_id, session.session_id)

    def rollback(operation_id: str, _result: BaseModel) -> None:
        session = prepared.get(operation_id)
        if session is not None:
            SESSIONS.pop(session.session_id, None)

    result, replayed = operations.execute(
        endpoint="/v1/sessions",
        idempotency_key=idempotency_key,
        owner_subject=_operation_owner_subject(http_request),
        request_payload=_request_payload(request),
        response_model=SessionOperationResponse,
        result_field="session",
        build_result=build,
        commit_result=commit,
        rollback_result=rollback,
    )
    _mark_replay(response, replayed)
    return result


@app.post("/v1/challenges", response_model=ChallengeOperationResponse, response_model_exclude_none=True, status_code=201, responses=ERROR_RESPONSES, operation_id="createChallenge")
def create_challenge(request: CreateChallengeRequest, response: Response, idempotency_key: IdempotencyKey, http_request: Request) -> ChallengeOperationResponse:
    _validate_request(request, "CreateChallengeRequest")
    provider, personal_provider = _model_provider_for_request(http_request)
    if request.session_id not in SESSIONS:
        raise ApiProblem(404, "not_found", "Session not found.")
    _require_session_owner(http_request, request.session_id)
    prepared: dict[str, tuple[ThesisDocument, ChallengeRecord, int | None]] = {}

    def build(operation_id: str) -> tuple[ChallengeRecord, str]:
        _bind_operation_session(operation_id, request.session_id)
        thesis = research_provider.thesis(
            operation_id=operation_id,
            session_id=request.session_id,
            raw_text=request.thesis,
            capital=request.capital,
            base_currency=request.base_currency,
            private_evidence=request.user_private_evidence_claims,
        )
        challenge_id = deterministic_id("challenge", operation_id)
        draft = _generate_challenge_with_budget(provider, http_request, operation_id, request.session_id,
            ChallengeInput(
                operation_id=operation_id, challenge_id=challenge_id, thesis_id=thesis.thesis_id,
                claim=request.thesis, turn=1, status="CHALLENGING",
                private_evidence_declared=request.user_private_evidence_claims,
                cancel_event=operations.cancel_event(operation_id),
            )
        )
        _raise_if_operation_cancelled(operation_id)
        challenge = _challenge_from_draft(
            draft, operation_id=operation_id, thesis_id=thesis.thesis_id, challenge_id=challenge_id,
            turn=1, status="CHALLENGING", private_evidence_declared=request.user_private_evidence_claims,
            provider=provider, personal_provider=personal_provider,
        )
        prepared[operation_id] = (thesis, challenge, draft.total_tokens)
        return challenge, challenge_id

    def commit(operation_id: str, _result: BaseModel) -> None:
        thesis, challenge, total_tokens = prepared[operation_id]
        THESES[thesis.thesis_id] = thesis
        CHALLENGES[challenge.challenge_id] = challenge
        CHALLENGE_TURNS[challenge.challenge_id] = 1
        CHALLENGE_OPERATION_IDS[challenge.challenge_id] = operation_id
        _store_challenge_operation_result(operation_id, challenge)
        _settle_model_call(http_request, operation_id, total_tokens)

    def rollback(operation_id: str, _result: BaseModel) -> None:
        staged = prepared.get(operation_id)
        if staged is not None:
            thesis, challenge, _total_tokens = staged
            _remove_challenge_operation_result(operation_id, challenge)
            if CHALLENGE_OPERATION_IDS.get(challenge.challenge_id) == operation_id:
                CHALLENGE_OPERATION_IDS.pop(challenge.challenge_id, None)
                CHALLENGE_TURNS.pop(challenge.challenge_id, None)
                CHALLENGES.pop(challenge.challenge_id, None)
                THESES.pop(thesis.thesis_id, None)
        _release_model_call(http_request)

    result, replayed = operations.execute(
        endpoint="/v1/challenges",
        idempotency_key=idempotency_key,
        owner_subject=_operation_owner_subject(http_request),
        request_payload=_request_payload(request),
        response_model=ChallengeOperationResponse,
        result_field="challenge",
        build_result=build,
        session_id=request.session_id,
        commit_result=commit,
        rollback_result=rollback,
    )
    _mark_replay(response, replayed)
    return result


@app.post("/v1/challenges/async", response_model=OperationResponse, response_model_exclude_none=True, status_code=202, responses=ERROR_RESPONSES, operation_id="startChallengeStream", include_in_schema=False)
def start_challenge_stream(request: CreateChallengeRequest, response: Response, idempotency_key: IdempotencyKey, http_request: Request) -> OperationResponse:
    """Accept an initial challenge as a cancellable operation before provider work starts."""
    _validate_request(request, "CreateChallengeRequest")
    provider, personal_provider = _model_provider_for_request(http_request)
    if request.session_id not in SESSIONS:
        raise ApiProblem(404, "not_found", "Session not found.")
    _require_session_owner(http_request, request.session_id)
    prepared: dict[str, tuple[ThesisDocument, ChallengeRecord, int | None]] = {}

    def before_accept(operation_id: str) -> None:
        _bind_operation_session(operation_id, request.session_id)

    def build(operation_id: str) -> tuple[ChallengeRecord, str]:
        _raise_if_operation_cancelled(operation_id)
        thesis = research_provider.thesis(
            operation_id=operation_id,
            session_id=request.session_id,
            raw_text=request.thesis,
            capital=request.capital,
            base_currency=request.base_currency,
            private_evidence=request.user_private_evidence_claims,
        )
        _raise_if_operation_cancelled(operation_id)
        challenge_id = deterministic_id("challenge", operation_id)
        draft = _generate_challenge_with_budget(provider, http_request, operation_id, request.session_id,
            ChallengeInput(
                operation_id=operation_id, challenge_id=challenge_id, thesis_id=thesis.thesis_id,
                claim=request.thesis, turn=1, status="CHALLENGING",
                private_evidence_declared=request.user_private_evidence_claims,
                cancel_event=operations.cancel_event(operation_id),
            )
        )
        _raise_if_operation_cancelled(operation_id)
        challenge = _challenge_from_draft(
            draft, operation_id=operation_id, thesis_id=thesis.thesis_id, challenge_id=challenge_id,
            turn=1, status="CHALLENGING", private_evidence_declared=request.user_private_evidence_claims,
            provider=provider, personal_provider=personal_provider,
        )
        prepared[operation_id] = (thesis, challenge, draft.total_tokens)
        return challenge, challenge_id

    def commit(operation_id: str, _result: BaseModel) -> None:
        thesis, challenge, total_tokens = prepared[operation_id]
        THESES[thesis.thesis_id] = thesis
        CHALLENGES[challenge.challenge_id] = challenge
        CHALLENGE_TURNS[challenge.challenge_id] = 1
        CHALLENGE_OPERATION_IDS[challenge.challenge_id] = operation_id
        _store_challenge_operation_result(operation_id, challenge)
        _settle_model_call(http_request, operation_id, total_tokens)

    def rollback(operation_id: str, _result: BaseModel) -> None:
        staged = prepared.get(operation_id)
        if staged is not None:
            thesis, challenge, _total_tokens = staged
            _remove_challenge_operation_result(operation_id, challenge)
            if CHALLENGE_OPERATION_IDS.get(challenge.challenge_id) == operation_id:
                CHALLENGE_OPERATION_IDS.pop(challenge.challenge_id, None)
                CHALLENGE_TURNS.pop(challenge.challenge_id, None)
                CHALLENGES.pop(challenge.challenge_id, None)
                THESES.pop(thesis.thesis_id, None)
        _release_model_call(http_request)

    result, replayed = operations.submit_async(
        endpoint="/v1/challenges/async", idempotency_key=idempotency_key,
        owner_subject=_operation_owner_subject(http_request),
        request_payload=_request_payload(request), result_field="challenge", build_result=_release_model_on_failure(http_request, build),
        before_accept=before_accept, session_id=request.session_id,
        commit_result=commit, rollback_result=rollback,
    )
    _mark_replay(response, replayed)
    return result


@app.get("/v1/challenges/{challenge_id}", response_model=ChallengeOperationResponse, response_model_exclude_none=True, responses=ERROR_RESPONSES, operation_id="getChallenge", include_in_schema=False)
def get_challenge(
    http_request: Request,
    challenge_id: str,
    operation_id: Annotated[str | None, Query(min_length=8, max_length=160)] = None,
) -> ChallengeOperationResponse:
    latest_challenge = CHALLENGES.get(challenge_id)
    if not latest_challenge:
        raise ApiProblem(404, "not_found", "Challenge not found.")
    challenge = latest_challenge
    if operation_id is not None:
        # The explicit receipt route survives process restart: both the
        # terminal status and the result reference are read from durable
        # operation state, not the compatibility in-memory association.
        _require_operation_owner(http_request, operation_id)
        try:
            operation = operations._cache_operation(operation_id)
        except ApiProblem as error:
            raise ApiProblem(409, "lifecycle_conflict", "Challenge result has no matching completed operation receipt.") from error
        complete_events = [
            event for event in operations.store.get_events(operation_id)
            if event.get("event") == "operation.complete" and event.get("result_ref") == challenge_id
        ]
        if operation.status != "completed" or len(complete_events) != 1:
            raise ApiProblem(409, "lifecycle_conflict", "Challenge result has no matching completed operation receipt.")
        result_hash = complete_events[0].get("result_hash")
        immutable_result = CHALLENGE_OPERATION_RESULTS.get(operation_id)
        if immutable_result is None:
            # Compatibility for receipts created before operation-bound result
            # storage: only the still-current version may be returned.
            immutable_result = latest_challenge if latest_challenge.content_hash == result_hash else None
        if immutable_result is None or immutable_result.challenge_id != challenge_id or immutable_result.content_hash != result_hash:
            raise ApiProblem(409, "lifecycle_conflict", "Challenge result version does not match its completed operation receipt.")
        challenge = immutable_result
    else:
        # Preserve existing callers while new callers supply operation_id for
        # restart-durable receipt lookup.
        remembered_operation_id = CHALLENGE_OPERATION_IDS.get(challenge_id)
        if remembered_operation_id:
            _require_operation_owner(http_request, remembered_operation_id)
        operation = operations.operations.get(remembered_operation_id) if remembered_operation_id else None
    if operation is None:
        raise ApiProblem(409, "lifecycle_conflict", "Challenge result has no retained operation receipt.")
    return ChallengeOperationResponse(operation=operation, challenge=challenge)


@app.post("/v1/challenges/{challenge_id}/messages", response_model=ChallengeOperationResponse, response_model_exclude_none=True, responses=ERROR_RESPONSES, operation_id="addChallengeMessage")
def add_challenge_message(challenge_id: str, request: ChallengeMessageRequest, response: Response, idempotency_key: IdempotencyKey, http_request: Request) -> ChallengeOperationResponse:
    _validate_request(request, "ChallengeMessageRequest")
    provider, personal_provider = _model_provider_for_request(http_request)
    session_id = _session_for_challenge(challenge_id)
    if session_id is not None:
        _require_session_owner(http_request, session_id)
    prepared: dict[str, tuple[ChallengeRecord, ChallengeRecord, int, str | None, int | None]] = {}

    def build(operation_id: str) -> tuple[ChallengeRecord, str]:
        current = CHALLENGES.get(challenge_id)
        if not current:
            raise ApiProblem(404, "not_found", "Challenge not found.")
        if current.status not in {"CHALLENGING", "EVIDENCE_REQUIRED"}:
            raise ApiProblem(409, "invalid_state_transition", f"Message command cannot transition from {current.status}.")
        session_id = THESES[current.thesis_id].session_id
        _bind_operation_session(operation_id, session_id)
        turn = CHALLENGE_TURNS[challenge_id] + 1
        attached = tuple(item for item in EVIDENCE.values() if item.challenge_id == challenge_id)
        draft = _generate_challenge_with_budget(provider, http_request, operation_id, session_id,
            ChallengeInput(
                operation_id=operation_id, challenge_id=challenge_id, thesis_id=current.thesis_id,
                claim=request.message, turn=turn, status="EVIDENCE_REQUIRED",
                private_evidence_declared=current.private_evidence_declared,
                evidence_ids=tuple(item.evidence_id for item in attached if item.independently_reviewable),
                evidence_grades=tuple((item.evidence_id, item.grade) for item in attached),
                untrusted_text=_untrusted_evidence_text(attached),
                cancel_event=operations.cancel_event(operation_id),
            )
        )
        _raise_if_operation_cancelled(operation_id)
        updated = _challenge_from_draft(
            draft, operation_id=operation_id, thesis_id=current.thesis_id, challenge_id=challenge_id,
            turn=turn, status=_challenge_status(draft), private_evidence_declared=current.private_evidence_declared,
            provider=provider, personal_provider=personal_provider,
        )
        prepared[operation_id] = (current, updated, CHALLENGE_TURNS[challenge_id], CHALLENGE_OPERATION_IDS.get(challenge_id), draft.total_tokens)
        return updated, challenge_id

    def commit(operation_id: str, _result: BaseModel) -> None:
        previous, updated, previous_turn, _previous_operation_id, total_tokens = prepared[operation_id]

        def apply() -> None:
            CHALLENGES[challenge_id] = updated
            CHALLENGE_TURNS[challenge_id] = previous_turn + 1
            CHALLENGE_OPERATION_IDS[challenge_id] = operation_id
            _store_challenge_operation_result(operation_id, updated)
            _settle_model_call(http_request, operation_id, total_tokens)

        _commit_challenge_mutation(challenge_id, expected=previous, expected_turn=previous_turn, operation=apply)

    def rollback(operation_id: str, _result: BaseModel) -> None:
        staged = prepared.get(operation_id)
        if staged is not None and CHALLENGE_OPERATION_IDS.get(challenge_id) == operation_id:
            previous, _updated, previous_turn, previous_operation_id, _total_tokens = staged
            _remove_challenge_operation_result(operation_id, _updated)
            CHALLENGES[challenge_id] = previous
            CHALLENGE_TURNS[challenge_id] = previous_turn
            if previous_operation_id is None:
                CHALLENGE_OPERATION_IDS.pop(challenge_id, None)
            else:
                CHALLENGE_OPERATION_IDS[challenge_id] = previous_operation_id
        _release_model_call(http_request)

    result, replayed = operations.execute(
        endpoint=f"/v1/challenges/{challenge_id}/messages",
        idempotency_key=idempotency_key,
        owner_subject=_operation_owner_subject(http_request),
        request_payload=_request_payload(request),
        response_model=ChallengeOperationResponse,
        result_field="challenge",
        build_result=build,
        session_id=session_id,
        commit_result=commit,
        rollback_result=rollback,
    )
    _mark_replay(response, replayed)
    return result


@app.post("/v1/challenges/{challenge_id}/messages/async", response_model=OperationResponse, response_model_exclude_none=True, status_code=202, responses=ERROR_RESPONSES, operation_id="startChallengeMessageStream")
def start_challenge_message_stream(challenge_id: str, request: ChallengeMessageRequest, response: Response, idempotency_key: IdempotencyKey, http_request: Request) -> OperationResponse:
    """Start a Phase 3 message without waiting for its provider runner."""
    _validate_request(request, "ChallengeMessageRequest")
    provider, personal_provider = _model_provider_for_request(http_request)
    session_id = _session_for_challenge(challenge_id)
    if session_id is not None:
        _require_session_owner(http_request, session_id)
    prepared: dict[str, tuple[ChallengeRecord, ChallengeRecord, int, str | None, int | None]] = {}

    def before_accept(operation_id: str) -> None:
        current = CHALLENGES.get(challenge_id)
        if not current:
            raise ApiProblem(404, "not_found", "Challenge not found.")
        if current.status not in {"CHALLENGING", "EVIDENCE_REQUIRED"}:
            raise ApiProblem(409, "invalid_state_transition", f"Message command cannot transition from {current.status}.")
        session_id = THESES[current.thesis_id].session_id
        _bind_operation_session(operation_id, session_id)

    def build(operation_id: str) -> tuple[ChallengeRecord, str]:
        current = CHALLENGES.get(challenge_id)
        if not current:
            raise ApiProblem(404, "not_found", "Challenge not found.")
        if current.status not in {"CHALLENGING", "EVIDENCE_REQUIRED"}:
            raise ApiProblem(409, "invalid_state_transition", f"Message command cannot transition from {current.status}.")
        turn = CHALLENGE_TURNS[challenge_id] + 1
        attached = tuple(item for item in EVIDENCE.values() if item.challenge_id == challenge_id)
        draft = _generate_challenge_with_budget(provider, http_request, operation_id, session_id, ChallengeInput(
            operation_id=operation_id, challenge_id=challenge_id, thesis_id=current.thesis_id,
            claim=request.message, turn=turn, status=current.status,
            private_evidence_declared=current.private_evidence_declared,
            evidence_ids=tuple(item.evidence_id for item in attached if item.independently_reviewable),
            evidence_grades=tuple((item.evidence_id, item.grade) for item in attached),
            untrusted_text=_untrusted_evidence_text(attached), cancel_event=operations.cancel_event(operation_id),
        ))
        _raise_if_operation_cancelled(operation_id)
        updated = _challenge_from_draft(
            draft, operation_id=operation_id, thesis_id=current.thesis_id, challenge_id=challenge_id,
            turn=turn, status=_challenge_status(draft), private_evidence_declared=current.private_evidence_declared,
            provider=provider, personal_provider=personal_provider,
        )
        prepared[operation_id] = (current, updated, CHALLENGE_TURNS[challenge_id], CHALLENGE_OPERATION_IDS.get(challenge_id), draft.total_tokens)
        return updated, challenge_id

    def commit(operation_id: str, _result: BaseModel) -> None:
        previous, updated, previous_turn, _previous_operation_id, total_tokens = prepared[operation_id]

        def apply() -> None:
            CHALLENGES[challenge_id] = updated
            CHALLENGE_TURNS[challenge_id] = previous_turn + 1
            CHALLENGE_OPERATION_IDS[challenge_id] = operation_id
            _store_challenge_operation_result(operation_id, updated)
            _settle_model_call(http_request, operation_id, total_tokens)

        _commit_challenge_mutation(challenge_id, expected=previous, expected_turn=previous_turn, operation=apply)

    def rollback(operation_id: str, _result: BaseModel) -> None:
        staged = prepared.get(operation_id)
        if staged is not None and CHALLENGE_OPERATION_IDS.get(challenge_id) == operation_id:
            previous, _updated, previous_turn, previous_operation_id, _total_tokens = staged
            _remove_challenge_operation_result(operation_id, _updated)
            CHALLENGES[challenge_id] = previous
            CHALLENGE_TURNS[challenge_id] = previous_turn
            if previous_operation_id is None:
                CHALLENGE_OPERATION_IDS.pop(challenge_id, None)
            else:
                CHALLENGE_OPERATION_IDS[challenge_id] = previous_operation_id
        _release_model_call(http_request)

    result, replayed = operations.submit_async(
        endpoint=f"/v1/challenges/{challenge_id}/messages/async", idempotency_key=idempotency_key,
        owner_subject=_operation_owner_subject(http_request),
        request_payload=_request_payload(request), result_field="challenge", build_result=_release_model_on_failure(http_request, build),
        before_accept=before_accept,
        session_id=session_id,
        commit_result=commit, rollback_result=rollback,
    )
    _mark_replay(response, replayed)
    return result


@app.post("/v1/challenges/{challenge_id}/evidence", response_model=ChallengeOperationResponse, response_model_exclude_none=True, responses=ERROR_RESPONSES, operation_id="addChallengeEvidence")
def add_challenge_evidence(challenge_id: str, request: EvidenceSubmissionRequest, response: Response, idempotency_key: IdempotencyKey, http_request: Request) -> ChallengeOperationResponse:
    _validate_request(request, "EvidenceSubmissionRequest")
    provider, personal_provider = _model_provider_for_request(http_request)
    session_id = _session_for_challenge(challenge_id)
    if session_id is not None:
        _require_session_owner(http_request, session_id)
    has_search_provider = request.search_provider is not None
    has_search_result_hash = request.search_result_hash is not None
    if has_search_provider != has_search_result_hash:
        raise ApiProblem(422, "validation_error", "Search evidence provenance requires both a provider and result hash.")
    independently_reviewable = evidence_provider.validate_client_bundle(SearchEvidenceBundle(
        url=str(request.url) if request.url is not None else None,
        title=request.title,
        published_at=request.published_at,
        retrieved_at=request.retrieved_at,
        excerpt=request.excerpt,
        user_note=request.user_note,
        supplied_content_hash=request.content_hash,
        search_provider=request.search_provider,
        search_result_hash=request.search_result_hash,
    ))
    prepared: dict[str, tuple[ChallengeRecord, ChallengeRecord, EvidenceItem, EvidenceItem | None, int, str | None, int | None]] = {}

    def build(operation_id: str) -> tuple[ChallengeRecord, str]:
        current = CHALLENGES.get(challenge_id)
        if not current:
            raise ApiProblem(404, "not_found", "Challenge not found.")
        if current.status != "EVIDENCE_REQUIRED":
            raise ApiProblem(409, "invalid_state_transition", f"Evidence command cannot transition from {current.status}.")
        session_id = THESES[current.thesis_id].session_id
        _bind_operation_session(operation_id, session_id)
        evidence_id = deterministic_id("evidence", operation_id)
        evidence_payload: dict[str, Any] = {
            "evidence_id": evidence_id,
            "challenge_id": challenge_id,
            "source_type": "commentary" if independently_reviewable else "user_private",
            "title": request.title,
            "retrieved_at": request.retrieved_at,
            "excerpt": request.excerpt,
            "user_note": request.user_note,
            # A client URL is independently reviewable, not independently
            # verified by this API. Keep third-party fallback evidence at C.
            "grade": "C" if independently_reviewable else "D",
            "supports_or_challenges": "context",
            "independently_reviewable": independently_reviewable,
        }
        if request.url is not None:
            evidence_payload["url"] = str(request.url)
        if request.publisher is not None:
            evidence_payload["publisher"] = request.publisher
        if request.published_at is not None:
            evidence_payload["published_at"] = request.published_at
        if request.search_provider is not None:
            evidence_payload["search_provider"] = request.search_provider
            evidence_payload["search_result_hash"] = request.search_result_hash
        evidence = EvidenceItem(**_metadata(evidence_payload, "client:evidence", "Client submitted evidence", "user_submitted"), **evidence_payload)
        validate_payload(evidence, "EvidenceItem")
        turn = CHALLENGE_TURNS[challenge_id] + 1
        attached = tuple(item for item in EVIDENCE.values() if item.challenge_id == challenge_id)
        attached = (*attached, evidence)
        draft = _generate_challenge_with_budget(provider, http_request, operation_id, session_id,
            ChallengeInput(
                operation_id=operation_id, challenge_id=challenge_id, thesis_id=current.thesis_id,
                claim=current.claims[0], turn=turn, status="CHALLENGING",
                private_evidence_declared=current.private_evidence_declared or not independently_reviewable,
                evidence_ids=tuple(item.evidence_id for item in attached if item.independently_reviewable),
                evidence_grades=tuple((item.evidence_id, item.grade) for item in attached),
                untrusted_text=_untrusted_evidence_text(attached),
                cancel_event=operations.cancel_event(operation_id),
            )
        )
        _raise_if_operation_cancelled(operation_id)
        updated = _challenge_from_draft(
            draft, operation_id=operation_id, thesis_id=current.thesis_id, challenge_id=challenge_id,
            turn=turn, status=_challenge_status(draft),
            private_evidence_declared=current.private_evidence_declared or not independently_reviewable,
            provider=provider, personal_provider=personal_provider,
        )
        prepared[operation_id] = (
            current, updated, evidence, EVIDENCE.get(evidence_id), CHALLENGE_TURNS[challenge_id],
            CHALLENGE_OPERATION_IDS.get(challenge_id), draft.total_tokens,
        )
        return updated, challenge_id

    def commit(operation_id: str, _result: BaseModel) -> None:
        previous, updated, evidence, _previous_evidence, previous_turn, _previous_operation_id, total_tokens = prepared[operation_id]

        def apply() -> None:
            EVIDENCE[evidence.evidence_id] = evidence
            CHALLENGES[challenge_id] = updated
            CHALLENGE_TURNS[challenge_id] = previous_turn + 1
            CHALLENGE_OPERATION_IDS[challenge_id] = operation_id
            _store_challenge_operation_result(operation_id, updated)
            _settle_model_call(http_request, operation_id, total_tokens)

        _commit_challenge_mutation(challenge_id, expected=previous, expected_turn=previous_turn, operation=apply)

    def rollback(operation_id: str, _result: BaseModel) -> None:
        staged = prepared.get(operation_id)
        if staged is not None and CHALLENGE_OPERATION_IDS.get(challenge_id) == operation_id:
            previous, _updated, evidence, previous_evidence, previous_turn, previous_operation_id, _total_tokens = staged
            _remove_challenge_operation_result(operation_id, _updated)
            CHALLENGES[challenge_id] = previous
            CHALLENGE_TURNS[challenge_id] = previous_turn
            if previous_evidence is None:
                EVIDENCE.pop(evidence.evidence_id, None)
            else:
                EVIDENCE[evidence.evidence_id] = previous_evidence
            if previous_operation_id is None:
                CHALLENGE_OPERATION_IDS.pop(challenge_id, None)
            else:
                CHALLENGE_OPERATION_IDS[challenge_id] = previous_operation_id
        _release_model_call(http_request)

    result, replayed = operations.execute(
        endpoint=f"/v1/challenges/{challenge_id}/evidence",
        idempotency_key=idempotency_key,
        owner_subject=_operation_owner_subject(http_request),
        request_payload=_request_payload(request),
        response_model=ChallengeOperationResponse,
        result_field="challenge",
        build_result=build,
        session_id=session_id,
        commit_result=commit,
        rollback_result=rollback,
    )
    _mark_replay(response, replayed)
    return result


def _normal_confirmation_failures(challenge: ChallengeRecord) -> list[ErrorDetail]:
    failures: list[ErrorDetail] = []
    total = sum(score.score for score in challenge.rubric_scores)
    if total < NORMAL_CONFIRM_MINIMUM_TOTAL:
        failures.append(ErrorDetail(
            location="challenge/rubric_scores/total",
            message=f"Rubric total {total}/40 is below the required {NORMAL_CONFIRM_MINIMUM_TOTAL}/40.",
        ))

    for criterion in NORMAL_CONFIRM_CRITICAL_CRITERIA:
        criterion_scores = [score.score for score in challenge.rubric_scores if score.criterion == criterion]
        if len(criterion_scores) != 1:
            failures.append(ErrorDetail(
                location=f"challenge/rubric_scores/{criterion}",
                message="Exactly one score is required for this critical rubric criterion.",
            ))
        elif criterion_scores[0] < NORMAL_CONFIRM_MINIMUM_CRITICAL_SCORE:
            failures.append(ErrorDetail(
                location=f"challenge/rubric_scores/{criterion}",
                message=(
                    f"Critical rubric score {criterion_scores[0]}/4 is below the required "
                    f"{NORMAL_CONFIRM_MINIMUM_CRITICAL_SCORE}/4."
                ),
            ))

    if challenge.missing_evidence:
        failures.append(ErrorDetail(
            location="challenge/missing_evidence",
            message=f"{len(challenge.missing_evidence)} major evidence gap(s) remain.",
        ))
    if challenge.unresolved_issues:
        failures.append(ErrorDetail(
            location="challenge/unresolved_issues",
            message=f"{len(challenge.unresolved_issues)} major unresolved issue(s) remain.",
        ))
    if not any(item.challenge_id == challenge.challenge_id and item.independently_reviewable for item in EVIDENCE.values()):
        failures.append(ErrorDetail(
            location="challenge/evidence",
            message="Normal confirmation requires at least one independently reviewable evidence item.",
        ))
    return failures


def _confirmed_challenge(
    current: ChallengeRecord,
    *,
    operation_id: str,
    turn: int,
    confirmation: str,
    reservation_note: str | None,
) -> ChallengeRecord:
    metadata_fields = {"schema_version", "created_at", "source_refs", "content_hash"}
    payload = current.model_dump(mode="json", exclude=metadata_fields, exclude_none=True)
    payload.update({
        "turn_id": deterministic_id("turn", f"{current.challenge_id}:{turn}"),
        "user_confirmation": confirmation,
        "status": "CONFIRMED",
    })
    if reservation_note is None:
        payload.pop("reservation_note", None)
    else:
        payload["reservation_note"] = reservation_note

    confirmation_ref = SourceRef(
        ref_id=deterministic_id("confirmation", operation_id),
        source_type="user_submitted",
        label="Explicit user challenge confirmation",
    )
    refs = (*current.source_refs, confirmation_ref)
    hash_input = {
        "schema_version": "v1",
        "source_refs": [ref.model_dump(mode="json", exclude_none=True) for ref in refs],
        **payload,
    }
    updated = ChallengeRecord(
        schema_version="v1",
        created_at=lifecycle_clock.now(),
        source_refs=refs,
        content_hash=content_hash(hash_input),
        **payload,
    )
    validate_payload(updated, "ChallengeRecord")
    return updated


@app.post("/v1/challenges/{challenge_id}/confirm", response_model=ChallengeOperationResponse, response_model_exclude_none=True, responses=ERROR_RESPONSES, operation_id="confirmChallenge")
def confirm_challenge(challenge_id: str, request: ConfirmChallengeRequest, response: Response, idempotency_key: IdempotencyKey, http_request: Request) -> ChallengeOperationResponse:
    _validate_request(request, "ConfirmChallengeRequest")
    session_id = _session_for_challenge(challenge_id)
    if session_id is not None:
        _require_session_owner(http_request, session_id)
    reservation = request.command == "CONFIRM_WITH_RESERVATIONS"
    prepared: dict[str, tuple[ChallengeRecord, ChallengeRecord, int, str | None]] = {}

    def build(operation_id: str) -> tuple[ChallengeRecord, str]:
        current = CHALLENGES.get(challenge_id)
        if not current:
            raise ApiProblem(404, "not_found", "Challenge not found.")
        if reservation and current.status not in {"CHALLENGING", "EVIDENCE_REQUIRED"}:
            raise ApiProblem(409, "invalid_state_transition", "Reservation command is only legal before confirmation.")
        if not reservation and current.status != "CHALLENGING":
            raise ApiProblem(409, "invalid_state_transition", "Normal confirmation is only legal from CHALLENGING.")
        if not reservation:
            failures = _normal_confirmation_failures(current)
            if failures:
                raise ApiProblem(
                    409,
                    "confirmation_requirements_not_met",
                    "Normal confirmation requires a passing rubric and no major gaps; use CONFIRM_WITH_RESERVATIONS to confirm early.",
                    details=failures,
                )
        turn = CHALLENGE_TURNS[challenge_id] + 1
        updated = _confirmed_challenge(
            current,
            operation_id=operation_id,
            turn=turn,
            confirmation="confirmed_with_reservations" if reservation else "confirmed",
            reservation_note=request.reservation_note if reservation else None,
        )
        prepared[operation_id] = (current, updated, CHALLENGE_TURNS[challenge_id], CHALLENGE_OPERATION_IDS.get(challenge_id))
        return updated, challenge_id

    def commit(operation_id: str, _result: BaseModel) -> None:
        previous, updated, previous_turn, _previous_operation_id = prepared[operation_id]

        def apply() -> None:
            CHALLENGES[challenge_id] = updated
            CHALLENGE_TURNS[challenge_id] = previous_turn + 1
            CHALLENGE_OPERATION_IDS[challenge_id] = operation_id
            _store_challenge_operation_result(operation_id, updated)

        _commit_challenge_mutation(challenge_id, expected=previous, expected_turn=previous_turn, operation=apply)

    def rollback(operation_id: str, _result: BaseModel) -> None:
        staged = prepared.get(operation_id)
        if staged is not None:
            previous, updated, previous_turn, previous_operation_id = staged
            _remove_challenge_operation_result(operation_id, updated)
            current = CHALLENGES.get(challenge_id)
            if current is not None and current.content_hash == updated.content_hash:
                CHALLENGES[challenge_id] = previous
                CHALLENGE_TURNS[challenge_id] = previous_turn
                if previous_operation_id is None:
                    CHALLENGE_OPERATION_IDS.pop(challenge_id, None)
                else:
                    CHALLENGE_OPERATION_IDS[challenge_id] = previous_operation_id

    result, replayed = operations.execute(
        endpoint=f"/v1/challenges/{challenge_id}/confirm",
        idempotency_key=idempotency_key,
        owner_subject=_operation_owner_subject(http_request),
        request_payload=_request_payload(request),
        response_model=ChallengeOperationResponse,
        result_field="challenge",
        build_result=build,
        session_id=session_id,
        commit_result=commit,
        rollback_result=rollback,
    )
    _mark_replay(response, replayed)
    return result


@app.post("/v1/worldlines", response_model=WorldlineBundleOperationResponse, response_model_exclude_none=True, status_code=201, responses=ERROR_RESPONSES, operation_id="createWorldlines")
def create_worldlines(request: WorldlineRequest, response: Response, idempotency_key: IdempotencyKey, http_request: Request) -> WorldlineBundleOperationResponse:
    _validate_request(request, "WorldlineRequest")
    challenge = CHALLENGES.get(request.challenge_id)
    if not challenge:
        raise ApiProblem(404, "not_found", "Challenge not found.")
    if challenge.status != "CONFIRMED":
        raise ApiProblem(409, "invalid_state_transition", "Worldlines require a confirmed challenge.")
    selected_provider, _personal = _model_provider_for_request(http_request)
    live = None
    if isinstance(selected_provider, OpenAICompatibleLlmProvider):
        live = LivePhase4Adapter(selected_provider, lifecycle_clock)
    elif selected_provider.name != "deterministic_mock":
        raise ApiProblem(503, "internal_error", "The selected model does not support structured scenarios.", retryable=False)
    baseline = live.clock.today() if live else clock.today()
    if request.horizon_end < baseline:
        raise ApiProblem(422, "validation_error", "Worldline horizon must not precede the baseline date.")
    session_id = _session_for_challenge(request.challenge_id)
    if session_id is not None:
        _require_session_owner(http_request, session_id)
    prepared: dict[str, tuple[WorldlineBundle, dict[str, tuple[Worldline | None, str | None]]]] = {}

    def build(operation_id: str) -> tuple[BaseModel, str]:
        thesis = THESES.get(challenge.thesis_id)
        if not thesis:
            raise ApiProblem(409, "lifecycle_conflict", "Confirmed challenge has no retained thesis input.")
        if live:
            live.cancel_event = operations.cancel_event(operation_id)
            live.prepare_call = lambda prompt, system: _prepare_scenario_model_call(http_request, operation_id, session_id, selected_provider, prompt, system)
            live.on_submission = lambda: setattr(http_request.state, 'model_submission_started', True)
        bundle = (live or worldline_generator).generate(WorldlineGenerationInput(
            operation_id=operation_id, challenge=challenge, thesis=thesis, horizon_end=request.horizon_end,
        ))
        if not isinstance(bundle, WorldlineBundle):
            raise ProviderFailure("invalid_provider_output", "Worldline provider returned an unknown structured result.", retryable=False)
        _validate_provider_worldline_bundle(
            bundle,
            challenge_id=request.challenge_id,
            expected_premise=thesis.normalized_premise,
            expected_baseline_date=baseline,
            expected_horizon_end=request.horizon_end,
        )
        before = {worldline.worldline_id: (WORLDLINES.get(worldline.worldline_id), WORLDLINE_CHALLENGES.get(worldline.worldline_id)) for worldline in bundle.worldlines}
        prepared[operation_id] = (bundle, before)
        return bundle, bundle.bundle_id

    def commit(operation_id: str, _result: BaseModel) -> None:
        bundle, _before = prepared[operation_id]
        if live:
            _settle_model_call(http_request, operation_id, live.total_tokens)
        for worldline in bundle.worldlines:
            WORLDLINES[worldline.worldline_id] = worldline
            WORLDLINE_CHALLENGES[worldline.worldline_id] = request.challenge_id

    def rollback(operation_id: str, _result: BaseModel) -> None:
        _release_model_call(http_request)
        staged = prepared.get(operation_id)
        if staged is None:
            return
        bundle, before = staged
        for worldline in bundle.worldlines:
            previous, previous_challenge = before[worldline.worldline_id]
            current = WORLDLINES.get(worldline.worldline_id)
            if current is None or current.content_hash != worldline.content_hash:
                continue
            if previous is None:
                WORLDLINES.pop(worldline.worldline_id, None)
            else:
                WORLDLINES[worldline.worldline_id] = previous
            if previous_challenge is None:
                WORLDLINE_CHALLENGES.pop(worldline.worldline_id, None)
            else:
                WORLDLINE_CHALLENGES[worldline.worldline_id] = previous_challenge

    result, replayed = operations.execute(
        endpoint="/v1/worldlines",
        idempotency_key=idempotency_key,
        owner_subject=_operation_owner_subject(http_request),
        request_payload=_request_payload(request),
        response_model=WorldlineBundleOperationResponse,
        result_field="bundle",
        build_result=_release_model_on_failure(http_request, build),
        session_id=session_id,
        commit_result=commit,
        rollback_result=rollback,
    )
    _mark_replay(response, replayed)
    return result


@app.get("/v1/worldlines/{worldline_id}", response_model=Worldline, response_model_exclude_none=True, responses=ERROR_RESPONSES, operation_id="getWorldline")
def get_worldline(worldline_id: str, http_request: Request) -> Worldline:
    worldline = WORLDLINES.get(worldline_id)
    if not worldline:
        raise ApiProblem(404, "not_found", "Worldline not found.")
    challenge_id = WORLDLINE_CHALLENGES.get(worldline_id)
    session_id = _session_for_challenge(challenge_id) if challenge_id is not None else None
    if session_id is not None:
        _require_session_owner(http_request, session_id)
    return worldline


@app.post("/v1/probabilities/assess", response_model=ProbabilityOperationResponse, response_model_exclude_none=True, responses=ERROR_RESPONSES, operation_id="assessProbability")
def assess_probability(request: ProbabilityRequest, response: Response, idempotency_key: IdempotencyKey, http_request: Request) -> ProbabilityOperationResponse:
    _validate_request(request, "ProbabilityRequest")
    if request.worldline_id not in WORLDLINES:
        raise ApiProblem(404, "not_found", "Worldline not found.")
    session_id = None
    challenge_id = WORLDLINE_CHALLENGES.get(request.worldline_id)
    if challenge_id is not None:
        session_id = _session_for_challenge(challenge_id)
    if session_id is not None:
        _require_session_owner(http_request, session_id)

    selected_provider, _personal = _model_provider_for_request(http_request)
    live = None
    if isinstance(selected_provider, OpenAICompatibleLlmProvider):
        live = LivePhase4Adapter(selected_provider, lifecycle_clock)
    elif selected_provider.name != "deterministic_mock":
        raise ApiProblem(503, "internal_error", "The selected model does not support structured probabilities.", retryable=False)

    def build(operation_id: str) -> tuple[BaseModel, str]:
        if live:
            live.cancel_event = operations.cancel_event(operation_id)
            live.prepare_call = lambda prompt, system: _prepare_scenario_model_call(http_request, operation_id, session_id, selected_provider, prompt, system)
            live.on_submission = lambda: setattr(http_request.state, 'model_submission_started', True)
        result = (live or probability_assessor).assess(ProbabilityAssessmentInput(
            operation_id=operation_id, worldline=WORLDLINES[request.worldline_id],
        ))
        if not isinstance(result, ProbabilityAssessment):
            raise ProviderFailure("invalid_provider_output", "Probability provider returned an unknown structured result.", retryable=False)
        _validate_provider_probability_assessment(result, expected_worldline_id=request.worldline_id)
        return result, result.assessment_id

    def commit(operation_id: str, _result: BaseModel) -> None:
        if live:
            _settle_model_call(http_request, operation_id, live.total_tokens)

    def rollback(_operation_id: str, _result: BaseModel) -> None:
        _release_model_call(http_request)

    result, replayed = operations.execute(
        endpoint="/v1/probabilities/assess",
        idempotency_key=idempotency_key,
        owner_subject=_operation_owner_subject(http_request),
        request_payload=_request_payload(request),
        response_model=ProbabilityOperationResponse,
        result_field="probability",
        build_result=_release_model_on_failure(http_request, build),
        commit_result=commit,
        rollback_result=rollback,
        session_id=session_id,
    )
    _mark_replay(response, replayed)
    return result


@app.get("/v1/assets/search", response_model=AssetSearchResponse, response_model_exclude_none=True, responses=ERROR_RESPONSES, operation_id="searchAssets")
def search_assets(query: Annotated[str, Query(max_length=200)] = "") -> AssetSearchResponse:
    items = registry_search_assets(query)
    return AssetSearchResponse(schema_version="v1", items=items, total=len(items))


@app.get("/v1/assets/{asset_id}", response_model=ASSET_INDEX["ETF:SPY"].__class__, response_model_exclude_none=True, responses=ERROR_RESPONSES, operation_id="getAsset")
def get_asset(asset_id: str) -> BaseModel:
    asset = registry_get_asset(asset_id)
    if not asset:
        raise ApiProblem(404, "not_found", "Asset not found.")
    return asset


@app.post("/v1/market-data/manifests", response_model=MarketDataManifestOperationResponse, response_model_exclude_none=True, status_code=201, responses=ERROR_RESPONSES, operation_id="createMarketDataManifest")
def create_market_manifest(request: MarketDataManifestRequest, response: Response, idempotency_key: IdempotencyKey, http_request: Request) -> MarketDataManifestOperationResponse:
    _validate_request(request, "MarketDataManifestRequest")
    unknown = [asset_id for asset_id in request.asset_ids if asset_id not in ASSET_INDEX]
    if unknown:
        raise ApiProblem(422, "validation_error", f"Unknown registry asset IDs: {', '.join(unknown)}")
    from_at = getattr(request, "from")
    if from_at > request.to:
        raise ApiProblem(422, "validation_error", "Market-data 'from' must not be after 'to'.")
    prepared: dict[str, tuple[MarketDataManifest, MarketDataManifest | None]] = {}

    def build(operation_id: str) -> tuple[MarketDataManifest, str]:
        manifest = data_provider.manifest(
            operation_id=operation_id,
            asset_ids=tuple(request.asset_ids),
            field_set=tuple(request.field_set),
            from_at=from_at,
            to_at=request.to,
            assets=ASSET_INDEX,
        )
        # ``as_of`` remains the deterministic mock data timestamp, while
        # ``created_at`` tracks storage age for retention.
        manifest = manifest.model_copy(update={"created_at": lifecycle_clock.now()})
        validate_payload(manifest, "MarketDataManifest")
        prepared[operation_id] = (manifest, MARKET_MANIFESTS.get(manifest.manifest_id))
        return manifest, manifest.manifest_id

    def commit(operation_id: str, _result: BaseModel) -> None:
        manifest, _previous = prepared[operation_id]
        MARKET_MANIFESTS[manifest.manifest_id] = manifest

    def rollback(operation_id: str, _result: BaseModel) -> None:
        staged = prepared.get(operation_id)
        if staged is None:
            return
        manifest, previous = staged
        current = MARKET_MANIFESTS.get(manifest.manifest_id)
        if current is None or current.content_hash != manifest.content_hash:
            return
        if previous is None:
            MARKET_MANIFESTS.pop(manifest.manifest_id, None)
        else:
            MARKET_MANIFESTS[manifest.manifest_id] = previous

    result, replayed = operations.execute(
        endpoint="/v1/market-data/manifests",
        idempotency_key=idempotency_key,
        owner_subject=_operation_owner_subject(http_request),
        request_payload=_request_payload(request),
        response_model=MarketDataManifestOperationResponse,
        result_field="manifest",
        build_result=build,
        commit_result=commit,
        rollback_result=rollback,
    )
    _mark_replay(response, replayed)
    return result


@app.post("/v1/market-data/shards", response_model=MarketDataShardOperationResponse, response_model_exclude_none=True, responses=ERROR_RESPONSES, operation_id="getMarketDataShard")
def get_market_shard(request: MarketDataShardRequest, response: Response, idempotency_key: IdempotencyKey, http_request: Request) -> MarketDataShardOperationResponse:
    _validate_request(request, "MarketDataShardRequest")
    manifest = MARKET_MANIFESTS.get(request.manifest_id)
    if not manifest:
        raise ApiProblem(404, "not_found", "Market-data manifest not found.")
    if request.shard_id not in {item.shard_id for item in manifest.shards}:
        raise ApiProblem(404, "not_found", "Market-data shard not found.")
    if manifest.freshness != "current":
        # The public MVP may serve historical data for display, but it must be
        # observable whenever a current-data decision is impossible.
        record_stale_data_denial(endpoint="/v1/market-data/shards")

    def build(operation_id: str) -> tuple[BaseModel, str]:
        shard = data_provider.shard(manifest, ASSET_INDEX)
        return shard, shard.shard_id

    result, replayed = operations.execute(
        endpoint="/v1/market-data/shards",
        idempotency_key=idempotency_key,
        owner_subject=_operation_owner_subject(http_request),
        request_payload=_request_payload(request),
        response_model=MarketDataShardOperationResponse,
        result_field="shard",
        build_result=build,
    )
    _mark_replay(response, replayed)
    return result


@app.get("/v1/factor-libraries/{version}/manifest", response_model=FactorLibraryManifest, response_model_exclude_none=True, responses=ERROR_RESPONSES, operation_id="getFactorLibraryManifest")
def get_factor_manifest(version: str) -> FactorLibraryManifest:
    try:
        return factor_provider.manifest(version)
    except KeyError as error:
        raise ApiProblem(404, "not_found", "Factor library version not found.") from error


@app.get("/v1/factor-libraries/{version}/shards", response_model=FactorLibraryShard, response_model_exclude_none=True, responses=ERROR_RESPONSES, operation_id="getFactorLibraryShard")
def get_factor_shard(version: str, shard_id: Annotated[str, Query(min_length=1)]) -> FactorLibraryShard:
    try:
        return factor_provider.shard(version, shard_id)
    except KeyError as error:
        raise ApiProblem(404, "not_found", "Factor library shard not found.") from error


@app.post("/v1/client-computations/{computation_id}/attest", response_model=ClientAttestationOperationResponse, response_model_exclude_none=True, responses=ERROR_RESPONSES, operation_id="attestClientComputation")
def attest_client_computation(computation_id: str, request: ClientComputationAttestRequest, response: Response, idempotency_key: IdempotencyKey, http_request: Request) -> ClientAttestationOperationResponse:
    _validate_request(request, "ClientComputationAttestRequest")
    if request.operation_id not in operations.operations:
        if operations.store.get_operation(request.operation_id) is None:
            raise ApiProblem(404, "not_found", "Referenced operation not found.")
    _require_operation_owner(http_request, request.operation_id)
    session_id = operations.session_ids().get(request.operation_id)

    def build(operation_id: str) -> tuple[BaseModel, str]:
        result = build_attestation(operation_id=operation_id, computation_id=computation_id, request=request, clock=clock)
        return result, computation_id

    result, replayed = operations.execute(
        endpoint=f"/v1/client-computations/{computation_id}/attest",
        idempotency_key=idempotency_key,
        owner_subject=_operation_owner_subject(http_request),
        request_payload=_request_payload(request),
        response_model=ClientAttestationOperationResponse,
        result_field="attestation",
        build_result=build,
        session_id=session_id,
    )
    _mark_replay(response, replayed)
    return result


def _deliver_cancelled_research(operation_id: str, owner_id: str) -> None:
    _deliver_saved_research(operation_id, owner_id, reason="provider_cancelled")


def _deliver_saved_research(operation_id: str, owner_id: str, *, reason: str | None) -> None:
    """Publish the last durable observations without resuming or settling an external call."""
    from types import SimpleNamespace
    from .research_runtime import run_research_agent

    inputs = RESEARCH_RUN_INPUTS.get(operation_id) or {}
    if inputs.get("run_mode") == "earnings_squad":
        return
    checkpoint = inputs.get("runtime_checkpoint") or {}
    # Stopping a regeneration keeps the answer it was meant to replace.
    if _replaces_turn(inputs):
        return
    if inputs.get("owner_id") != owner_id or not checkpoint or (reason == "provider_cancelled" and not any(checkpoint.get(k) for k in (
        "facts", "calculations", "market_analyses", "draft_claims", "question_parts", "read_ranges"
    ))):
        return
    try:
        topic = research_topics.get(owner_id, inputs["topic_id"])
        parent = topic.versions[-1]
        if parent.version_id != inputs["parent_version_id"]:
            return
        sources = [research_sources.get(owner_id, row["source_id"]) for row in checkpoint["_sources"]]
        if _stored_form(checkpoint["_sources"]) != _stored_form(_research_source_fingerprints(sources)):
            return
        # The stopped branch consumes local observations only. The private checkpoint retains
        # the actual pending kind so a later recovery still sees any unknown external result.
        if reason is None and not checkpoint.get("submission"):
            raise ValueError("Local delivery requires a submitted checkpoint.")
        local_state = {**checkpoint, "stopped": reason}
        accounting = checkpoint.get("_accounting", {})
        context = SimpleNamespace(private_diagnostics={}, calls=accounting.get("calls", 0), usage=accounting.get("usage"),
                                  accounted_tokens=accounting.get("accounted_tokens"), search_calls=accounting.get("search_calls", 0),
                                  model_call_receipts=accounting.get("model_call_receipts", {}))
        outcome = run_research_agent(question=inputs["question"], sources=sources, model=None, context=context,
                                     as_of=topic.request.as_of, initial_state=local_state)
        chain = ResearchVersionChain(research_topics, owner_id, topic.topic_id, parent.version_id, [s.source_id for s in sources])
        meta = {**inputs["turn"], "operation_ids": [oid for oid in inputs["turn"]["operation_ids"] if oid != operation_id]}
        persister = ResearchTurnPersister(topic.topic_id, parent.version_id, topic.request.as_of, sources, chain, meta)
        result = persister.finalize_turn(operation_id=operation_id, parent_version=parent, outcome=outcome, runtime_state=local_state,
                                         context=context, finished_at=lifecycle_clock.now(), default_search_status="not_requested",
                                         official_fetch_status="partial" if checkpoint.get("acquired_source_ids") else "not_requested")
        record = TURN_RECORDS.get(meta['turn_id'])
        if record:
            result.content.turns[-1].lifecycle_status = 'stopped' if reason == 'provider_cancelled' else 'completed'
            result.content.turns[-1].user_instructions = _saved_instructions(record, checkpoint, result.content)
        saved = chain.save(parent, result.content)
        status = 'stopped' if reason == 'provider_cancelled' else 'completed'
        _update_turn_status(topic.topic_id, operation_id, status, saved.version_id)
    except (SourceNotFound, TopicNotFound, TopicVersionConflict):
        # Another writer won, or evidence was withdrawn. Never replace their revision.
        return


@app.post("/v1/operations/{operation_id}/cancel", response_model=OperationResponse, response_model_exclude_none=True, responses=ERROR_RESPONSES, operation_id="cancelOperation")
def cancel_operation(operation_id: str, request: CancelOperationRequest, response: Response, idempotency_key: IdempotencyKey, http_request: Request) -> OperationResponse:
    _validate_request(request, "CancelOperationRequest")
    owner = _operation_owner_subject(http_request)
    result, replayed = operations.cancel(operation_id, request.cancel_token, idempotency_key, owner_subject=owner)
    if result.operation.status == "cancelled" and result.operation.endpoint.startswith("/v1/research/topics/") and owner.startswith("account:"):
        account_id = owner.removeprefix("account:")
        inputs = RESEARCH_RUN_INPUTS.get(operation_id) or {}
        if inputs.get("run_mode") == "earnings_squad":
            _cancel_active_earnings_squad(account_id, str(inputs.get("topic_id") or ""), operation_id)
        else:
            _deliver_cancelled_research(operation_id, account_id)
    # Cancellation does not prove that a provider request was never sent.
    # Known-unsent paths release their own reservations; unknown usage remains.
    _mark_replay(response, replayed)
    return result


@app.post("/v1/operations/{operation_id}/resume", response_model=OperationResponse, response_model_exclude_none=True, responses=ERROR_RESPONSES, operation_id="resumeOperation")
def resume_operation(operation_id: str, request: ResumeOperationRequest, response: Response, idempotency_key: IdempotencyKey, http_request: Request) -> OperationResponse:
    _validate_request(request, "ResumeOperationRequest")
    result, replayed = operations.resume(operation_id, request.resume_token, idempotency_key, owner_subject=_operation_owner_subject(http_request))
    _mark_replay(response, replayed)
    return result


@app.get(
    "/v1/operations/{operation_id}/events",
    response_class=StreamingResponse,
    responses={
        **ERROR_RESPONSES,
        200: {
            "description": "Replayable Server-Sent Events. IDs are operation_id:sequence.",
            "content": {"text/event-stream": {"schema": {"$ref": "#/components/schemas/SseEvent"}}},
        },
    },
    operation_id="streamOperationEvents",
)
def stream_operation_events(http_request: Request, operation_id: str, last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None) -> StreamingResponse:
    # Validate the replay cursor before response headers are committed; exceptions
    # raised only from a streaming iterator would otherwise surface as HTTP 200.
    _require_operation_owner(http_request, operation_id)
    operations.events_after(operation_id, last_event_id)
    return StreamingResponse(
        operations.sse_events(operation_id, last_event_id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/v1/methodology", response_model=MethodologyResponse, response_model_exclude_none=True, responses=ERROR_RESPONSES, operation_id="getMethodology")
def methodology() -> MethodologyResponse:
    return MethodologyResponse(
        schema_version="v1",
        methodology_version="v1",
        disclosure="Research scenario and portfolio simulation only; not investment advice and no broker execution.",
        probability_display="interval_first",
        client_computation=True,
    )


def _allow_raw_continuous_test_fixtures() -> bool:
    """Override only from an in-process controlled test; HTTP callers cannot grant this."""
    return False


class ContinuousCandidateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fact_bundle: CompanyFactBundleRef
    reference_price: ReferencePriceAnchor | None = None


class ContinuousSnapshotCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str | None = Field(default=None, max_length=10000)
    as_of: str = Field(min_length=4, max_length=64)
    horizon_months: int = Field(default=12, ge=1, le=120)
    currency: str = Field(default="USD", max_length=16)
    candidates: list[ContinuousCandidateInput] = Field(min_length=1, max_length=6)
    tracking_status: Literal["untracked", "tracked"] = "untracked"
    source_event_keys: list[str] = Field(default_factory=list)


class ContinuousUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    parent_snapshot_id: str | None = Field(default=None, min_length=1, max_length=120)
    as_of: str = Field(min_length=4, max_length=64)
    trigger_kind: TriggerKind = "filing_update"
    canonical_event_key: str | None = Field(default=None, max_length=240)
    updated_bundles: dict[str, CompanyFactBundleRef] | None = None
    updated_prices: dict[str, ReferencePriceAnchor] | None = None
    check_error: str | None = Field(default=None, max_length=1000)
    confirmed_claims: list[dict[str, Any]] | None = None


class ContinuousUpdateResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    snapshot: ContinuousResearchSnapshot
    deduplicated: bool = False
    check_status: CheckStatus
    inbox_item_id: str | None = None


class ContinuousRepriceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    parent_snapshot_id: str | None = Field(default=None, min_length=1, max_length=120)
    as_of: str = Field(min_length=4, max_length=64)
    prices: dict[str, ReferencePriceAnchor] = Field(min_length=1)
    is_simulated: bool = True


class ContinuousProposalDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["accept", "reject", "keep_dissent", "defer"]
    decision_note: str | None = Field(default=None, max_length=1000)
    request_id: str = Field(min_length=1, max_length=120)


class ContinuousTrackingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    lookback_days: int = Field(default=30, ge=1, le=180)
    check_interval_minutes: int = Field(default=360, ge=5, le=10080)


class ContinuousTrackingResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topic_id: str
    tracking_status: Literal["untracked", "tracked"]
    subscription_ids: list[str] = Field(default_factory=list)
    companies: list[dict[str, Any]] = Field(default_factory=list)


def _topic_check_key(account_id: str, topic_id: str) -> str:
    return f"topic_check:{account_id}:{topic_id}"


def _continuous_bundle_unavailable(bundle: CompanyFactBundleRef) -> bool:
    return any(gap in bundle.open_gaps for gap in ("snapshot_unavailable", "bank_disclosure_unavailable", "periodic_selection_unavailable"))


def _topic_continuous_snapshots(account_id: str, topic_id: str) -> list[ContinuousResearchSnapshot]:
    from .research_radar_due import topic_snapshots
    snaps = [val for val in topic_snapshots(CONTINUOUS_RESEARCH_SNAPSHOTS, account_id, topic_id)
             if isinstance(val, ContinuousResearchSnapshot)]
    snaps.sort(key=lambda s: (s.created_at, s.snapshot_id))
    return snaps


def _get_continuous_snapshot_or_404(
    account_id: str,
    topic_id: str,
    snapshot_id: str,
) -> ContinuousResearchSnapshot:
    snap = CONTINUOUS_RESEARCH_SNAPSHOTS.get(snapshot_id)
    if not isinstance(snap, ContinuousResearchSnapshot) or snap.account_id != account_id or snap.topic_id != topic_id:
        raise ApiProblem(404, "not_found", "Continuous research snapshot not found.")
    return snap


def _resolve_parent_continuous_snapshot(
    account_id: str,
    topic_id: str,
    parent_snapshot_id: str | None,
) -> ContinuousResearchSnapshot:
    if parent_snapshot_id:
        return _get_continuous_snapshot_or_404(account_id, topic_id, parent_snapshot_id)
    from .research_radar_due import current_topic_snapshot
    current = current_topic_snapshot(CONTINUOUS_RESEARCH_SNAPSHOTS, account_id, topic_id)
    if isinstance(current, ContinuousResearchSnapshot):
        return current
    snaps = _topic_continuous_snapshots(account_id, topic_id)
    if not snaps:
        raise ApiProblem(404, "not_found", "No continuous research snapshot exists for this topic.")
    return snaps[-1]


def _review_continuous_goals(snapshot: ContinuousResearchSnapshot) -> ContinuousResearchSnapshot:
    inputs = {}
    for sid in snapshot.task.source_ids if snapshot.task else []:
        try:
            inputs[sid] = research_sources.get(snapshot.account_id, sid)
        except SourceNotFound:
            continue
    return review_goals(snapshot, inputs)


def _snapshot_sources_exportable(account_id: str, snapshot: ContinuousResearchSnapshot) -> bool:
    if not snapshot.exportable:
        return False
    for sid in pinned_snapshot_source_ids(snapshot):
        try:
            src = research_sources.get(account_id, sid)
            if not src.permissions.export or not src.permissions.display:
                return False
        except SourceNotFound:
            if snapshot.task and sid in snapshot.task.source_ids:
                return False
    return True


def _append_continuous_research_version(
    account_id: str,
    topic_id: str,
    snapshot: ContinuousResearchSnapshot,
    *,
    note: str,
) -> str:
    topic = research_topics.get(account_id, topic_id)
    head = topic.versions[-1]
    # Preserve the user's own summary. Prior answers and reviews belong to the
    # previous version. Resolve the new operating analysis via its immutable ID.
    updated_content = ResearchContent(summary=head.content.summary)
    updated_topic = research_topics.add_version(
        account_id,
        topic_id,
        VersionInput(
            parent_version_id=head.version_id,
            content=updated_content,
            review="draft",
            note=note[:500],
        ),
        source_ids=sorted(pinned_snapshot_source_ids(snapshot)),
        continuous_snapshot_id=snapshot.snapshot_id,
        created_by="agent",
    )
    return updated_topic.versions[-1].version_id


def _continuous_input_time(raw: str, *, cutoff: bool = False) -> datetime:
    try:
        value = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as error:
        raise ApiProblem(422, "invalid_request", "Invalid continuous research input time.") from error
    if cutoff and len(raw) == 10:
        value = value.replace(hour=23, minute=59, second=59, microsecond=999999)
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _continuous_later_time(left: str, right: str) -> str:
    return left if _continuous_input_time(left, cutoff=True) >= _continuous_input_time(right, cutoff=True) else right


def _check_continuous_cutoff(as_of: str, bundles: list[CompanyFactBundleRef], prices: list[ReferencePriceAnchor]) -> None:
    cutoff = _continuous_input_time(as_of, cutoff=True)
    for bundle in bundles:
        if _continuous_input_time(bundle.disclosed_at) > cutoff or (
            bundle.revised_at and _continuous_input_time(bundle.revised_at) > cutoff
        ):
            raise ApiProblem(422, "invalid_request", "A disclosure is later than the research cutoff.")
    for price in prices:
        stamps = (price.price_date, price.session_close_at, price.published_at)
        if price.price_usd is not None and any(_continuous_input_time(value) > cutoff for value in stamps if value):
            raise ApiProblem(422, "invalid_request", "A price observation is later than the research cutoff.")


def _continuous_hypothetical_price(price: ReferencePriceAnchor | None) -> bool:
    return bool(price and (price.is_simulated or price.provider.strip().lower() in {"manual", "manual_input", "manual_reference", "simulated_control"}))


def _continuous_simulated_prices(prices: Mapping[str, ReferencePriceAnchor]) -> dict[str, ReferencePriceAnchor]:
    return {symbol: price.model_copy(update={"is_simulated": True}) for symbol, price in prices.items()}


def _publish_initial_continuous_snapshot(snapshot: ContinuousResearchSnapshot, *, note: str, observations: list[dict] | None = None) -> ContinuousResearchSnapshot:
    """Atomically append the initial topic version, snapshot and check state."""
    def publish() -> ContinuousResearchSnapshot:
        snap = snapshot
        if snap.is_simulated or any(_continuous_hypothetical_price(c.reference_price) for c in snap.candidates):
            raise ApiProblem(422, "invalid_request", "Start a simulation from a real research snapshot.")
        if len({c.symbol.upper() for c in snap.candidates}) != len(snap.candidates):
            raise ApiProblem(422, "invalid_request", "Candidate symbols must be unique.")
        _check_continuous_cutoff(snap.as_of, [c.fact_bundle for c in snap.candidates],
            [c.reference_price for c in snap.candidates if c.reference_price])
        snap = publish_judgments(_review_continuous_goals(snap))
        if not _snapshot_sources_exportable(snap.account_id, snap):
            snap = snap.model_copy(update={"exportable": False})
        version_id = _append_continuous_research_version(snap.account_id, snap.topic_id, snap, note=note)
        snap = snap.model_copy(update={"version_id": version_id})
        CONTINUOUS_RESEARCH_SNAPSHOTS.put(snap.snapshot_id, snap)
        meta, issue = _merge_continuous_checks({}, observations or [], None)
        CONTINUOUS_RESEARCH_EVENTS.put(_topic_check_key(snap.account_id, snap.topic_id), {
            **meta, "account_id": snap.account_id, "topic_id": snap.topic_id, "tracking_status": snap.tracking_status,
            "latest_check_status": "check_failed" if issue else "checked_changed", "latest_check_error": issue,
            "last_successful_check_at": None if issue else snap.created_at,
        })
        return snap
    return CONTINUOUS_RESEARCH_EVENTS.with_advisory_lock(f"continuous:{snapshot.account_id}:{snapshot.topic_id}", publish)


@app.post(
    "/v2/research/topics/{topic_id}/continuous/snapshots",
    response_model=ContinuousResearchSnapshot,
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
)
def create_continuous_snapshot(
    topic_id: str,
    request: ContinuousSnapshotCreateRequest,
    http_request: Request,
    trusted_fixture: bool = Depends(_allow_raw_continuous_test_fixtures),
) -> ContinuousResearchSnapshot:
    account = _authenticated_account(http_request.headers.get("Authorization"))
    try:
        topic = research_topics.get(account.account_id, topic_id)
    except TopicNotFound as error:
        raise ApiProblem(404, "not_found", "Research topic not found.") from error
    if not trusted_fixture:
        raise ApiProblem(403, "invalid_request", "Direct financial inputs cannot create a real research snapshot. Start research or check for updates using the server's authorized sources.")
    question = (request.question or topic.request.question or f"Compare {', '.join(c.fact_bundle.symbol for c in request.candidates)}").strip()
    manual_prices = {c.fact_bundle.symbol: c.reference_price for c in request.candidates if _continuous_hypothetical_price(c.reference_price)}
    snap = build_initial_continuous_snapshot(
        topic_id=topic_id,
        account_id=account.account_id,
        question=question,
        as_of=request.as_of,
        candidates=[(c.fact_bundle, None if _continuous_hypothetical_price(c.reference_price) else c.reference_price) for c in request.candidates],
        horizon_months=request.horizon_months,
        currency=request.currency,
        tracking_status=request.tracking_status,
        source_event_keys=request.source_event_keys,
    )
    snap = _publish_initial_continuous_snapshot(snap, note=f"Continuous T0 snapshot {snap.snapshot_id}")
    if manual_prices:
        snap = _publish_continuous_update(account.account_id, topic_id, as_of=request.as_of,
            trigger_kind="price_control_sim", parent_snapshot_id=snap.snapshot_id,
            updated_prices=_continuous_simulated_prices(manual_prices), simulated=True).snapshot
    return snap


def _tracking_reasons_for_topic(account_id: str, snapshot: ContinuousResearchSnapshot) -> dict[str, list[str]]:
    subscriptions = {s.cik: s for s in _account_subscriptions(account_id)}
    holdings = set()
    if any(s.portfolio_watch for s in subscriptions.values()):
        portfolios, meta = load_account_portfolio_snapshots(PORTFOLIO_SNAPSHOTS, account_id, "real")
        if portfolios:
            positions = _portfolio_snapshot_to_response(portfolios[-1], meta).positions
            holdings = {p.issuer_id for p in positions if not p.is_watchlist and (p.weight_pct is None or Decimal(str(p.weight_pct)) > 0)}
    reasons = {}
    for cand in snapshot.candidates:
        sub = subscriptions.get(cand.cik)
        if not sub or cand.cik == "0000000000":
            reasons[cand.symbol] = ["unresolved"] if snapshot.tracking_status == "tracked" else []
            continue
        if not sub.enabled:
            reasons[cand.symbol] = ["disabled"] if sub.manually_disabled else []
            continue
        topics = set(sub.topic_ids) | ({sub.topic_id} if sub.topic_id else set())
        entries = []
        if sub.portfolio_watch:
            entries.append("holding" if cand.cik in holdings else "watchlist")
        if sub.explicit_watch:
            entries.append("explicit")
        if snapshot.topic_id in topics:
            entries.append("this_topic")
        if topics - {snapshot.topic_id}:
            entries.append("other_topic")
        reasons[cand.symbol] = entries
    return reasons


def _tracking_companies(account_id: str, snapshot: ContinuousResearchSnapshot, *, enabled: bool) -> list[dict[str, Any]]:
    subscriptions = {s.cik: s for s in _account_subscriptions(account_id)}
    meta = CONTINUOUS_RESEARCH_EVENTS.get(_topic_check_key(account_id, snapshot.topic_id)) or {}
    requirement = meta.get("tracking_requirement") or {}
    result = []
    for cand in snapshot.candidates:
        sub = subscriptions.get(cand.cik)
        linked = bool(sub and snapshot.topic_id in set(sub.topic_ids))
        topic_checks = [row for row in meta.get("source_checks", []) if row.get("symbol") == cand.symbol]
        controls = snapshot.task.controls if snapshot.task else None
        bounded_model = bool(controls and (controls.max_model_calls is not None
            or controls.max_total_tokens is not None or controls.max_input_tokens_per_call is not None))
        can_use_auxiliary = _topic_radar_authorized(snapshot)
        if not enabled:
            status = "disabled"
        elif not _continuous_fetch_allowed(snapshot) or (snapshot.task and snapshot.task.cache_only):
            status = "pending_authorization"
        elif cand.cik == "0000000000":
            status = "pending_identity"
        elif not linked or not sub.enabled:
            status = "disabled" if sub and sub.manually_disabled else "partial"
        elif (bounded_model or sub.recovery_gap_since or not sub.source_checks or any(row.status != "ok" for row in sub.source_checks)
                or any(row.get("status") != "ok" for row in topic_checks)
                or (sub.next_check_at is not None and sub.next_check_at < lifecycle_clock.now())):
            status = "partial"
        else:
            status = "active"
        result.append({"symbol": cand.symbol, "cik": None if cand.cik == "0000000000" else cand.cik,
            "status": status, "subscription_id": sub.subscription_id if linked else None,
            "authorization_reason": (snapshot.task.stop_reason if snapshot.task else None) or
                ("辅助分析尚不能逐主题核算模型预算。" if bounded_model else None),
            "requested_at": requirement.get("effective_at"),
            "requested_interval_minutes": requirement.get("check_interval_minutes"),
            "requested_lookback_days": requirement.get("lookback_days"),
            "recovery_gap_since": sub.recovery_gap_since if linked else None,
            "unrecoverable_gap_until": sub.unrecoverable_gap_until if linked else None,
            "source_checks": [*topic_checks, *([row.model_dump(mode="json") for row in sub.source_checks] if linked and can_use_auxiliary else [])]})
    return result


def _sync_recovered_tracking(account_id: str, snapshot: ContinuousResearchSnapshot) -> None:
    def sync() -> None:
        meta = CONTINUOUS_RESEARCH_EVENTS.get(_topic_check_key(account_id, snapshot.topic_id)) or {}
        if meta.get("tracking_status", snapshot.tracking_status) != "tracked":
            return
        requirement = meta.get("tracking_requirement") or {"lookback_days": 30, "check_interval_minutes": 360,
            "effective_at": snapshot.created_at}
        subs = {s.cik: s for s in _account_subscriptions(account_id)}
        for cand in snapshot.candidates:
            if cand.cik == "0000000000":
                continue
            sub = subs.get(cand.cik) or FilingWatchSubscription(account_id=account_id, cik=cand.cik,
                symbol=cand.symbol, company_name=cand.company_name, enabled=False, watched_channels=["v1_events", "earnings_delta"])
            if snapshot.topic_id in sub.topic_ids:
                continue
            sub = update_tracking_reasons(sub, topic_id=snapshot.topic_id, topic_enabled=True,
                lookback_days=requirement["lookback_days"], check_interval_minutes=requirement["check_interval_minutes"])
            effective_at = requirement.get("effective_at")
            if effective_at:
                try:
                    start = datetime.fromisoformat(str(effective_at).replace("Z", "+00:00"))
                    if start.tzinfo is None:
                        start = start.replace(tzinfo=timezone.utc)
                    now = lifecycle_clock.now()
                    days = max(0, (now.date() - start.date()).days + 1)
                    sub = sub.model_copy(update={"recovery_gap_since": str(effective_at),
                        "unrecoverable_gap_until": (now - timedelta(days=365)).isoformat() if days > 365 else None,
                        "lookback_days": min(365, max(sub.lookback_days, days)), "next_check_at": None})
                except ValueError:
                    pass
            WATCH_SUBSCRIPTIONS.put(sub.subscription_id, sub)
    CONTINUOUS_RESEARCH_EVENTS.with_advisory_lock(f"tracking:{account_id}", sync)


@app.get(
    "/v2/research/topics/{topic_id}/continuous/snapshots",
    response_model=ContinuousTopicHistoryView,
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
)
def list_continuous_snapshots_endpoint(
    topic_id: str,
    http_request: Request,
) -> ContinuousTopicHistoryView:
    account = _authenticated_account(http_request.headers.get("Authorization"))
    try:
        research_topics.get(account.account_id, topic_id)
    except TopicNotFound as error:
        raise ApiProblem(404, "not_found", "Research topic not found.") from error
    snaps = _topic_continuous_snapshots(account.account_id, topic_id)
    check_meta = CONTINUOUS_RESEARCH_EVENTS.get(_topic_check_key(account.account_id, topic_id)) or {}
    # Simulations remain selectable in history, but must not become the
    # default current research or hide the current real holdings view.
    latest = next((s for s in reversed(snaps) if not s.is_simulated), None)
    if latest is None and snaps:
        latest = snaps[-1]
    tracking = str(check_meta.get("tracking_status") or (latest.tracking_status if latest else "untracked"))
    active_subs = [sub for sub in _account_subscriptions(account.account_id)
                   if sub.enabled and latest and _topic_radar_authorized(latest)
                   and (topic_id == sub.topic_id or topic_id in sub.topic_ids)]
    retries = {sub.symbol: sub.next_check_at.isoformat() for sub in active_subs if sub.next_check_at}
    pending_proposals = _topic_pending_proposals(account.account_id, topic_id)
    return ContinuousTopicHistoryView(
        topic_id=topic_id,
        tracking_status="tracked" if tracking == "tracked" else "untracked",
        latest_snapshot_id=latest.snapshot_id if latest else None,
        latest_check_status=check_meta.get("latest_check_status"),
        source_checks=[
            *({**row, "next_retry_at": retries.get(row["symbol"])} if row["status"] != "ok" else row
              for row in check_meta.get("source_checks", [])),
            *(row for sub in active_subs for row in sub.source_checks),
        ],
        tracking_reasons=_tracking_reasons_for_topic(account.account_id, latest) if latest and not latest.is_simulated else {},
        tracking_companies=_tracking_companies(account.account_id, latest, enabled=tracking == "tracked" or bool(check_meta.get("tracking_requested"))) if latest and not latest.is_simulated else [],
        latest_check_error=check_meta.get("latest_check_error"),
        last_successful_check_at=check_meta.get("last_successful_check_at", latest.created_at if latest else None),
        snapshots=[_snapshot_proposal_view(account.account_id, topic_id, snap, pending_proposals) for snap in snaps],
        latest_snapshot=_snapshot_proposal_view(account.account_id, topic_id, latest, pending_proposals) if latest else None,
        pending_proposals=pending_proposals,
        holding_conditions=_holding_conditions_view(account.account_id, topic_id, latest),
    )


@app.get(
    "/v2/research/topics/{topic_id}/continuous/snapshots/{snapshot_id}",
    response_model=ContinuousResearchSnapshot,
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
)
def get_continuous_snapshot_endpoint(
    topic_id: str,
    snapshot_id: str,
    http_request: Request,
) -> ContinuousResearchSnapshot:
    account = _authenticated_account(http_request.headers.get("Authorization"))
    try:
        research_topics.get(account.account_id, topic_id)
    except TopicNotFound as error:
        raise ApiProblem(404, "not_found", "Research topic not found.") from error
    return _snapshot_proposal_view(account.account_id, topic_id, _get_continuous_snapshot_or_404(account.account_id, topic_id, snapshot_id))


@app.get(
    "/v2/research/topics/{topic_id}/continuous/snapshots/{snapshot_id}/export",
    responses=ERROR_RESPONSES,
)
def export_continuous_snapshot_endpoint(
    topic_id: str,
    snapshot_id: str,
    http_request: Request,
    format: Literal["json", "markdown"] = "json",
) -> Response:
    account = _authenticated_account(http_request.headers.get("Authorization"))
    try:
        research_topics.get(account.account_id, topic_id)
    except TopicNotFound as error:
        raise ApiProblem(404, "not_found", "Research topic not found.") from error
    snap = _get_continuous_snapshot_or_404(account.account_id, topic_id, snapshot_id)
    if not _snapshot_sources_exportable(account.account_id, snap):
        raise ApiProblem(403, "invalid_request", "This snapshot references a source whose license prohibits export.")
    if format == "markdown":
        baseline_id = snap.comparison_baseline_id
        baseline = CONTINUOUS_RESEARCH_SNAPSHOTS.get(baseline_id) if baseline_id else None
        if baseline is not None and (
            not isinstance(baseline, ContinuousResearchSnapshot)
            or baseline.topic_id != topic_id
            or baseline.account_id != account.account_id
            or not _snapshot_sources_exportable(account.account_id, baseline)
        ):
            baseline = None
        excerpts = {}
        for sid in sorted({sid for c in snap.candidates for sid in c.fact_bundle.source_ids}):
            try:
                source = research_sources.get(account.account_id, sid)
            except SourceNotFound:
                continue
            if source.permissions.export and source.permissions.display and not source.is_simulated:
                excerpts[sid] = source.text[:1000]
        return PlainTextResponse(
            render_continuous_snapshot_markdown(snap, baseline=baseline, source_excerpts=excerpts),
            media_type="text/markdown; charset=utf-8",
            headers={"Cache-Control": "no-store"},
        )
    return JSONResponse(snap.model_dump(mode="json"), headers={"Cache-Control": "no-store"})


def _publish_continuous_update(
    account_id: str, topic_id: str, *, as_of: str, trigger_kind: TriggerKind,
    parent_snapshot_id: str | None = None, canonical_event_key: str | None = None,
    updated_bundles: dict[str, CompanyFactBundleRef] | None = None,
    updated_prices: dict[str, ReferencePriceAnchor] | None = None,
    confirmed_claims: list[dict[str, Any]] | None = None, check_error: str | None = None,
    simulated: bool = False, event_symbol: str | None = None,
    force_emit_reason: str | None = None, require_tracking: bool = False,
    observations: list[dict[str, Any]] | None = None,
    delivery_counts: dict[str, int] | None = None,
    trusted_signal_inputs: Any = None,
) -> ContinuousUpdateResponse:
    """Serialize read, rebase, event record, version and inbox publication per topic."""
    if any(_continuous_hypothetical_price(p) for p in (updated_prices or {}).values()):
        simulated = True
        updated_prices = _continuous_simulated_prices(updated_prices or {})
    if simulated:
        trigger_kind = "price_control_sim"
        observations = None
    def publish() -> ContinuousUpdateResponse:
        requested_parent = _resolve_parent_continuous_snapshot(account_id, topic_id, parent_snapshot_id)
        parent = requested_parent if simulated else _resolve_parent_continuous_snapshot(account_id, topic_id, None)
        if not simulated and requested_parent.is_simulated:
            raise ApiProblem(409, "lifecycle_conflict", "A real update cannot use a simulated parent.")
        check_key = _topic_check_key(account_id, topic_id)
        meta = CONTINUOUS_RESEARCH_EVENTS.get(check_key) or {}
        merged_error = check_error
        accepted_observations = observations
        stale_observations: set[tuple[str, str]] = set()
        if observations:
            prior_checks = {(row["symbol"], row["kind"]): row for row in meta.get("source_checks", [])}
            accepted_observations = []
            for row in observations:
                key = (row["symbol"], row["kind"])
                last_attempt = prior_checks.get(key, {}).get("checked_at")
                if last_attempt and _continuous_input_time(last_attempt) > _continuous_input_time(row["checked_at"]):
                    stale_observations.add(key)
                else:
                    accepted_observations.append(row)
            # A late failed request must not overwrite a newer successful observation.
            effective_error = check_error if any(row["kind"] == "disclosure" and row["status"] != "ok" for row in accepted_observations) else None
            meta, merged_error = _merge_continuous_checks(meta, accepted_observations, effective_error)
        if require_tracking and meta.get("tracking_status", parent.tracking_status) != "tracked":
            return ContinuousUpdateResponse(snapshot=parent, check_status="checked_unchanged")
        _check_continuous_cutoff(as_of, list((updated_bundles or {}).values()), list((updated_prices or {}).values()))
        if any(k.upper() != v.symbol.upper() for mapping in (updated_bundles or {}, updated_prices or {}) for k, v in mapping.items()):
            raise ApiProblem(422, "invalid_request", "Update symbols must match the supplied financial inputs.")
        # Ignore stale observations while keeping newer facts from the current head.
        old = {c.symbol.upper(): c for c in parent.candidates}
        bundles = {}
        late_corrections = []
        for symbol, bundle in (updated_bundles or {}).items():
            if (symbol.upper(), "disclosure") in stale_observations:
                continue
            existing = old.get(symbol.upper())
            if existing and not _continuous_bundle_unavailable(existing.fact_bundle) and bundle.period_end_date < existing.fact_bundle.period_end_date:
                late_corrections.append(symbol.upper())
                continue
            if existing and not _continuous_bundle_unavailable(existing.fact_bundle) and bundle.period_end_date == existing.fact_bundle.period_end_date:
                current = existing.fact_bundle
                if (bundle.accession != current.accession and _continuous_input_time(bundle.disclosed_at) < _continuous_input_time(current.disclosed_at)) or (
                    bundle.accession == current.accession and bundle.content_sha256 != current.content_sha256
                    and _continuous_input_time(bundle.revised_at or bundle.obtained_at) < _continuous_input_time(current.revised_at or current.obtained_at)
                ):
                    continue
            bundles[symbol.upper()] = bundle
        prices = {}
        for symbol, price in (updated_prices or {}).items():
            if (symbol.upper(), "price") in stale_observations:
                continue
            existing = old.get(symbol.upper())
            prior = existing.reference_price if existing else None
            if not simulated and price.price_usd is not None and prior and prior.price_date and (not price.price_date or price.price_date < prior.price_date):
                continue
            prices[symbol.upper()] = price
        # The previous all-failed sweep may have preserved the dated comparison.
        # On a single-source recovery, exclude peers still known to lack a usable price.
        if observations:
            for row in meta.get("source_checks", []):
                symbol = row["symbol"]
                if row["kind"] != "price" or row["status"] == "ok" or symbol not in old or symbol in prices:
                    continue
                prior = old[symbol].reference_price
                prices[symbol] = ReferencePriceAnchor(symbol=symbol, provider=row["provider"],
                    status="stale_close" if row["status"] == "stale" else "missing_close",
                    price_date=row.get("price_date") or (prior.price_date if prior else None))
        # When every candidate would lose its valid quote, preserve the last useful
        # comparison while recording source failures. A partial loss is published.
        if observations and prices:
            resulting_prices = [prices.get(symbol, candidate.reference_price) for symbol, candidate in old.items()]
            has_valid_price = any(price and price.price_usd is not None and price.status not in {"stale_close", "future_close", "missing_close"} for price in resulting_prices)
            changed_bundles = any(symbol not in old or bundle.material() != old[symbol].fact_bundle.material() for symbol, bundle in bundles.items())
            if not has_valid_price and not changed_bundles:
                prices = {}
                bundles = {}
        if len(set(old) | set(bundles)) > 6:
            raise ApiProblem(422, "invalid_request", "A continuous comparison supports at most six candidates.")
        material = {
            "event": canonical_event_key,
            "bundles": {k: v.material() for k, v in sorted((updated_bundles or {}).items())},
            "prices": {k: v.model_dump(mode="json") for k, v in sorted((updated_prices or {}).items())},
        }
        digest = sha256(json.dumps(material, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        event_key = f"continuous_event:{account_id}:{topic_id}:{digest}"
        previous = None if simulated or merged_error or observations else CONTINUOUS_RESEARCH_EVENTS.get(event_key)
        if isinstance(previous, Mapping):
            recorded = CONTINUOUS_RESEARCH_SNAPSHOTS.get(str(previous.get("snapshot_id") or ""))
            if isinstance(recorded, ContinuousResearchSnapshot):
                return ContinuousUpdateResponse(snapshot=recorded, deduplicated=True, check_status="checked_unchanged", inbox_item_id=previous.get("inbox_item_id"))
        ledger = _latest_confirmed_ledger(account_id, topic_id)
        claims = continuous_claim_inputs(ledger)
        baseline = CONTINUOUS_RESEARCH_SNAPSHOTS.get(parent.last_valid_comparison.snapshot_id) if parent.last_valid_comparison else None
        if not isinstance(baseline, ContinuousResearchSnapshot) or baseline.account_id != account_id or baseline.topic_id != topic_id:
            baseline = None
        updated, _ = apply_continuous_update(parent, as_of=_continuous_later_time(as_of, parent.as_of) if not simulated else as_of,
            trigger_kind=trigger_kind, updated_bundles=bundles or None, updated_prices=prices or None,
            confirmed_claims=claims or None, check_error=merged_error if not bundles and not prices else None,
            comparison_baseline=baseline)
        if not simulated and not updated.is_simulated and ledger:
            # A correction after a user's decision must retain that decision and
            # request a fresh review of the corrected evidence.
            extra = list(updated.pending_proposals)
            for active in _topic_pending_proposals(account_id, topic_id):
                claim = next((c for c in ledger.claims if c.claim_id == active["target_claim_id"]), None)
                before = old.get(active["symbol"].upper())
                after = next((c for c in updated.candidates if c.symbol.upper() == active["symbol"].upper()), None)
                if not claim or not before or not after or any(p.target_claim_id == claim.claim_id for p in extra):
                    continue
                changed = []
                for key in active["affected_metric_keys"]:
                    if claim.kind == "holding_reason" and (holding_condition_limit(before, key) or holding_condition_limit(after, key)):
                        continue
                    if not hasattr(before.fact_bundle, key) or not hasattr(after.fact_bundle, key):
                        continue
                    prev, value = getattr(before.fact_bundle, key), getattr(after.fact_bundle, key)
                    if prev == value or value is None:
                        continue
                    for trigger in claim.watch_triggers:
                        if trigger.metric_key != key or trigger.operator not in ("<", "<=", ">", ">=") or trigger.threshold_decimal is None:
                            continue
                        try:
                            v, t = Decimal(value), Decimal(trigger.threshold_decimal)
                            hit = {"<": v < t, "<=": v <= t, ">": v > t, ">=": v >= t}[trigger.operator]
                        except (ValueError, ArithmeticError):
                            hit = False
                        if hit:
                            changed.append(key)
                            break
                if changed:
                    extra.append(PendingJudgmentProposal(target_claim_id=claim.claim_id,
                        base_ledger_version=ledger.version, affected_metric_keys=changed,
                        target_kind=active["target_kind"], symbol=active["symbol"], old_statement=claim.statement,
                        **proposal_revision(before, after, changed)))
            # Bind a review to the specific decided disclosure, not merely a
            # similarly named metric in another filing or an older judgment.
            linked_claims: set[str] = set()
            has_same_filing_correction = any(symbol in old
                and old[symbol].fact_bundle.accession == bundle.accession
                and old[symbol].fact_bundle.content_sha256 != bundle.content_sha256
                for symbol, bundle in bundles.items())
            decided_bases = ({row.version: row for row in _account_ledgers_for_topic(account_id, topic_id)
                             if row.review_status == "confirmed"} if has_same_filing_correction else {})
            if has_same_filing_correction:
                from .research_radar_due import decided_proposal_snapshots
                prior_decisions = decided_proposal_snapshots(CONTINUOUS_RESEARCH_SNAPSHOTS, account_id, topic_id)
            else:
                prior_decisions = []
            for prior in reversed(prior_decisions):
                if prior.is_simulated:
                    continue
                for prop in prior.pending_proposals:
                    if prop.status not in ("accepted", "rejected", "kept_dissent") or prop.target_claim_id in linked_claims:
                        continue
                    claim = next((c for c in ledger.claims if c.claim_id == prop.target_claim_id), None)
                    base = decided_bases.get(prop.base_ledger_version)
                    expected = next((c for c in base.claims if c.claim_id == prop.target_claim_id), None) if base else None
                    if expected and prop.status == "accepted":
                        expected = _accepted_continuous_claim(expected, prop, prop.decision_note)
                    if not claim or not expected or claim != expected:
                        continue
                    before = old.get(prop.symbol.upper())
                    after = next((c for c in updated.candidates if c.symbol.upper() == prop.symbol.upper()), None)
                    decided = next((c for c in prior.candidates if c.symbol.upper() == prop.symbol.upper()), None)
                    if (not before or not after or not decided
                            or before.fact_bundle.accession != after.fact_bundle.accession
                            or before.fact_bundle.accession != decided.fact_bundle.accession
                            or before.fact_bundle.period_end_date != decided.fact_bundle.period_end_date
                            or before.fact_bundle.content_sha256 == after.fact_bundle.content_sha256):
                        continue
                    changed = [key for key in prop.affected_metric_keys if hasattr(before.fact_bundle, key)
                               and getattr(before.fact_bundle, key) == getattr(decided.fact_bundle, key)
                               and getattr(before.fact_bundle, key) != getattr(after.fact_bundle, key)
                               and (claim.kind != "holding_reason" or
                                    (not holding_condition_limit(before, key) and not holding_condition_limit(after, key)))]
                    if not changed:
                        continue
                    linkage = {"prior_decision_proposal_id": prop.proposal_id,
                               "prior_decision_snapshot_id": prior.snapshot_id,
                               "prior_decision": prop.status}
                    existing = next((i for i, p in enumerate(extra) if p.target_claim_id == claim.claim_id), None)
                    if existing is not None:
                        existing_prop = extra[existing]
                        extra[existing] = existing_prop.model_copy(update={**linkage,
                            "affected_metric_keys": list(dict.fromkeys([*existing_prop.affected_metric_keys, *changed])),
                            **proposal_revision(before, after, [*existing_prop.affected_metric_keys, *changed], corrected=True)})
                    else:
                        extra.append(PendingJudgmentProposal(target_claim_id=claim.claim_id,
                            base_ledger_version=ledger.version, affected_metric_keys=changed,
                            target_kind=prop.target_kind, symbol=prop.symbol, old_statement=claim.statement,
                            **proposal_revision(before, after, changed, corrected=True), **linkage))
                    linked_claims.add(claim.claim_id)
            updated = updated.model_copy(update={"pending_proposals": extra})
        if not simulated and not updated.is_simulated:
            event_keys = list(updated.source_event_keys)
            for symbol, bundle in bundles.items():
                prior = old.get(symbol)
                if prior and (prior.fact_bundle.accession, prior.fact_bundle.content_sha256) == (bundle.accession, bundle.content_sha256):
                    continue
                event_keys.extend([f"sec:{bundle.accession}", f"revision:{bundle.cik}:{bundle.accession}:{bundle.content_sha256}"])
            if canonical_event_key:
                event_keys.append(canonical_event_key)
            updated = updated.model_copy(update={"source_event_keys": list(dict.fromkeys(event_keys))})
        signal_payload = None
        signal_key = None
        signal_is_new = False
        if trusted_signal_inputs is not None and updated.update_diff and not simulated and not merged_error:
            from .research_continuous_signal_replay import evaluate_trusted_signal
            symbol_for_signal = (event_symbol or "").upper()
            quote_for_signal = prices.get(symbol_for_signal)
            signal_result, signal_payload = evaluate_trusted_signal(trusted_signal_inputs,
                account_id=account_id, topic_id=topic_id, symbol=symbol_for_signal,
                cutoff=_continuous_input_time(as_of, cutoff=True), quote=quote_for_signal,
                portfolio_repo=PORTFOLIO_SNAPSHOTS)
            replay_id = signal_result.get("replay_id")
            if replay_id and signal_payload is not None:
                signal_key = f"continuous_signal_replay:{account_id}:{topic_id}:{replay_id}"
                prior_signal = CONTINUOUS_RESEARCH_EVENTS.get(signal_key)
                prior_snapshot = (CONTINUOUS_RESEARCH_SNAPSHOTS.get(str(prior_signal.get("snapshot_id") or ""))
                                  if isinstance(prior_signal, Mapping) else None)
                # An interrupted in-memory publication may leave an orphan
                # replay record; it must not suppress the retry.
                recorded = isinstance(prior_snapshot, ContinuousResearchSnapshot) and prior_snapshot.account_id == account_id and prior_snapshot.topic_id == topic_id
                signal_is_new = not recorded and signal_result.get("status") == "evaluated"
            updated = updated.model_copy(update={"update_diff": updated.update_diff.model_copy(update={"signal_assessment": signal_result}),
                "exportable": updated.exportable and signal_result.get("exportable", True)})
        status: CheckStatus = updated.update_diff.check_status if updated.update_diff else "checked_unchanged"
        affected = bool(updated.update_diff and updated.update_diff.affected_symbols) or signal_is_new
        if signal_is_new and updated.update_diff:
            status = "checked_changed"
            updated = updated.model_copy(update={"update_diff": updated.update_diff.model_copy(update={"check_status": status})})
        if late_corrections and updated.update_diff:
            updated = updated.model_copy(update={"update_diff": updated.update_diff.model_copy(update={
                "explanation": f"{updated.update_diff.explanation} Historical correction recorded for {', '.join(late_corrections)}; current-period facts retained.",
            })})
        if not affected and not simulated and not late_corrections:
            CONTINUOUS_RESEARCH_EVENTS.put(check_key, {**meta, "account_id": account_id, "topic_id": topic_id,
                "tracking_status": meta.get("tracking_status") or parent.tracking_status,
                "latest_check_status": "check_failed" if merged_error else "checked_unchanged",
                "latest_check_error": merged_error,
                "last_successful_check_at": (meta.get("last_successful_check_at", parent.created_at)) if merged_error else _continuous_later_time(as_of, str(meta.get("last_successful_check_at") or as_of))})
            if not merged_error:
                CONTINUOUS_RESEARCH_EVENTS.put(event_key, {"account_id": account_id, "topic_id": topic_id, "snapshot_id": parent.snapshot_id, "canonical_event_key": canonical_event_key, "as_of": as_of, "input": material})
            return ContinuousUpdateResponse(snapshot=updated if merged_error else parent, check_status="check_failed" if merged_error else "checked_unchanged")
        if merged_error and updated.update_diff:
            updated = updated.model_copy(update={"update_diff": updated.update_diff.model_copy(update={
                "check_status": "check_failed", "check_error": merged_error,
                "last_successful_check_at": meta.get("last_successful_check_at", parent.created_at),
                "explanation": f"{updated.update_diff.explanation} {merged_error}",
            })})
            status = "check_failed"
        updated = publish_judgments(_review_continuous_goals(updated), parent, claims)
        if not _snapshot_sources_exportable(account_id, updated):
            updated = updated.model_copy(update={"exportable": False})
        # Simulations are selectable snapshots but never advance the real version chain.
        if not simulated and not updated.is_simulated:
            version_id = _append_continuous_research_version(account_id, topic_id, updated, note=f"Continuous update {updated.snapshot_id} ({trigger_kind})")
            updated = updated.model_copy(update={"version_id": version_id})
        else:
            updated = updated.model_copy(update={"version_id": parent.version_id})
        if signal_is_new and signal_key and signal_payload is not None:
            CONTINUOUS_RESEARCH_EVENTS.put(signal_key, {"account_id": account_id, "topic_id": topic_id,
                "snapshot_id": updated.snapshot_id, "replay_id": updated.update_diff.signal_assessment["replay_id"],
                "payload": signal_payload})
        CONTINUOUS_RESEARCH_SNAPSHOTS.put(updated.snapshot_id, updated)
        if simulated or updated.is_simulated:
            return ContinuousUpdateResponse(snapshot=updated, check_status=status)
        CONTINUOUS_RESEARCH_EVENTS.put(check_key, {**meta, "account_id": account_id, "topic_id": topic_id,
            "tracking_status": meta.get("tracking_status") or updated.tracking_status,
            "latest_check_status": status, "latest_check_error": merged_error,
            "last_successful_check_at": (meta.get("last_successful_check_at", parent.created_at)) if merged_error else _continuous_later_time(as_of, str(meta.get("last_successful_check_at") or as_of))})
        inbox_id = _emit_continuous_inbox_item(account_id, topic_id, parent, updated,
            canonical_event_key=canonical_event_key, confirmed_ledger=ledger,
            event_symbol=event_symbol, force_emit_reason=force_emit_reason, delivery_counts=delivery_counts)
        CONTINUOUS_RESEARCH_EVENTS.put(event_key, {"account_id": account_id, "topic_id": topic_id,
            "snapshot_id": updated.snapshot_id, "parent_snapshot_id": parent.snapshot_id,
            "canonical_event_key": canonical_event_key, "as_of": as_of, "input": material, "inbox_item_id": inbox_id})
        return ContinuousUpdateResponse(snapshot=updated, check_status=status, inbox_item_id=inbox_id)
    return CONTINUOUS_RESEARCH_EVENTS.with_advisory_lock(f"continuous:{account_id}:{topic_id}", publish)


@app.post(
    "/v2/research/topics/{topic_id}/continuous/updates",
    response_model=ContinuousUpdateResponse,
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
)
def apply_continuous_update_endpoint(
    topic_id: str,
    request: ContinuousUpdateRequest,
    http_request: Request,
    trusted_fixture: bool = Depends(_allow_raw_continuous_test_fixtures),
) -> ContinuousUpdateResponse:
    account = _authenticated_account(http_request.headers.get("Authorization"))
    try:
        research_topics.get(account.account_id, topic_id)
    except TopicNotFound as error:
        raise ApiProblem(404, "not_found", "Research topic not found.") from error
    simulation = request.trigger_kind == "price_control_sim" or any(p.is_simulated for p in (request.updated_prices or {}).values())
    if not trusted_fixture and not simulation:
        raise ApiProblem(403, "invalid_request", "Direct financial inputs cannot update real research. Use the server's authorized check for new evidence or a simulated price comparison.")
    return _publish_continuous_update(
        account.account_id, topic_id, as_of=request.as_of, trigger_kind=request.trigger_kind,
        parent_snapshot_id=request.parent_snapshot_id, canonical_event_key=request.canonical_event_key,
        updated_bundles=request.updated_bundles, updated_prices=request.updated_prices,
        confirmed_claims=request.confirmed_claims, check_error=request.check_error,
        simulated=simulation,
    )

@app.post(
    "/v2/research/topics/{topic_id}/continuous/reprice",
    response_model=ContinuousResearchSnapshot,
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
)
def reprice_continuous_snapshot_endpoint(
    topic_id: str,
    request: ContinuousRepriceRequest,
    http_request: Request,
    trusted_fixture: bool = Depends(_allow_raw_continuous_test_fixtures),
) -> ContinuousResearchSnapshot:
    account = _authenticated_account(http_request.headers.get("Authorization"))
    try:
        research_topics.get(account.account_id, topic_id)
    except TopicNotFound as error:
        raise ApiProblem(404, "not_found", "Research topic not found.") from error
    parent = _resolve_parent_continuous_snapshot(account.account_id, topic_id, request.parent_snapshot_id)
    simulate = request.is_simulated or not trusted_fixture
    enforced_prices = {
        sym.upper(): (
            anchor.model_copy(update={"is_simulated": True, "provider": "simulated_control" if anchor.provider == "twelve_data" else anchor.provider})
            if simulate and not anchor.is_simulated
            else anchor
        )
        for sym, anchor in request.prices.items()
    }
    return _publish_continuous_update(
        account.account_id, topic_id, as_of=request.as_of,
        trigger_kind="price_control_sim" if simulate else "price_update",
        parent_snapshot_id=request.parent_snapshot_id, updated_prices=enforced_prices,
        simulated=simulate,
    ).snapshot

def _holding_conditions_view(account_id: str, topic_id: str, snapshot: ContinuousResearchSnapshot | None) -> list[dict[str, Any]]:
    ledger = _latest_confirmed_ledger(account_id, topic_id)
    if not ledger:
        return []
    rows = []
    subscriptions = [s for s in _account_subscriptions(account_id) if s.enabled and
                     (s.topic_id == topic_id or topic_id in s.topic_ids)]
    check_meta = CONTINUOUS_RESEARCH_EVENTS.get(_topic_check_key(account_id, topic_id)) or {}
    for claim in ledger.claims:
        if claim.kind != "holding_reason" or claim.status in ("superseded", "invalidated"):
            continue
        symbol = (claim.symbol or ledger.symbol or "").upper()
        candidate = next((c for c in snapshot.candidates if c.symbol.upper() == symbol), None) if snapshot and not snapshot.is_simulated else None
        for trigger in claim.watch_triggers:
            reason = None
            if trigger.kind != "metric_rule" or not trigger.metric_key or trigger.operator not in ("<", "<=", ">", ">=") or trigger.threshold_decimal is None:
                reason = "A confirmed metric, operator and threshold are required."
            else:
                reason = holding_condition_limit(candidate, trigger.metric_key)
                if not reason:
                    matching = [sub for sub in subscriptions if (sub.symbol or "").upper() == symbol]
                    kind = "price" if trigger.metric_key in {"price", "price_usd", "reference_price", "reference_price_usd"} else "disclosure"
                    checks = [c for sub in matching for c in sub.source_checks if c.kind == kind]
                    checks.extend(SourceCheck.model_validate(row) for row in check_meta.get("source_checks", [])
                                  if row.get("symbol", "").upper() == symbol and row.get("kind") == kind)
                    if not matching:
                        reason = "No active tracking subscription covers this company and topic."
                    elif not checks or max(checks, key=lambda c: c.checked_at).status != "ok":
                        reason = "The required source has no current successful check."
            rows.append({"claim_id": claim.claim_id, "trigger_id": trigger.trigger_id, "symbol": symbol,
                         "status": "limited" if reason else "monitoring", "reason": reason})
    return rows


def _accepted_continuous_claim(claim: ThesisClaim, proposal: PendingJudgmentProposal, note: str | None) -> ThesisClaim:
    """Replay and acceptance must bind the same complete evidence history."""
    return claim.model_copy(update={
        "statement": proposal.proposed_statement,
        "evidence_refs": list(dict.fromkeys([*claim.evidence_refs, *proposal.evidence_refs])),
        "user_note": note or claim.user_note,
    })


def _proposal_is_current(account_id: str, topic_id: str, snapshot: ContinuousResearchSnapshot, prop: Any,
                         context: tuple[Any, dict[int, Any], Any] | None = None) -> bool:
    if snapshot.is_simulated or prop.status != "pending":
        return False
    if context is None:
        ledgers = [x for x in _account_ledgers_for_topic(account_id, topic_id) if x.review_status == "confirmed"]
        latest = _resolve_parent_continuous_snapshot(account_id, topic_id, None)
        context = (ledgers[-1] if ledgers else None, {x.version: x for x in ledgers}, latest)
    ledger, by_version, latest = context
    base = by_version.get(prop.base_ledger_version)
    current_claim = next((c for c in ledger.claims if c.claim_id == prop.target_claim_id), None) if ledger else None
    base_claim = next((c for c in base.claims if c.claim_id == prop.target_claim_id), None) if base else None
    if not current_claim or not base_claim or current_claim != base_claim or base_claim.statement != prop.old_statement:
        return False
    old = next((c for c in snapshot.candidates if c.symbol.upper() == prop.symbol.upper()), None)
    now = next((c for c in latest.candidates if c.symbol.upper() == prop.symbol.upper()), None)
    if not old or not now:
        return False
    if set(old.fact_bundle.counter_evidence) != set(now.fact_bundle.counter_evidence):
        return False
    for key in prop.affected_metric_keys:
        if key in {"price", "price_usd", "reference_price", "reference_price_usd"}:
            if not old.reference_price or not now.reference_price or old.reference_price.price_usd != now.reference_price.price_usd:
                return False
        else:
            if getattr(old.fact_bundle, key, None) != getattr(now.fact_bundle, key, None):
                return False
            if old.fact_bundle.period_end_date != now.fact_bundle.period_end_date:
                return False
            if old.fact_bundle.metric_provenance.get(key) != now.fact_bundle.metric_provenance.get(key):
                return False
    return True


def _snapshot_proposal_view(account_id: str, topic_id: str, snapshot: ContinuousResearchSnapshot,
                            active: list[dict[str, Any]] | None = None) -> ContinuousResearchSnapshot:
    if snapshot.is_simulated:
        return snapshot
    if active is None:
        active = _topic_pending_proposals(account_id, topic_id)
    active_ids = {p["proposal_id"] for p in active}
    proposals = []
    for prop in snapshot.pending_proposals:
        if prop.status == "pending" and prop.proposal_id not in active_ids:
            successor = next((p for p in active if p["target_claim_id"] == prop.target_claim_id), None)
            prop = prop.model_copy(update={"status": "superseded",
                "superseded_reason": "The judgment or relevant evidence has changed.",
                "successor_proposal_id": successor["proposal_id"] if successor else None,
                "successor_snapshot_id": successor["snapshot_id"] if successor else None})
        proposals.append(prop)
    return snapshot.model_copy(update={"pending_proposals": proposals})


def _topic_pending_proposals(account_id: str, topic_id: str) -> list[dict[str, Any]]:
    from .research_radar_due import pending_review_snapshots
    snapshots = pending_review_snapshots(CONTINUOUS_RESEARCH_SNAPSHOTS, account_id, topic_id)
    if not snapshots:
        return []
    ledgers = [x for x in _account_ledgers_for_topic(account_id, topic_id) if x.review_status == "confirmed"]
    context = (ledgers[-1] if ledgers else None, {x.version: x for x in ledgers}, snapshots[-1])
    return [{**prop.model_dump(mode="json"), "snapshot_id": snap.snapshot_id}
            for snap in snapshots for prop in snap.pending_proposals
            if _proposal_is_current(account_id, topic_id, snap, prop, context)]


def _account_pending_proposals(account_id: str, *, ledger_versions: dict[str, int] | None = None) -> list[dict[str, Any]]:
    from .research_radar_due import pending_review_snapshots
    snapshots: dict[str, list[ContinuousResearchSnapshot]] = {}
    for snap in pending_review_snapshots(CONTINUOUS_RESEARCH_SNAPSHOTS, account_id):
        if isinstance(snap, ContinuousResearchSnapshot) and snap.account_id == account_id and not snap.is_simulated:
            snapshots.setdefault(snap.topic_id, []).append(snap)
    ledgers: dict[str, list[ThesisLedger]] = {}
    for _, ledger in account_items(THESIS_LEDGERS, account_id):
        if isinstance(ledger, ThesisLedger) and ledger.account_id == account_id and ledger.review_status == "confirmed":
            ledgers.setdefault(ledger.topic_id, []).append(ledger)
            if ledger_versions is not None:
                ledger_versions[ledger.topic_id] = max(ledger.version, ledger_versions.get(ledger.topic_id, 0))
    result = []
    for topic_id, versions in snapshots.items():
        versions.sort(key=lambda x: (x.created_at, x.snapshot_id))
        confirmed = sorted(ledgers.get(topic_id, []), key=lambda x: (x.version, x.created_at))
        context = (confirmed[-1] if confirmed else None, {x.version: x for x in confirmed}, versions[-1])
        result.extend({**prop.model_dump(mode="json"), "snapshot_id": snap.snapshot_id, "topic_id": topic_id}
                      for snap in versions for prop in snap.pending_proposals
                      if _proposal_is_current(account_id, topic_id, snap, prop, context))
    return result


@app.post(
    "/v2/research/topics/{topic_id}/continuous/snapshots/{snapshot_id}/proposals/{proposal_id}/decide",
    response_model=ContinuousResearchSnapshot,
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
)
def decide_continuous_proposal_endpoint(
    topic_id: str,
    snapshot_id: str,
    proposal_id: str,
    request: ContinuousProposalDecisionRequest,
    http_request: Request,
) -> ContinuousResearchSnapshot:
    account = _authenticated_account(http_request.headers.get("Authorization"))
    def decide() -> ContinuousResearchSnapshot:
        try:
            research_topics.get(account.account_id, topic_id)
        except TopicNotFound as error:
            raise ApiProblem(404, "not_found", "Research topic not found.") from error
        snap = _get_continuous_snapshot_or_404(account.account_id, topic_id, snapshot_id)
        if snap.is_simulated:
            raise ApiProblem(409, "lifecycle_conflict", "Simulated proposals cannot change a real judgment.")
        receipt_key = f"decision_receipt:{account.account_id}:{topic_id}:{request.request_id}"
        digest = sha256(json.dumps({"snapshot_id": snapshot_id, "proposal_id": proposal_id,
                                    "request": request.model_dump(mode="json", exclude_unset=True)}, sort_keys=True).encode()).hexdigest()
        receipt = CONTINUOUS_RESEARCH_EVENTS.get(receipt_key)
        if receipt:
            if receipt.get("kind") != "proposal" or receipt.get("digest") != digest:
                raise ApiProblem(409, "lifecycle_conflict", "Request ID was already used for a different decision.")
            return ContinuousResearchSnapshot.model_validate(receipt["result"])
        prop = next((p for p in snap.pending_proposals if p.proposal_id == proposal_id), None)
        if prop is None:
            raise ApiProblem(404, "not_found", "Proposal not found.")
        if not _proposal_is_current(account.account_id, topic_id, snap, prop):
            raise ApiProblem(409, "lifecycle_conflict", "This proposal has been decided or its judgment or evidence changed; review current pending items.")
        confirmed = _latest_confirmed_ledger(account.account_id, topic_id)
        if request.decision == "defer":
            updated = snap.model_copy(update={"pending_proposals": [
                p.model_copy(update={"decision_note": request.decision_note}) if p.proposal_id == proposal_id else p
                for p in snap.pending_proposals]})
        else:
            updated = decide_judgment_proposal(snap, proposal_id=proposal_id,
                decision=request.decision, decision_note=request.decision_note)
        if request.decision == "accept":
            claims = [_accepted_continuous_claim(c, prop, request.decision_note) if c.claim_id == prop.target_claim_id else c
                for c in confirmed.claims]
            ledger = confirm_thesis_ledger_version(account_id=account.account_id, topic_id=topic_id,
                claims=claims, previous_confirmed=confirmed,
                decision_summary=f"Accepted proposal {proposal_id} on snapshot {snapshot_id}")
            THESIS_LEDGERS.put(f"{account.account_id}:{topic_id}:v{ledger.version}", ledger)
        CONTINUOUS_RESEARCH_SNAPSHOTS.put(updated.snapshot_id, updated)
        CONTINUOUS_RESEARCH_EVENTS.put(receipt_key, {"account_id": account.account_id, "topic_id": topic_id,
            "kind": "proposal", "digest": digest, "result": updated.model_dump(mode="json"),
            "snapshot_id": snapshot_id, "proposal_id": proposal_id, "target_claim_id": prop.target_claim_id,
            "decision": request.decision, "decision_note": request.decision_note,
            "base_ledger_version": prop.base_ledger_version, "decided_at": lifecycle_clock.now().isoformat()} )
        return updated
    return CONTINUOUS_RESEARCH_EVENTS.with_advisory_lock(f"continuous:{account.account_id}:{topic_id}", decide)


@app.post(
    "/v2/research/topics/{topic_id}/continuous/tracking",
    response_model=ContinuousTrackingResponse,
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
)
def set_continuous_tracking_endpoint(
    topic_id: str,
    request: ContinuousTrackingRequest,
    http_request: Request,
) -> ContinuousTrackingResponse:
    account = _authenticated_account(http_request.headers.get("Authorization"))
    def set_tracking() -> ContinuousTrackingResponse:
        try:
            research_topics.get(account.account_id, topic_id)
        except TopicNotFound as error:
            raise ApiProblem(404, "not_found", "Research topic not found.") from error
        snaps = _topic_continuous_snapshots(account.account_id, topic_id)
        if not snaps:
            raise ApiProblem(404, "not_found", "No continuous research snapshot exists for this topic.")
        latest = _resolve_parent_continuous_snapshot(account.account_id, topic_id, None)
        if request.enabled and not _continuous_fetch_allowed(latest):
            raise ApiProblem(409, "lifecycle_conflict", latest.task.stop_reason or "自动取数已关闭。")
        status_val: Literal["untracked", "tracked"] = "tracked" if request.enabled else "untracked"
        updated_latest = latest.model_copy(update={"tracking_status": status_val})
        CONTINUOUS_RESEARCH_SNAPSHOTS.put(updated_latest.snapshot_id, updated_latest)

        check_key = _topic_check_key(account.account_id, topic_id)
        prev_meta = CONTINUOUS_RESEARCH_EVENTS.get(check_key) or {}
        CONTINUOUS_RESEARCH_EVENTS.put(
            check_key,
            {
                **prev_meta,
                "account_id": account.account_id,
                "topic_id": topic_id,
                "tracking_status": status_val,
                "tracking_requested": request.enabled,
                "tracking_requirement": {"enabled": request.enabled, "lookback_days": request.lookback_days,
                    "check_interval_minutes": request.check_interval_minutes,
                    "effective_at": (prev_meta.get("tracking_requirement") or {}).get("effective_at") if request.enabled and (prev_meta.get("tracking_requirement") or {}).get("enabled") else lifecycle_clock.now().isoformat()},
                "latest_check_status": prev_meta.get("latest_check_status") or "checked_unchanged",
                "last_successful_check_at": prev_meta.get("last_successful_check_at", latest.created_at),
            },
        )

        existing_subs = {s.cik: s for s in _account_subscriptions(account.account_id)}
        sub_ids: list[str] = []
        for cand in latest.candidates:
            if cand.cik == "0000000000":
                continue
            prev_sub = existing_subs.get(cand.cik)
            if prev_sub is None:
                if not request.enabled:
                    continue
                prev_sub = FilingWatchSubscription(account_id=account.account_id, cik=cand.cik,
                    symbol=cand.symbol, company_name=cand.company_name, enabled=False,
                    watched_channels=["v1_events", "earnings_delta"])
            upd_sub = update_tracking_reasons(prev_sub, topic_id=topic_id, topic_enabled=request.enabled,
                lookback_days=request.lookback_days, check_interval_minutes=request.check_interval_minutes)
            WATCH_SUBSCRIPTIONS.put(upd_sub.subscription_id, upd_sub)
            sub_ids.append(upd_sub.subscription_id)

        return ContinuousTrackingResponse(
            topic_id=topic_id,
            tracking_status=status_val,
            subscription_ids=sub_ids,
            companies=_tracking_companies(account.account_id, updated_latest, enabled=request.enabled),
        )

    return CONTINUOUS_RESEARCH_EVENTS.with_advisory_lock(f"continuous:{account.account_id}:{topic_id}",
        lambda: CONTINUOUS_RESEARCH_EVENTS.with_advisory_lock(f"tracking:{account.account_id}", set_tracking))


class ContinuousLaunchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbols: list[str] = Field(min_length=1, max_length=6)
    source_ids: list[str] = Field(default_factory=list, max_length=100)
    scope: str = Field(default="", max_length=10000)
    controls: TaskControls = Field(default_factory=TaskControls)
    question: str | None = Field(default=None, max_length=10000)
    horizon_months: int = Field(default=12, ge=1, le=120)
    currency: str = Field(default="USD", max_length=16)
    as_of: str | None = Field(default=None, max_length=64)
    manual_prices: dict[str, str] | None = None
    auto_track: bool = False
    range_confirmed: bool = False
    topic_id: str | None = Field(default=None, min_length=1, max_length=120)
    cache_only: bool = False


class ContinuousLaunchResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topic: ResearchTopic
    snapshot: ContinuousResearchSnapshot


class ContinuousCheckNowRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    as_of: str | None = Field(default=None, max_length=64)
    manual_prices: dict[str, str] | None = None
    cache_only: bool = False


def _latest_fact_decimal(snap: Any, line_name: str, as_of_date: date | None) -> Decimal | None:
    by_tag = (getattr(snap, "facts_by_line", None) or {}).get(line_name) or {}
    candidates: list[tuple[str, Decimal]] = []
    for unit_map in by_tag.values():
        for rows in (unit_map or {}).values():
            for row in rows or ():
                if not isinstance(row, Mapping):
                    continue
                filed_raw = row.get("filed")
                if as_of_date is not None and isinstance(filed_raw, str):
                    try:
                        if date.fromisoformat(filed_raw[:10]) > as_of_date:
                            continue
                    except ValueError:
                        pass
                raw_val = row.get("val")
                try:
                    dec = Decimal(str(raw_val).strip())
                except Exception:
                    continue
                if dec.is_finite():
                    candidates.append((str(row.get("end") or ""), dec))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0], reverse=True)
    return candidates[0][1]


def _continuous_fetch_allowed(snapshot: ContinuousResearchSnapshot) -> bool:
    return not snapshot.task or not snapshot.task.controls.restriction()


def _continuous_historical_reconstruction(as_of: str, started_at: datetime, explicit: bool = False) -> bool:
    """Detect earlier UTC dates; same-day historical cutoffs require an explicit flag."""
    cutoff = datetime.fromisoformat(as_of.replace("Z", "+00:00"))
    if cutoff.tzinfo is None:
        cutoff = cutoff.replace(tzinfo=timezone.utc)
    if started_at.tzinfo is None:
        started_at = started_at.replace(tzinfo=timezone.utc)
    return explicit or cutoff.astimezone(timezone.utc).date() < started_at.astimezone(timezone.utc).date()


def _continuous_cache_time(*values: Any) -> str | None:
    timestamps = [value for value in values if isinstance(value, datetime)]
    if not timestamps:
        return None
    return min((value if value.tzinfo else value.replace(tzinfo=timezone.utc) for value in timestamps)).isoformat()


def _unavailable_continuous_bundle(symbol: str, as_of: str, *, historical_reconstruction: bool = False,
                                   started_at: datetime | None = None) -> CompanyFactBundleRef:
    started_at = started_at or lifecycle_clock.now()
    return CompanyFactBundleRef(entity_id=f"sym:{symbol}", cik="0000000000", symbol=symbol, valuation_model="unknown",
        company_name=symbol, accession="unavailable", form_type="n/a", period_end_date=as_of[:10],
        period_label="unavailable", disclosed_at=as_of, obtained_at=lifecycle_clock.now().isoformat(),
        historical_reconstruction=_continuous_historical_reconstruction(as_of, started_at, historical_reconstruction),
        content_sha256=content_hash({"symbol": symbol, "status": "unavailable"}), open_gaps=["snapshot_unavailable"])


def _fetch_continuous_candidate_inputs(
    account_id: str,
    symbol: str,
    *,
    as_of_date: date | None,
    as_of_iso: str,
    manual_prices: Mapping[str, str] | None = None,
    cache_only: bool = False,
    hook_dict: Mapping[str, Any] | None = None,
    refresh_disclosure: bool = False,
    needs_price: bool = True,
    historical_reconstruction: bool = False,
) -> tuple[CompanyFactBundleRef, ReferencePriceAnchor | None]:
    started_at = lifecycle_clock.now()
    is_reconstruction = _continuous_historical_reconstruction(as_of_iso, started_at, historical_reconstruction)
    hooks = hook_dict or {}
    sym_u = symbol.strip().upper()
    policy = hooks.get("policy") or load_fin_data_policy()
    user_agent = os.getenv("FORESIGHTNINE_SEC_USER_AGENT") or os.getenv("SEC_EDGAR_USER_AGENT") or "ForesightNine/1.0 research@foresightnine.local"
    limiter = hooks.get("limiter") or SecPacingLimiter.from_env()
    transport = hooks.get("transport")
    stream_transport = hooks.get("stream_transport")
    snap_cache = hooks.get("snapshot_cache") if hooks.get("snapshot_cache") is not None else PEER_COMPANY_SNAPSHOTS
    bank_cache = hooks.get("bank_cache") if hooks.get("bank_cache") is not None else BANK_DISCLOSURE_SNAPSHOTS

    try:
        snap, snap_hit = load_or_fetch_company_snapshot(
            symbol=sym_u,
            user_agent=user_agent,
            limiter=limiter,
            snapshot_cache=snap_cache,
            min_projection_version=8,
            cache_only=cache_only,
            force_refresh=refresh_disclosure and not cache_only,
            transport=transport,
            stream_transport=stream_transport,
            policy=policy,
        )
    except (TimeoutError, ConnectionError, OSError):
        snap = None
        snap_hit = False
    try:
        if not needs_price:
            close = _PeerClose()
        elif callable(hooks.get("quote_resolver")):
            close = _PeerClose(*hooks["quote_resolver"](sym_u, as_of_date))
        else:
            close = _resolve_peer_close(
                sym_u,
                account_id=account_id,
                as_of=as_of_date,
                cache_only=cache_only,
                manual_prices=manual_prices,
                policy=policy,
            )
    except (TimeoutError, ConnectionError, OSError, ValueError):
        # A quote provider outage must not discard usable disclosure evidence.
        close = _PeerClose()
    p_dec, p_date, p_src = close.price, close.session, close.source
    price_exportable = p_src not in ("twelve_data", "yahoo")
    price_anchor: ReferencePriceAnchor | None = None
    if p_dec is not None and p_dec > 0:
        state = price_state(p_date, as_of_iso, close.exchange, p_src == "manual")
        price_anchor = ReferencePriceAnchor(
            symbol=sym_u,
            price_usd=str(p_dec.quantize(Decimal("0.01"))) if state == "current_close" else None,
            price_date=p_date,
            provider="manual_input" if p_src == "manual" else (p_src or "market"),
            exchange=close.exchange,
            split_basis=close.split_basis,
            is_simulated=p_src == "manual",
            # The quote resolver supplies a date, not a close timestamp.  Even
            # on a filing day we cannot infer which event happened first.
            price_disclosure_order="disclosure_order_unknown",
            status=state,
            source_ref=f"{p_src or 'market'}:{sym_u}:{p_date or 'latest'}",
            exportable=price_exportable,
        )

    if snap is None:
        return _unavailable_continuous_bundle(sym_u, as_of_iso, historical_reconstruction=is_reconstruction, started_at=started_at), price_anchor
    qual = qualify_bank_sector_applicability(sic=snap.sic, snap=snap, as_of=as_of_date)

    if qual.is_bank_v4a:
        disc_loader = hooks.get("disclosure_loader")
        disc = None
        if callable(disc_loader):
            disc, disc_hit = disc_loader(snap, as_of=as_of_date, cache_only=cache_only)
        else:
            disc, disc_hit = fetch_bank_disclosure_snapshot(
                snap=snap,
                user_agent=user_agent,
                limiter=limiter,
                bank_cache=bank_cache,
                as_of=as_of_date,
                cache_only=cache_only,
                policy=policy,
                transport=transport,
                stream_transport=stream_transport,
                force_refresh=refresh_disclosure and not cache_only,
            )
        if disc is not None:
            from .research_dividends import trailing_declared_dps
            from .research_continuous_bank_release import bundle_from_verified_release, verified_existing_bank_metric_provenance

            diag = evaluate_bank_diagnostics(disc, as_of=as_of_date)
            tbvps_rep = disc.tbvps_bridge.tbvps_reported_usd if disc.schema_version == BANK_DISCLOSURE_VERSION and disc.tbvps_bridge.tbvps_reported_verified else None
            tbvps_std = disc.tbvps_bridge.tbvps_xbrl_std_usd if disc.schema_version == BANK_DISCLOSURE_VERSION and disc.tbvps_bridge.tbvps_xbrl_std_verified else None
            accession = disc.periodic_accession
            src_id = f"sec:{disc.cik}:{accession}"
            source_ids = [src_id]
            if disc.earnings_8k_accession:
                source_ids.append(f"sec:{disc.cik}:{disc.earnings_8k_accession}")
            try:
                dps, dps_accessions, dps_filed = trailing_declared_dps(
                    snap, date.fromisoformat(disc.period_end_date), as_of_date or lifecycle_clock.now().date()
                )
            except ValueError:
                dps, dps_accessions, dps_filed = None, [], None
            source_ids = list(dict.fromkeys([*source_ids, *(f"sec:{disc.cik}:{acc}" for acc in dps_accessions)]))
            metric_provenance = verified_existing_bank_metric_provenance(disc, tbvps_rep, diag.rotce_q_pct)
            digest = content_hash({
                "cik": disc.cik, "accession": accession, "earnings_accession": disc.earnings_8k_accession, "period": disc.fiscal_period_label,
                "tbvps": tbvps_rep or tbvps_std, "rotce": diag.rotce_q_pct, "cet1": disc.cet1_standardized_pct,
                "annual_declared_dps": str(dps) if dps is not None else None, "dps_accessions": dps_accessions,
                "cet1_reg_min": disc.cet1_reg_min_pct, "cet1_buffer": diag.cet1_buffer_bps,
                "nii": disc.nii_gaap_q_usd, "source_ids": sorted(source_ids), "data_gaps": sorted(disc.data_gaps),
                "metric_provenance": metric_provenance,
            })

            base_bundle = CompanyFactBundleRef(
                    entity_id=f"cik:{disc.cik}",
                    cik=disc.cik,
                    symbol=disc.symbol,
                    company_name=disc.company_name or snap.company_name or sym_u,
                    sector_plugin="v4a_us_major_banks",
                    accession=accession,
                    form_type=disc.periodic_form,
                    period_end_date=disc.period_end_date,
                    period_label=disc.fiscal_period_label,
                    disclosed_at=max(filter(None, [disc.periodic_filed_at, disc.earnings_8k_filed_at, dps_filed.isoformat() if dps_filed else None])),
                    obtained_at=lifecycle_clock.now().isoformat(),
                    source_cached_at=_continuous_cache_time(getattr(snap, "cached_at", None) if snap_hit else None, getattr(disc, "cached_at", None) if disc_hit else None),
                    historical_reconstruction=is_reconstruction,
                    source_ids=source_ids,
                    content_sha256=digest,
                    valuation_model="bank_total_return_v1",
                    metric_provenance=metric_provenance,
                    tbvps_reported_usd=tbvps_rep,
                    tbvps_reported_basis="reported_market_convention" if tbvps_rep else "xbrl_std_fallback",
                    tbvps_xbrl_std_usd=tbvps_std,
                    rotce_pct=diag.rotce_q_pct,
                    cet1_pct=disc.cet1_standardized_pct,
                    cet1_reg_min_pct=disc.cet1_reg_min_pct,
                    cet1_buffer_bps=diag.cet1_buffer_bps,
                    nii_q_usd=disc.nii_gaap_q_usd,
                    dividends_per_share_annual_usd=str(dps) if dps is not None else None,
                    open_gaps=[*disc.data_gaps, *([] if dps is not None else ["dividends_per_share_annual_unavailable"])],
                    counter_evidence=[f.detail for f in diag.flags if f.severity in ("red", "yellow")][:2],
                    exportable=True,
                )
            release_bundle = bundle_from_verified_release(base_bundle, disc.verified_newer_earnings_release, as_of_iso)
            from .research_bank_capital import bank_review_from_disclosure

            # A newer 8-K must not borrow an older period's capital clearance.
            bank = release_bundle or base_bundle
            review = bank_review_from_disclosure(bank, disc, as_of_date or lifecycle_clock.now().date())
            verified = {row.key: row for row in review.components}
            provenance = dict(bank.metric_provenance)
            for key, part in verified.items():
                if key in ("cet1_pct", "cet1_requirement_pct", "cet1_buffer_bps"):
                    field = "cet1_reg_min_pct" if key == "cet1_requirement_pct" else key
                    provenance[field] = {"accession": bank.accession, "period_end": bank.period_end_date,
                                         "formula": part.formula, "unit": part.unit, "location": " | ".join(part.sources)}
            return bank.model_copy(update={
                "operating_review": review, "metric_provenance": provenance,
                "source_ids": list(dict.fromkeys([*bank.source_ids, *review.source_ids])),
                "cet1_buffer_bps": verified["cet1_buffer_bps"].value if "cet1_buffer_bps" in verified else None,
                "cet1_reg_min_pct": verified["cet1_requirement_pct"].value if "cet1_requirement_pct" in verified else None,
                "content_sha256": content_hash({"base": bank.content_sha256, "review": review.model_dump(mode="json")}),
            }), price_anchor

        # A known bank with unavailable disclosure must not silently receive
        # the industrial-company FCF valuation model.
        return (
            CompanyFactBundleRef(
                entity_id=f"cik:{snap.cik}", cik=snap.cik, symbol=sym_u,
                company_name=snap.company_name or sym_u,
                sector_plugin="v4a_us_major_banks",
                accession="unavailable", form_type="n/a",
                period_end_date=(as_of_date or lifecycle_clock.now().date()).isoformat(),
                period_label="unavailable", disclosed_at=as_of_iso, obtained_at=lifecycle_clock.now().isoformat(),
            source_cached_at=_continuous_cache_time(getattr(snap, "cached_at", None) if snap_hit else None),
                historical_reconstruction=is_reconstruction,
                content_sha256=content_hash({"cik": snap.cik, "status": "bank_disclosure_unavailable"}),
                valuation_model="bank_total_return_v1",
                open_gaps=["bank_disclosure_unavailable", "dividends_per_share_annual_unavailable"],
            ),
            price_anchor,
        )

    from .fin_data.adapters.sec_events.pacing import sec_get_json
    from .fin_data.adapters.sec_periodic import load_verified_periodic_selection, select_periodic_submissions, store_verified_periodic_selection
    from .research_continuous_corporate import corporate_metrics

    cutoff_dt = datetime.fromisoformat(as_of_iso.replace("Z", "+00:00"))
    try:
        if cache_only:
            filing = load_verified_periodic_selection(snap_cache, snap.cik, cutoff_dt)
            if filing is None:
                raise ValueError("periodic_submissions_unavailable_offline")
        else:
            submission_doc, submission_sha = sec_get_json(
                f"https://data.sec.gov/submissions/CIK{snap.cik}.json", category="filings",
                user_agent=user_agent, limiter=limiter, policy=policy, transport=transport,
                stream_transport=stream_transport, large=True,
            )
            selected = select_periodic_submissions(
                snap.cik, submission_doc, as_of=cutoff_dt, forms=("10-Q", "10-K"), user_agent=user_agent,
                limiter=limiter, policy=policy, transport=transport, stream_transport=stream_transport,
            )
            if selected.status != "ok" or selected.row is None or selected.row.period_of_report is None:
                raise ValueError("periodic_selection_unavailable")
            filing = selected.row
            store_verified_periodic_selection(snap_cache, snap.cik, cutoff_dt, selected, source_sha256=submission_sha)
    except Exception:
        return (CompanyFactBundleRef(
            entity_id=f"cik:{snap.cik}", cik=snap.cik, symbol=sym_u, company_name=snap.company_name or sym_u,
            accession="unavailable", form_type="n/a", period_end_date=(as_of_date or cutoff_dt.date()).isoformat(),
            period_label="unavailable", disclosed_at=as_of_iso, obtained_at=lifecycle_clock.now().isoformat(),
            source_cached_at=_continuous_cache_time(getattr(snap, "cached_at", None) if snap_hit else None),
            historical_reconstruction=is_reconstruction,
            content_sha256=content_hash({"cik": snap.cik, "status": "periodic_selection_unavailable"}),
            valuation_model="corp_fcf_total_return_v1", open_gaps=["periodic_selection_unavailable"],
        ), price_anchor)

    from .research_declaration_evidence import supplement_declared_dividends

    from .research_operating_cash import operating_cash_review

    values = corporate_metrics(snap, cutoff_dt.date(), filing.period_of_report)
    review = operating_cash_review(snap, cutoff_dt.date(), filing.period_of_report)
    values = supplement_declared_dividends(
        values, snap, filing.period_of_report, cutoff_dt,
        account_id=account_id, evidence=hooks.get("dividend_evidence"),
    )
    fcf_ps_str, eps_ps_str, dps_str = values['fcf'], values['eps'], values['dps']
    acc, p_end = filing.accession, filing.period_of_report.isoformat()
    p_lbl = f"TTM {p_end}"
    source_ids = list(dict.fromkeys([
        *(f"sec:{snap.cik}:{a}" for a in [acc, *values['accessions']]),
        *values.get("declaration_source_ids", []), *review.source_ids,
    ]))
    digest = content_hash({
        "cik": snap.cik, "accession": acc, "period": p_lbl,
        "fcf_ps": fcf_ps_str, "eps": eps_ps_str, "dps": dps_str, "rev_yoy": values['revenue_yoy'],
        "op_margin": values['operating_margin'], "sources": source_ids, "metric_provenance": values['metric_provenance'],
        "declaration_gaps": values.get("declaration_gaps", []),
        "declaration_exportable": values.get("declaration_exportable", True),
        "operating_review": review.model_dump(mode="json"),
        "revenue_ttm_history": values.get("revenue_ttm_history", []),
        "revenue_ttm_gaps": values.get("revenue_ttm_gaps", []),
    })
    return (
        CompanyFactBundleRef(
            entity_id=f"cik:{snap.cik}",
            cik=snap.cik,
            symbol=snap.symbol,
            company_name=snap.company_name or sym_u,
            accession=acc,
            form_type=filing.form,
            period_end_date=p_end,
            period_label=p_lbl,
            disclosed_at=filing.accepted_at.isoformat() if filing.accepted_at else filing.filed_at.isoformat(),
            obtained_at=lifecycle_clock.now().isoformat(),
            source_cached_at=_continuous_cache_time(getattr(snap, "cached_at", None) if snap_hit else None),
            historical_reconstruction=is_reconstruction,
            source_ids=source_ids,
            content_sha256=digest,
            valuation_model="corp_fcf_total_return_v1",
            metric_provenance=values['metric_provenance'], operating_review=review,
            operating_metrics=[MetricDatum(name="revenue_ttm_usd", value=row["value"], unit="USD", currency="USD",
                period_label=row["period_end"], definition=f"TTM revenue from SEC {row['tag']}; FY/YTD or four contiguous quarters",
                source_id=f"sec:{snap.cik}:{accession}")
                for row in values.get("revenue_ttm_history", []) for accession in row["accessions"]],
            dividends_per_share_annual_usd=dps_str,
            fcf_per_share_ttm_usd=fcf_ps_str,
            eps_ttm_usd=eps_ps_str,
            revenue_yoy_pct=values['revenue_yoy'],
            operating_margin_pct=values['operating_margin'],
            open_gaps=[name for name, value in (("fcf_per_share_ttm_unavailable", fcf_ps_str),
                       ("eps_ttm_unavailable", eps_ps_str), ("dividends_per_share_annual_unavailable", dps_str)) if value is None]
                       + values.get("declaration_gaps", []) + values.get("revenue_ttm_gaps", []),
            counter_evidence=[],
            exportable=values.get("declaration_exportable", True),
        ),
        price_anchor,
    )


def _emit_continuous_inbox_item(
    account_id: str,
    topic_id: str,
    parent: ContinuousResearchSnapshot,
    updated_snap: ContinuousResearchSnapshot,
    *,
    canonical_event_key: str | None = None,
    confirmed_ledger: ThesisLedger | None = None,
    force_emit_reason: str | None = None,
    event_symbol: str | None = None,
    delivery_counts: dict[str, int] | None = None,
) -> str | None:
    diff = updated_snap.update_diff
    if diff is None or updated_snap.is_simulated:
        return None
    # Only evidence that changes a decision input, available coverage, or a
    # confirmed premise merits an interruption. Other disclosures remain in history.
    goal = updated_snap.task.goal if updated_snap.task else goal_for(updated_snap.question)
    relevant = {"Annual DPS", "FCF/Share TTM", "CET1 Ratio", "CET1 Buffer"}
    if goal == "valuation":
        relevant |= {"Reported TBVPS", "ROTCE", "EPS TTM", "Revenue YoY"}
    if updated_snap.task:
        requested = updated_snap.task.requested_metrics
        labels = {"revenue_ttm_usd": "Revenue TTM", "revenue_yoy_pct": "Revenue YoY",
                  "operating_margin_pct": "Operating Margin", "roic_pct": "ROIC",
                  "fcf_per_share_ttm_usd": "FCF/Share TTM", "eps_ttm_usd": "EPS TTM"}
        relevant.update(labels[key] for key in requested if key in labels)
        if goal == "facts" and requested:
            relevant = {labels[key] for key in requested if key in labels}
    changed_inputs = [m.symbol for m in diff.metric_changes
                      if (goal == "facts" and not (updated_snap.task and updated_snap.task.requested_metrics))
                      or m.metric_name in relevant]
    reviews = {j.symbol for j in updated_snap.judgments if j.review_required}
    scope_changed = diff.comparison_scope_changed or diff.comparison_became_available
    if updated_snap.trigger_kind == "candidate_added" or not (
        changed_inputs or reviews or diff.ranking_changed or scope_changed or updated_snap.pending_proposals or force_emit_reason
    ):
        return None
    old_candidates = {c.symbol.upper(): c for c in parent.candidates}
    disclosure_symbols = [c.symbol for c in updated_snap.candidates if c.symbol.upper() not in old_candidates or (
        c.fact_bundle.accession != old_candidates[c.symbol.upper()].fact_bundle.accession
        or c.fact_bundle.content_sha256 != old_candidates[c.symbol.upper()].fact_bundle.content_sha256
    )]
    # One version can contain independent filings. Keep one addressable
    # thread per filing, even when both were found in a single check.
    proposal_symbols = {p.symbol for p in updated_snap.pending_proposals}
    disclosure_symbols.extend(j.symbol for j in updated_snap.judgments
                              if j.change_kind in {"counter_evidence", "correction", "evidence_gap", "metric_change"}
                              and j.symbol not in disclosure_symbols)
    material_symbols = set(changed_inputs) | proposal_symbols | reviews
    filings = sorted(set(disclosure_symbols) & material_symbols)
    if event_symbol is None and len(filings) > 1:
        ids = [_emit_continuous_inbox_item(
            account_id, topic_id, parent, updated_snap, event_symbol=symbol,
            confirmed_ledger=confirmed_ledger, delivery_counts=delivery_counts,
            force_emit_reason=force_emit_reason) for symbol in filings]
        return next((item for item in ids if item), None)
    driver = getattr(diff, "primary_driver_symbol", None) if diff.ranking_changed else None
    # Preserve the issuer of a filing. A quote completing a comparison, in
    # contrast, need not be the security that drove its change.
    primary_sym = ((event_symbol if event_symbol in disclosure_symbols else None)
                   or next(iter(filings), None) or driver or event_symbol
                   or next(iter(sorted(material_symbols)), None) or next(iter(disclosure_symbols), None)
                   or next(iter(diff.affected_symbols), updated_snap.candidates[0].symbol))
    cand = next((c for c in updated_snap.candidates if c.symbol == primary_sym), updated_snap.candidates[0])
    is_price_event = cand.symbol not in disclosure_symbols
    price = cand.reference_price if is_price_event else None
    price_date = (price.published_at or price.session_close_at or price.price_date) if price else None
    if not is_price_event:
        thread_key = f"sec:{cand.fact_bundle.accession}"
    else:
        session = price.price_date if price else updated_snap.as_of[:10]
        thread_key = f"continuous_price:{cand.symbol}:{session}:{price.split_basis if price else 'unknown'}"
    related_symbols = ({cand.symbol} if len(filings) > 1 else material_symbols | {cand.symbol})
    if diff.ranking_changed:
        related_symbols.update(diff.old_ranking)
        related_symbols.update(diff.new_ranking)
    reasons = _tracking_reasons_for_topic(account_id, updated_snap) if diff.ranking_changed or is_price_event else {}
    comparison = scenario_comparison(updated_snap, reasons)
    related_judgments = [j for j in updated_snap.judgments if j.symbol in related_symbols
                         and (len(filings) <= 1 or j.symbol == cand.symbol)]
    details = diff.model_dump(mode="json")
    details["judgments"] = [j.model_dump(mode="json") for j in related_judgments]
    if comparison:
        details["scenario_comparison"] = comparison
    summary_base = diff.explanation or "Incremental research update recorded."
    if diff.primary_driver_symbol:
        row = next((e for e in diff.cumulative_decompositions if e.symbol == diff.primary_driver_symbol), None)
        if row and not row.unresolved_reason:
            summary_base = (f"与上次完整比较相比，{row.symbol} 的经营、假设和价格分别贡献 "
                            f"{row.fundamental_effect_pp or '待核实'}、{row.assumption_effect_pp or '待核实'}、"
                            f"{row.price_effect_pp or '待核实'} 个百分点。" + summary_base)
    reason = next((j.reason for j in related_judgments if j.symbol == cand.symbol), "")
    summary_text = reason + (f"{force_emit_reason}. {summary_base}" if force_emit_reason else summary_base)
    # An alert opens its own version, which can predate a peer's quote refresh
    # within the same sweep. Keep that distinction visible in the inbox.
    quote_dates = {c.reference_price.price_date for c in updated_snap.candidates
                   if c.reference_price and c.reference_price.price_usd and not c.reference_price.is_simulated}
    if goal == "valuation" and len(quote_dates) > 1:
        summary_text = "此版本各公司报价日期不同，同日比较请查看主题最新版本。" + summary_text
    ordering = " > ".join(" = ".join(group) for group in updated_snap.ranking_groups)
    if any(j.symbol == cand.symbol and j.change_kind == "counter_evidence" for j in related_judgments):
        headline = f"[{cand.symbol}] 反证变化，请复核原判断"
    elif goal != "valuation":
        headline = f"[{cand.symbol}] 研究依据发生变化"
    elif updated_snap.comparison_status == "not_applicable":
        headline = f"[{cand.symbol}] 研究依据发生变化"
    elif updated_snap.comparison_status == "partial":
        headline = f"[{cand.symbol}] 仅部分公司可比，全组排序待核实"
    elif updated_snap.comparison_status == "pending":
        headline = f"[{cand.symbol}] {'报价' if is_price_event else '披露'}更新，暂不能比较相对优劣"
    elif scope_changed:
        label = "已可比较" if diff.comparison_became_available else "比较范围或口径已变化"
        headline = f"[{cand.symbol}] {label} · {ordering}"
    elif diff.ranking_changed:
        headline = f"[{driver or cand.symbol}] 情景排序变化 · {ordering}"
    elif is_price_event:
        headline = f"[{cand.symbol}] 报价更新，请复核相关判断"
    else:
        headline = f"[{cand.symbol}] {cand.fact_bundle.period_label} 披露更新"
    inbox_item = ChangeInboxItem(
        account_id=account_id,
        topic_id=topic_id,
        cik=cand.cik,
        symbol=cand.symbol,
        company_name=cand.company_name,
        source_channel="peer_relative" if is_price_event else "earnings_delta",
        event_thread_key=thread_key,
        accession=None if is_price_event else cand.fact_bundle.accession,
        headline=headline,
        summary=summary_text[:1500],
        impact_level="high" if (any(len(filings) <= 1 or p.symbol == cand.symbol for p in updated_snap.pending_proposals)
            or force_emit_reason) else "medium",
        direction="mixed" if diff.ranking_changed else "neutral",
        affected_pillars=["valuation"] if is_price_event else (["cash_quality"] if goal == "dividend_safety" else ["profitability"]),
        related_symbols=sorted(related_symbols),
        linked_claim_ids=sorted({cid for j in related_judgments for cid in j.affected_claim_ids} |
                                {p.target_claim_id for p in updated_snap.pending_proposals
                                 if len(filings) <= 1 or p.symbol == cand.symbol}),
        scorecard_diff=details,
        disclosed_at=price_date if is_price_event else cand.fact_bundle.disclosed_at,
        report_date=None if is_price_event else cand.fact_bundle.period_end_date,
        fiscal_period_key=None if is_price_event else cand.fact_bundle.period_label,
        has_confirmed_ledger=confirmed_ledger is not None,
        snapshot_id=updated_snap.snapshot_id,
        parent_snapshot_id=parent.snapshot_id,
    )
    persisted_item, is_new, modified = upsert_inbox_item_with_status(inbox_item, _account_inbox_items(account_id))
    if modified:
        CHANGE_INBOX_ITEMS.put(persisted_item.inbox_item_id, persisted_item)
    if delivery_counts is not None:
        key = "created" if is_new else "revised" if modified else "duplicate"
        delivery_counts[key] = delivery_counts.get(key, 0) + 1
    return persisted_item.inbox_item_id


def _refresh_core_research(
    account_id: str, subscriptions: Sequence[FilingWatchSubscription], hooks: Mapping[str, Any],
    *, as_of_date: date | None = None, cache_only: bool = False,
) -> dict[str, int]:
    """Deliver core disclosures and quotes before optional, slower event analysis."""
    counts: dict[str, int] = {}
    for sub in subscriptions:
        if not sub.enabled:
            continue
        try:
            _refresh_continuous_topics_for_subscription(
                account_id, sub, new_accessions=[], as_of_date=as_of_date,
                cache_only=cache_only, hook_dict=hooks, delivery_counts=counts,
            )
        except Exception as exc:
            counts["failed"] = counts.get("failed", 0) + 1
            logging.getLogger(__name__).warning("radar_core_refresh_failed sub=%s kind=%s",
                                                sub.subscription_id, type(exc).__name__)
    return counts


def _refresh_continuous_topics_for_subscription(
    account_id: str,
    sub: FilingWatchSubscription,
    *,
    new_accessions: Sequence[str],
    as_of_date: date | None = None,
    cache_only: bool = False,
    hook_dict: Mapping[str, Any] | None = None,
    delivery_counts: dict[str, int] | None = None,
) -> list[str]:
    """Fan out one issuer refresh to independent topics within this account and instant."""
    if sub.account_id != account_id or not sub.enabled or sub.manually_disabled:
        return []
    counts = delivery_counts if delivery_counts is not None else {}
    # Re-check even without a new accession: prices and same-accession corrections can change.
    now_dt = lifecycle_clock.now()
    as_of_iso = now_dt.isoformat()
    sub_topics = set(sub.topic_ids or [])
    if sub.topic_id:
        sub_topics.add(sub.topic_id)
    from .research_radar_due import current_topic_snapshot
    by_topic = {tid: current_topic_snapshot(CONTINUOUS_RESEARCH_SNAPSHOTS, account_id, tid) for tid in sub_topics}

    created_inbox_ids: list[str] = []
    eligible = []
    for tid, parent in by_topic.items():
        if parent is None:
            continue
        sym_match = next(
            (c.symbol for c in parent.candidates if c.cik == sub.cik or (sub.symbol and c.symbol.upper() == sub.symbol.upper())),
            None,
        )
        if sym_match is None:
            continue

        if not _continuous_fetch_allowed(parent):
            continue
        needs_price = not parent.task or parent.task.goal == "valuation"
        offline = cache_only or bool(parent.task and parent.task.cache_only)
        eligible.append((tid, parent, sym_match, needs_price, offline))

    # Fetch for the union of needs, but never share online results with a cache-only mandate.
    fetched: dict[tuple[str, bool], tuple[CompanyFactBundleRef | None, ReferencePriceAnchor | None]] = {}
    for tid, parent, sym_match, needs_price, offline in sorted(eligible, key=lambda row: (not row[4], not row[3])):
        # A stale subscription link cannot authorize a fetch. Match the publication guard.
        check_meta = CONTINUOUS_RESEARCH_EVENTS.get(_topic_check_key(account_id, tid)) or {}
        if check_meta.get("tracking_status", parent.tracking_status) != "tracked":
            continue
        key = (sym_match, offline)
        if key not in fetched:
            counts["candidate_fetches"] = counts.get("candidate_fetches", 0) + 1
            try:
                lease_guard = (hook_dict or {}).get("radar_guard")
                if callable(lease_guard):
                    lease_guard(lambda: None)
                fetched[key] = _fetch_continuous_candidate_inputs(
                    account_id, sym_match, as_of_date=as_of_date or now_dt.date(), as_of_iso=as_of_iso,
                    cache_only=offline, hook_dict=hook_dict, refresh_disclosure=True,
                    **({} if needs_price else {"needs_price": False}),
                )
            except Exception:
                fetched[key] = (None, None)
        else:
            counts["candidate_reuses"] = counts.get("candidate_reuses", 0) + 1
        new_bundle, quote = fetched[key]
        new_price = quote if needs_price else None
        # A background refresh cannot turn a manually supplied quote into a real
        # research version (or create an unsolicited simulated version).
        if _continuous_hypothetical_price(new_price):
            new_price = None
        unavailable = new_bundle is None or _continuous_bundle_unavailable(new_bundle)
        observations = _source_checks(sym_match, as_of_iso, unavailable, new_price, failed=new_bundle is None,
                                      needs_price=needs_price, bundle=new_bundle if not parent.task or parent.task.goal != "facts" else None)
        error = f"Disclosure refresh failed for {sym_match}; prior disclosure retained." if unavailable else None
        old_cand = next(c for c in parent.candidates if c.symbol == sym_match)
        bundle_changed = not unavailable and new_bundle is not None and (
            new_bundle.material() != old_cand.fact_bundle.material()
        )
        ev_key = f"sec:{new_bundle.accession}" if bundle_changed and new_bundle else None
        try:
            def publish() -> ContinuousUpdateResponse:
                return _publish_continuous_update(
                account_id, tid, as_of=as_of_iso,
                trigger_kind="filing_update" if bundle_changed else "price_update",
                canonical_event_key=ev_key,
                updated_bundles={sym_match: new_bundle} if not unavailable and new_bundle else None,
                updated_prices={sym_match: new_price} if new_price is not None else None,
                check_error=error, event_symbol=sym_match, require_tracking=True,
                observations=observations, delivery_counts=counts,
                trusted_signal_inputs=((hook_dict or {}).get("continuous_signal_inputs") or {}).get((account_id, tid, sym_match)),
                )
            guard = (hook_dict or {}).get("radar_guard")
            result = guard(publish) if callable(guard) else publish()
        except Exception as exc:
            # Delivery is atomic per topic. An interrupted publication must not
            # discard another topic's update from the same issuer.
            counts["failed"] = counts.get("failed", 0) + 1
            logging.getLogger(__name__).warning("radar_topic_publish_failed topic=%s kind=%s",
                                                tid, type(exc).__name__)
            continue
        if result.inbox_item_id:
            created_inbox_ids.append(result.inbox_item_id)
    return created_inbox_ids


@app.post(
    "/v2/research/continuous/launch",
    response_model=ContinuousLaunchResponse,
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
)
def launch_continuous_research_endpoint(
    request: ContinuousLaunchRequest,
    http_request: Request,
) -> ContinuousLaunchResponse:
    account = _authenticated_account(http_request.headers.get("Authorization"))
    account_id = account.account_id
    symbols = list(dict.fromkeys(s.strip().upper() for s in request.symbols))
    if not symbols or any(not re.fullmatch(r"[A-Z][A-Z0-9]{0,5}(?:[.-][A-Z])?", s) for s in symbols):
        raise ApiProblem(422, "invalid_request", "请选择 1 至 6 个有效的美股代码。")
    if request.currency.upper() != "USD":
        raise ApiProblem(422, "invalid_request", "当前持续研究只支持美元口径。")
    now = lifecycle_clock.now()
    topic = None
    parent = None
    if request.topic_id:
        try:
            topic = research_topics.get(account_id, request.topic_id)
        except TopicNotFound as error:
            raise ApiProblem(404, "not_found", "Research topic not found.") from error
        if _topic_continuous_snapshots(account_id, topic.topic_id):
            parent = _resolve_parent_continuous_snapshot(account_id, topic.topic_id, None)
            if parent.is_simulated:
                raise ApiProblem(409, "lifecycle_conflict", "请先创建真实研究版本。")
            if request.model_fields_set - {"topic_id", "symbols", "manual_prices", "cache_only"}:
                raise ApiProblem(422, "invalid_request", "追加候选沿用原主题的研究问题、截止时间、来源和预算。")
            existing = {c.symbol for c in parent.candidates}
            symbols = [s for s in symbols if s not in existing]
            if not symbols:
                return ContinuousLaunchResponse(topic=_visible_topic(topic), snapshot=parent)
            if len(existing) + len(symbols) > 6:
                raise ApiProblem(422, "invalid_request", "同一主题最多跟踪六家公司，请选择要追加的候选。")

    if parent:
        as_of_iso = parent.as_of
        task = parent.task or ContinuousTask(question=parent.question, symbols=[c.symbol for c in parent.candidates],
            goal=goal_for(parent.question), as_of=parent.as_of, horizon_months=parent.horizon_months, currency=parent.currency)
        if task.stop_reason:
            raise ApiProblem(409, "lifecycle_conflict", task.stop_reason)
    else:
        try:
            cutoff = datetime.fromisoformat(request.as_of.replace("Z", "+00:00")) if request.as_of else now
            if cutoff.tzinfo is None:
                cutoff = cutoff.replace(tzinfo=timezone.utc)
        except ValueError as error:
            raise ApiProblem(422, "invalid_request", "Invalid as_of ISO timestamp.") from error
        as_of_iso = cutoff.isoformat()
        question = (request.question or (topic.request.question if topic else "")).strip() or (
            f"研究 {'、'.join(symbols)} 未来 {request.horizon_months} 个月的投资价值")
        controls = request.controls
        source_ids = list(dict.fromkeys([*(topic.request.source_ids if topic else []), *request.source_ids]))
        selected = controls.selected_source_ids
        if selected is not None and (not set(selected).issubset(source_ids) or len(selected) != len(set(selected))):
            raise ApiProblem(422, "invalid_request", "只能选择已添加且不重复的资料。")
        allowed = source_ids if selected is None else selected
        try:
            sources = {sid: research_sources.get(account_id, sid) for sid in source_ids}
        except SourceNotFound as error:
            raise ApiProblem(404, "not_found", "Research source not found.") from error
        plan = question_plan(question)
        goals, lookback, horizons = plan["goals"], plan["lookback_months"], plan["forward_months"]
        goal = goals[0]
        duration = request.horizon_months
        if not request.range_confirmed:
            if len(horizons) > 1 or (horizons and "horizon_months" in request.model_fields_set and duration not in horizons):
                raise ApiProblem(422, "invalid_request", "问题中的持有期不一致，请明确本次比较期限。")
            duration = next(iter(horizons), duration)
            if not 1 <= duration <= 120:
                raise ApiProblem(422, "invalid_request", "持有期须为 1 至 120 个月。")
            if missing_comparison_target(question, symbols):
                raise ApiProblem(422, "invalid_request", "仅识别到一家公司，请补充比较对象或确认单家公司。")
            missing = set(named_symbols(question)) - set(symbols)
            if missing:
                raise ApiProblem(422, "invalid_request", "请核对问题中的公司及证券代码，未选中 " + "、".join(sorted(missing)))
        auto_track = request.auto_track if "auto_track" in request.model_fields_set else plan["tracking_requested"]
        task = ContinuousTask(question=question, symbols=symbols, goal=goal, goals=goals,
            lookback_months=lookback, requested_metrics=plan["requested_metrics"], horizon_months=duration,
            scope=request.scope, as_of=as_of_iso, currency="USD", controls=controls, cache_only=request.cache_only,
            tracking_requested=auto_track,
            source_ids=allowed, attachments=[inspect_attachment(sources[sid], symbols, cutoff, goal) for sid in allowed],
            evidence_required=list(dict.fromkeys(item for g in goals for item in evidence_for(g))), requested_symbols=[] if controls.restriction() else symbols,
            stop_reason=controls.restriction())
    as_of_date = date.fromisoformat(as_of_iso[:10])
    needs_price = task.goal == "valuation"
    inputs = []
    observations = []
    for symbol in symbols:
        failed = False
        if task.stop_reason:
            bundle, price = _unavailable_continuous_bundle(symbol, as_of_iso), None
        else:
            try:
                bundle, price = _fetch_continuous_candidate_inputs(
                    account_id, symbol, as_of_date=as_of_date, as_of_iso=as_of_iso, manual_prices=request.manual_prices,
                    cache_only=task.cache_only or request.cache_only, **({} if needs_price else {"needs_price": False}))
            except Exception:
                logging.getLogger(__name__).warning("continuous_candidate_fetch_failed symbol=%s", symbol)
                failed = True
                bundle, price = _unavailable_continuous_bundle(symbol, as_of_iso), None
        if (parent or request.as_of) and _continuous_input_time(as_of_iso, cutoff=True) < now:
            bundle = bundle.model_copy(update={"historical_reconstruction": True})
        inputs.append((bundle, price if needs_price else None))
        observations.extend(_source_checks(symbol, now.isoformat(), _continuous_bundle_unavailable(bundle), price,
            failed=failed, blocked=bool(task.stop_reason), needs_price=needs_price,
            bundle=bundle if task.goal != "facts" else None))
    if topic is None:
        topic = research_topics.create(account_id, ResearchInput(question=task.question, scope=task.scope,
            source_ids=task.source_ids, as_of=cutoff if request.as_of else None))
    hypothetical = {b.symbol: p for b, p in inputs if _continuous_hypothetical_price(p)}
    real_inputs = [(b, None if _continuous_hypothetical_price(p) else p) for b, p in inputs]
    if hypothetical:
        observations = [row for row in observations if not (row.get("kind") == "price" and row.get("symbol") in hypothetical)]
    if parent:
        snap = _publish_continuous_update(account_id, topic.topic_id, parent_snapshot_id=parent.snapshot_id,
            as_of=as_of_iso, trigger_kind="candidate_added", observations=observations,
            updated_bundles={b.symbol: b for b, _ in real_inputs}, updated_prices={b.symbol: p for b, p in real_inputs if p}).snapshot
    else:
        snap = build_initial_continuous_snapshot(topic_id=topic.topic_id, account_id=account_id, question=task.question,
            task=task, as_of=as_of_iso, candidates=real_inputs, horizon_months=task.horizon_months, currency=task.currency,
            tracking_status="tracked" if task.tracking_requested and not task.stop_reason else "untracked")
        snap = _publish_initial_continuous_snapshot(snap, note=f"Continuous launch T0 snapshot {snap.snapshot_id}",
            observations=observations)
    if hypothetical:
        snap = _publish_continuous_update(account_id, topic.topic_id, parent_snapshot_id=snap.snapshot_id,
            as_of=as_of_iso, trigger_kind="price_control_sim",
            updated_prices=_continuous_simulated_prices(hypothetical), simulated=True).snapshot

    def sync_tracking() -> None:
        # A concurrent stop always wins over the result of a slow fetch.
        meta = CONTINUOUS_RESEARCH_EVENTS.get(_topic_check_key(account_id, topic.topic_id)) or {}
        if not parent and task.tracking_requested and task.stop_reason and "tracking_requested" not in meta:
            meta = {**meta, "tracking_requested": True, "tracking_requirement": {"enabled": True,
                "lookback_days": 30, "check_interval_minutes": 360, "effective_at": lifecycle_clock.now().isoformat()}}
            CONTINUOUS_RESEARCH_EVENTS.put(_topic_check_key(account_id, topic.topic_id), meta)
        if meta.get("tracking_status") != "tracked":
            return
        requirement = meta.get("tracking_requirement") or {"enabled": True, "lookback_days": 30,
            "check_interval_minutes": 360, "effective_at": lifecycle_clock.now().isoformat()}
        if not meta.get("tracking_requirement"):
            CONTINUOUS_RESEARCH_EVENTS.put(_topic_check_key(account_id, topic.topic_id), {**meta, "tracking_requirement": requirement})
        subs = {s.cik: s for s in _account_subscriptions(account_id)}
        for cand in snap.candidates:
            if cand.cik == "0000000000":
                continue
            sub = subs.get(cand.cik) or FilingWatchSubscription(account_id=account_id, cik=cand.cik,
                symbol=cand.symbol, company_name=cand.company_name, enabled=False, watched_channels=["v1_events", "earnings_delta"])
            sub = update_tracking_reasons(sub, topic_id=topic.topic_id, topic_enabled=True,
                lookback_days=requirement["lookback_days"], check_interval_minutes=requirement["check_interval_minutes"])
            WATCH_SUBSCRIPTIONS.put(sub.subscription_id, sub)

    if parent or task.tracking_requested:
        CONTINUOUS_RESEARCH_EVENTS.with_advisory_lock(f"tracking:{account_id}", sync_tracking)
    return ContinuousLaunchResponse(topic=_visible_topic(research_topics.get(account_id, topic.topic_id)), snapshot=snap)


@app.post(
    "/v2/research/topics/{topic_id}/continuous/check-now",
    response_model=ContinuousUpdateResponse,
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
)
def check_continuous_now_endpoint(
    topic_id: str,
    http_request: Request,
    request: ContinuousCheckNowRequest = Body(default_factory=ContinuousCheckNowRequest),
) -> ContinuousUpdateResponse:
    account = _authenticated_account(http_request.headers.get("Authorization"))
    try:
        research_topics.get(account.account_id, topic_id)
    except TopicNotFound as error:
        raise ApiProblem(404, "not_found", "Research topic not found.") from error
    parent = _resolve_parent_continuous_snapshot(account.account_id, topic_id, None)

    now_dt = lifecycle_clock.now()
    as_of_dt: datetime | None = None
    if request.as_of:
        try:
            as_of_dt = datetime.fromisoformat(request.as_of.replace("Z", "+00:00"))
        except ValueError as error:
            raise ApiProblem(422, "invalid_request", "Invalid as_of ISO timestamp.") from error
    as_of_iso = as_of_dt.isoformat() if as_of_dt is not None else now_dt.isoformat()
    as_of_date = as_of_dt.date() if as_of_dt is not None else None

    if not _continuous_fetch_allowed(parent):
        raise ApiProblem(409, "lifecycle_conflict", parent.task.stop_reason or "自动取数已关闭。")
    needs_price = not parent.task or parent.task.goal == "valuation"
    updated_bundles: dict[str, CompanyFactBundleRef] = {}
    updated_prices: dict[str, ReferencePriceAnchor] = {}
    observations = []
    any_bundle_changed = False
    failed_symbols: list[str] = []
    for cand in parent.candidates:
        try:
            new_b, new_p = _fetch_continuous_candidate_inputs(
                account.account_id,
                cand.symbol,
                as_of_date=as_of_date,
                as_of_iso=as_of_iso,
                manual_prices=request.manual_prices,
                cache_only=request.cache_only or bool(parent.task and parent.task.cache_only),
                refresh_disclosure=True, **({} if needs_price else {"needs_price": False}),
            )
            if request.as_of and _continuous_input_time(as_of_iso, cutoff=True) < now_dt:
                new_b = new_b.model_copy(update={"historical_reconstruction": True})
            observations.extend(_source_checks(cand.symbol, now_dt.isoformat(), _continuous_bundle_unavailable(new_b), new_p,
                needs_price=needs_price, bundle=new_b if not parent.task or parent.task.goal != "facts" else None))
            if _continuous_bundle_unavailable(new_b):
                failed_symbols.append(cand.symbol)
            else:
                if (
                    new_b.material() != cand.fact_bundle.material()
                ):
                    updated_bundles[cand.symbol] = new_b
                    any_bundle_changed = True
            if new_p is not None:
                updated_prices[cand.symbol] = new_p
        except Exception:
            failed_symbols.append(cand.symbol)
            observations.extend(_source_checks(cand.symbol, now_dt.isoformat(), True, None, failed=True, needs_price=needs_price))

    # If all quotes failed, keep the dated prior judgment. Partial coverage
    # requires explicit missing anchors so the prior price cannot enter today's comparison.
    if needs_price and (any(p.price_usd for p in updated_prices.values()) or any_bundle_changed):
        for cand in parent.candidates:
            if cand.symbol not in updated_prices:
                updated_prices[cand.symbol] = ReferencePriceAnchor(
                    symbol=cand.symbol, provider="market", status="missing_close",
                    price_date=cand.reference_price.price_date if cand.reference_price else None)
    else:
        updated_prices.clear()

    error = f"Disclosure refresh failed for {', '.join(failed_symbols)}; prior disclosures retained." if failed_symbols else None
    result = _publish_continuous_update(
        account.account_id, topic_id, as_of=as_of_iso,
        trigger_kind="filing_update" if any_bundle_changed else "price_update",
        updated_bundles=updated_bundles or None, updated_prices=updated_prices or None,
        check_error=error, observations=observations,
    )
    _sync_recovered_tracking(account.account_id, result.snapshot)
    return result


class ContinuousNewsCheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: str = Field(min_length=1, max_length=120)
    symbol: str = Field(min_length=1, max_length=24)
    original_source_id: str | None = Field(default=None, max_length=120)


class ContinuousNewsCheckResponse(BaseModel):
    status: Literal["lead_only", "verified", "duplicate", "corrected"]
    reason: str
    source_id: str
    original_source_id: str | None = None
    snapshot: ContinuousResearchSnapshot | None = None


def _cached_news_sec_acceptance(cik: str, accession: str, period: str, as_of: datetime) -> datetime | None:
    """Use only a previously verified SEC submissions receipt; never fetch here."""
    from .fin_data.adapters.sec_periodic import _periodic_evidence_key
    stored = PEER_COMPANY_SNAPSHOTS.get(_periodic_evidence_key(cik))
    if not isinstance(stored, Mapping) or stored.get("schema") != "sec-periodic-coverage-v1":
        return None
    matches = []
    for receipt in stored.get("receipts", []):
        if not isinstance(receipt, Mapping) or receipt.get("schema") != "sec-periodic-selection-v1" or receipt.get("status") != "ok":
            continue
        if (receipt.get("cik") != cik10(cik) or receipt.get("accession") != accession
                or receipt.get("period_of_report") != period
                or not re.fullmatch(r"[0-9a-f]{64}", str(receipt.get("source_sha256") or ""))
                or receipt.get("form") not in ("10-Q", "10-K", "10-Q/A", "10-K/A")
                or receipt.get("source") != f"https://data.sec.gov/submissions/CIK{cik10(cik)}.json"):
            continue
        try:
            accepted = datetime.fromisoformat(receipt["accepted_at"])
            coverage = datetime.fromisoformat(receipt["cutoff"])
            filed = date.fromisoformat(receipt["filed_at"])
            if (accepted.utcoffset() is not None and coverage.utcoffset() is not None
                    and filed <= accepted.date() and accepted <= coverage <= as_of):
                matches.append(accepted)
        except (KeyError, TypeError, ValueError):
            continue
    return matches[0] if matches and all(value == matches[0] for value in matches) else None


@app.post("/v2/research/topics/{topic_id}/continuous/news-check",
    response_model=ContinuousNewsCheckResponse, response_model_exclude_none=True, responses=ERROR_RESPONSES)
def check_continuous_news(topic_id: str, request: ContinuousNewsCheckRequest,
                          http_request: Request) -> ContinuousNewsCheckResponse:
    from .research_continuous_news import corroborate_news, match_news_evidence
    account = _authenticated_account(http_request.headers.get("Authorization"))
    def check() -> ContinuousNewsCheckResponse:
        try:
            topic = research_topics.get(account.account_id, topic_id)
        except TopicNotFound as error:
            raise ApiProblem(404, "not_found", "Research topic not found.") from error
        parent = _resolve_parent_continuous_snapshot(account.account_id, topic_id, None)
        task = getattr(parent, "task", None)
        if task is None:
            allowed = set(topic.versions[-1].source_ids if topic.versions else topic.request.source_ids)
        else:
            allowed = set(task.source_ids) | set(topic.versions[-1].source_ids)
            selected = task.controls.selected_source_ids
            if selected is not None:
                allowed &= set(selected)
        ids = [request.source_id, *([request.original_source_id] if request.original_source_id else [])]
        if any(sid not in allowed for sid in ids):
            raise ApiProblem(403, "invalid_request", "The source is not authorized for this research task.")
        try:
            lead = research_sources.get(account.account_id, request.source_id)
            original = research_sources.get(account.account_id, request.original_source_id) if request.original_source_id else None
        except SourceNotFound as error:
            raise ApiProblem(404, "not_found", "Research source not found.") from error
        symbol = request.symbol.strip().upper()
        candidate = next((c for c in parent.candidates if c.symbol.upper() == symbol), None)
        if candidate is None:
            raise ApiProblem(422, "invalid_request", "The company is not in this topic.")
        def response(status: Literal["lead_only", "verified", "duplicate", "corrected"], reason: str,
                     snapshot: ContinuousResearchSnapshot | None = None) -> ContinuousNewsCheckResponse:
            return ContinuousNewsCheckResponse(status=status, reason=reason, source_id=request.source_id,
                original_source_id=request.original_source_id, snapshot=snapshot)
        if any(not src.permissions.display or src.is_simulated for src in (lead, original) if src):
            return response("lead_only", "来源无展示权限或属于模拟资料。")
        now = lifecycle_clock.now()
        if any(instant and instant > now for instant in (lead.obtained_at, lead.published_at, lead.revised_at)):
            return response("lead_only", "新闻时点尚未到达。")
        if original is not None and original.obtained_at > now:
            return response("lead_only", "The disclosure was not yet obtained.")
        matches, reason = match_news_evidence(lead, original, candidate)
        if not matches or original is None:
            return response("lead_only", reason)
        accession_raw = urlsplit(str(original.url)).path.split("/")[-2]
        accession = f"{accession_raw[:10]}-{accession_raw[10:12]}-{accession_raw[12:]}"
        accepted_at = _cached_news_sec_acceptance(candidate.cik, accession, candidate.fact_bundle.period_end_date, now)
        if accepted_at is None or accepted_at > original.obtained_at:
            return response("lead_only", "SEC acceptance time and reporting period have not been verified before retrieval.")
        # The same original disclosure may be reprinted under another headline or
        # source ID. Search all real topic versions before considering a rewrite.
        for snapshot in _topic_continuous_snapshots(account.account_id, topic_id):
            if snapshot.is_simulated:
                continue
            if any(c.symbol.upper() == symbol and c.fact_bundle.accession == accession
                   and c.fact_bundle.content_sha256 == original.content_sha256 for c in snapshot.candidates):
                return response("duplicate", "This disclosure has already been incorporated.", parent)
        bundle, reason = corroborate_news(lead, original, candidate, verified_published_at=accepted_at)
        if bundle is None:
            return response("lead_only", reason)
        corrected = candidate.fact_bundle.accession == bundle.accession and candidate.fact_bundle.content_sha256 != bundle.content_sha256
        result = _publish_continuous_update(account.account_id, topic_id, as_of=now.isoformat(),
            trigger_kind="news_check", canonical_event_key=f"sec:{bundle.accession}",
            updated_bundles={symbol: bundle}, event_symbol=symbol)
        if result.deduplicated:
            return response("duplicate", "This disclosure has already been incorporated.",
                _resolve_parent_continuous_snapshot(account.account_id, topic_id, None))
        if result.snapshot.snapshot_id == parent.snapshot_id:
            return response("lead_only", "The disclosure did not change the current verified facts.", result.snapshot)
        return response("corrected" if corrected else "verified", reason, result.snapshot)

    return CONTINUOUS_RESEARCH_EVENTS.with_advisory_lock(f"continuous:{account.account_id}:{topic_id}", check)


def _resolve_symbol_identity_for_portfolio(
    symbol_or_cik: str,
    *,
    cache_only: bool = True,
) -> tuple[str | None, str | None]:
    raw = symbol_or_cik.strip()
    if not raw:
        return None, None
    if raw.isdigit():
        c = cik10(raw)
        cached_snap = PEER_COMPANY_SNAPSHOTS.get(f"snap:{c}")
        if isinstance(cached_snap, Mapping):
            nm = cached_snap.get("company_name")
            return c, str(nm) if nm else None
        return c, None
    sym_u = raw.upper()
    sym_map = PEER_COMPANY_SNAPSHOTS.get(f"sym:{sym_u}")
    if isinstance(sym_map, Mapping) and sym_map.get("cik"):
        c = cik10(str(sym_map["cik"]))
        cached_snap = PEER_COMPANY_SNAPSHOTS.get(f"snap:{c}")
        nm = cached_snap.get("company_name") if isinstance(cached_snap, Mapping) else None
        return c, str(nm) if nm else sym_u
    if cache_only:
        return None, sym_u
    try:
        ua = os.getenv("FORESIGHTNINE_SEC_USER_AGENT") or os.getenv("SEC_EDGAR_USER_AGENT") or "ForesightNine/1.0 research@foresightnine.local"
        c, title = resolve_ticker_to_cik(sym_u, user_agent=ua, limiter=SecPacingLimiter.from_env(), policy=load_fin_data_policy())
        PEER_COMPANY_SNAPSHOTS.put(f"sym:{sym_u}", {"symbol": sym_u, "cik": c, "title": title})
        return c, title
    except Exception:
        return None, sym_u


def _lookup_symbol_by_cik(cik_str: str) -> str | None:
    c = cik10(cik_str)
    snap = PEER_COMPANY_SNAPSHOTS.get(f"snap:{c}")
    if isinstance(snap, Mapping) and snap.get("symbol"):
        return str(snap["symbol"]).upper()
    for k, v in PEER_COMPANY_SNAPSHOTS.items():
        if k.startswith("sym:") and isinstance(v, Mapping) and str(v.get("cik") or "") == c:
            return str(v.get("symbol") or k.split(":", 1)[1]).upper()
    return None


def _project_supply_chain_for_account(
    account_id: str,
    *,
    as_of: datetime | None = None,
    only_signal_id: str | None = None,
) -> list[str]:
    """Project verified or retracted V5 supply-chain readthroughs onto an account's real portfolio and Change Inbox."""
    as_of_dt = as_of or lifecycle_clock.now()
    if as_of_dt.tzinfo is None:
        as_of_dt = as_of_dt.replace(tzinfo=timezone.utc)
    snapshots, meta_by_sec = load_account_portfolio_snapshots(PORTFOLIO_SNAPSHOTS, account_id, "real", metadata_as_of=as_of_dt)
    eligible = [s for s in snapshots if s.recorded_at <= as_of_dt and s.effective_at <= as_of_dt]
    if not eligible:
        return []
    latest_snap = eligible[-1]
    exposure_resp = compute_account_portfolio_exposure(
        account_id=account_id,
        mode="real",
        as_of=as_of_dt,
        portfolio_repo=PORTFOLIO_SNAPSHOTS,
        diag_repo=PORTFOLIO_DIAGNOSTICS,
        readthrough_repo=SUPPLY_CHAIN_READTHROUGHS,
    )
    active_by_fid = {fe.factor_id: fe for fe in exposure_resp.factor_exposures}
    pos_by_issuer: dict[str, list[Any]] = {}
    for pos in latest_snap.positions:
        if pos.issuer_id and pos.weight_pct is not None:
            pos_by_issuer.setdefault(cik10(pos.issuer_id), []).append(pos)

    existing_inbox = _account_inbox_items(account_id)
    created_ids: list[str] = []
    latest_records = _load_latest_readthrough_records(SUPPLY_CHAIN_READTHROUGHS)
    for sig, _rel, ev, meta in latest_records:
        if only_signal_id and sig.signal_id != only_signal_id:
            continue
        obs = ev.observation
        if obs.known_at > as_of_dt or obs.effective_at > as_of_dt:
            continue
        sup_cik = cik10(sig.supplier_cik)
        matched_positions = pos_by_issuer.get(sup_cik, [])
        if not matched_positions:
            continue
        view = readthrough_to_view(sig, meta=meta)
        fe = active_by_fid.get(view.factor_id)
        if fe is not None:
            w_str = fe.weight_pct
            sec_ids = fe.affected_security_ids
        else:
            w_total = sum((p.weight_pct for p in matched_positions if p.weight_pct is not None), Decimal("0"))
            w_str = str(w_total)
            sec_ids = [p.security_id for p in matched_positions]
        theses = [
            str(meta_by_sec[sid]["holding_thesis"])
            for sid in sec_ids
            if meta_by_sec.get(sid, {}).get("holding_thesis")
        ]
        candidate_item = build_supply_chain_inbox_item(
            account_id=account_id,
            readthrough_view=view,
            affected_weight_pct=w_str,
            affected_security_ids=sec_ids,
            affected_holding_theses=theses,
        )
        persisted, is_new, is_mod = upsert_inbox_item_with_status(candidate_item, existing_inbox)
        if is_new:
            existing_inbox.append(persisted)
            CHANGE_INBOX_ITEMS.put(persisted.inbox_item_id, persisted)
            created_ids.append(persisted.inbox_item_id)
        elif is_mod:
            existing_inbox = [persisted if x.inbox_item_id == persisted.inbox_item_id else x for x in existing_inbox]
            CHANGE_INBOX_ITEMS.put(persisted.inbox_item_id, persisted)
            created_ids.append(persisted.inbox_item_id)
    return created_ids


@app.get(
    "/v2/research/portfolio",
    response_model=PortfolioSnapshotResponse | None,
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
)
def get_portfolio_endpoint(
    http_request: Request,
    mode: Literal["real", "simulation"] = "real",
    version: int | None = None,
) -> PortfolioSnapshotResponse | None:
    account = _authenticated_account(http_request.headers.get("Authorization"))
    snapshots, meta_by_sec = load_account_portfolio_snapshots(PORTFOLIO_SNAPSHOTS, account.account_id, mode, metadata_version=version)
    if not snapshots:
        return None
    target = snapshots[-1]
    if version is not None:
        matched = [s for s in snapshots if s.version == version]
        if not matched:
            raise ApiProblem(404, "not_found", f"Portfolio version v{version} not found.")
        target = matched[-1]
    return _portfolio_snapshot_to_response(target, meta_by_sec)


@app.put(
    "/v2/research/portfolio",
    response_model=PortfolioSnapshotResponse,
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
)
def put_portfolio_endpoint(
    request: PortfolioPutRequest,
    http_request: Request,
) -> PortfolioSnapshotResponse:
    account = _authenticated_account(http_request.headers.get("Authorization"))
    def mutate() -> PortfolioSnapshotResponse:
        try:
            saved = save_account_portfolio_snapshot(
                PORTFOLIO_SNAPSHOTS,
                account.account_id,
                request,
                now_dt=lifecycle_clock.now(),
                resolve_symbol_fn=lambda sym: _resolve_symbol_identity_for_portfolio(sym, cache_only=request.cache_only),
            )
        except StorageConflictError as error:
            raise ApiProblem(409, "lifecycle_conflict", str(error)) from error
        except ValueError as error:
            raise ApiProblem(422, "invalid_request", str(error)) from error

        if request.mode == "real":
            existing_subs = {s.cik: s for s in _account_subscriptions(account.account_id)}
            held = {pos.issuer_id for pos in saved.positions if pos.issuer_id} if request.auto_watch else set()
            for cik, sub in existing_subs.items():
                if sub.portfolio_watch and cik not in held:
                    WATCH_SUBSCRIPTIONS.put(sub.subscription_id, update_tracking_reasons(sub, portfolio_watch=False))
            for pos in saved.positions if request.auto_watch else []:
                if not pos.issuer_id:
                    continue
                sub = existing_subs.get(pos.issuer_id) or FilingWatchSubscription(
                    account_id=account.account_id, cik=pos.issuer_id, symbol=pos.symbol,
                    company_name=pos.company_name or pos.symbol, enabled=False,
                    watched_channels=["v1_events", "earnings_delta", "governance_audit",
                        "call_commitment_verify", "supply_chain_readthrough"])
                sub = update_tracking_reasons(sub, portfolio_watch=True)
                sub = sub.model_copy(update={"watched_channels": list(dict.fromkeys([*sub.watched_channels, "supply_chain_readthrough"]))})
                WATCH_SUBSCRIPTIONS.put(sub.subscription_id, sub)
                existing_subs[pos.issuer_id] = sub

        return saved

    return CONTINUOUS_RESEARCH_EVENTS.with_advisory_lock(f"tracking:{account.account_id}", mutate)


@app.get(
    "/v2/research/portfolio/exposure",
    response_model=PortfolioExposureResponse,
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
)
def get_portfolio_exposure_endpoint(
    http_request: Request,
    mode: Literal["real", "simulation"] = "real",
    as_of: str | None = None,
) -> PortfolioExposureResponse:
    account = _authenticated_account(http_request.headers.get("Authorization"))
    try:
        as_of_dt = parse_iso_datetime(as_of, default=lifecycle_clock.now())
    except ValueError as error:
        raise ApiProblem(422, "invalid_request", f"Invalid as_of timestamp: {error}") from error
    return compute_account_portfolio_exposure(
        account_id=account.account_id,
        mode=mode,
        as_of=as_of_dt,
        portfolio_repo=PORTFOLIO_SNAPSHOTS,
        diag_repo=PORTFOLIO_DIAGNOSTICS,
        readthrough_repo=SUPPLY_CHAIN_READTHROUGHS,
    )


@app.get(
    "/v2/research/companies/{identifier}/readthrough",
    response_model=CompanyReadthroughResponse,
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
)
def get_company_readthrough_endpoint(
    identifier: str,
    http_request: Request,
    as_of: str | None = None,
) -> CompanyReadthroughResponse:
    _authenticated_account(http_request.headers.get("Authorization"))
    try:
        as_of_dt = parse_iso_datetime(as_of, default=lifecycle_clock.now())
    except ValueError as error:
        raise ApiProblem(422, "invalid_request", f"Invalid as_of timestamp: {error}") from error

    resolved_cik, resolved_sym = _resolve_symbol_identity_for_portfolio(identifier, cache_only=True)
    if resolved_cik is None:
        raise ApiProblem(404, "not_found", f"Unknown company identifier: {identifier}")

    rels: list[SupplyChainRelationshipView] = []
    for _k, val in SUPPLY_CHAIN_RELATIONS.items():
        if not isinstance(val, Mapping):
            continue
        rel, meta = deserialize_relationship(val)
        if cik10(rel.supplier_cik) != resolved_cik and cik10(rel.customer_cik or rel.discloser_cik) != resolved_cik:
            continue
        if rel.evidence.accepted_at and rel.evidence.accepted_at > as_of_dt:
            continue
        rels.append(relationship_to_view(rel, meta))

    readthrough_views: list[SupplyChainReadthroughView] = []
    for sig, _rel, ev, meta in _load_latest_readthrough_records(SUPPLY_CHAIN_READTHROUGHS):
        if cik10(sig.supplier_cik) != resolved_cik and cik10(sig.customer_cik) != resolved_cik:
            continue
        if ev.observation.known_at <= as_of_dt and ev.observation.effective_at <= as_of_dt:
            readthrough_views.append(readthrough_to_view(sig, meta=meta))

    return CompanyReadthroughResponse(
        cik=resolved_cik,
        symbol=identifier.strip().upper() if (not identifier.strip().isdigit()) else _lookup_symbol_by_cik(resolved_cik),
        as_of=as_of_dt.isoformat(),
        relationships=rels,
        readthroughs=readthrough_views,
    )


@app.post(
    "/v2/research/supply-chain/scan",
    response_model=SupplyChainScanResponse,
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
)
def scan_supply_chain_endpoint(
    request: SupplyChainScanRequest,
    http_request: Request,
) -> SupplyChainScanResponse:
    account = _authenticated_account(http_request.headers.get("Authorization"))
    try:
        as_of_dt = parse_iso_datetime(request.as_of, default=lifecycle_clock.now())
    except ValueError as error:
        raise ApiProblem(422, "invalid_request", f"Invalid as_of timestamp: {error}") from error

    cust_cik: str | None = cik10(request.customer_cik) if (request.customer_cik and request.customer_cik.strip()) else None
    cust_sym = request.customer_symbol.strip().upper() if (request.customer_symbol and request.customer_symbol.strip()) else None
    cust_name = cust_sym
    if cust_cik is None and cust_sym:
        cust_cik, resolved_title = _resolve_symbol_identity_for_portfolio(cust_sym, cache_only=request.cache_only)
        cust_name = resolved_title or cust_sym
    if cust_cik is None:
        raise ApiProblem(422, "invalid_request", "Supply customer_symbol or customer_cik.")

    hook_dict = _read_sec_events_hook(account=account, request=SecEventsScanApiRequest(cik=cust_cik))
    loader = hook_dict.get("supply_chain_10k_loader")
    raw_content: str | None = None
    accession = request.accession or ""
    filed_date_val = as_of_dt.date()
    accepted_at_val: datetime | None = None
    source_url = ""
    form_type = "10-K"

    if callable(loader):
        loaded = loader(customer_cik=cust_cik, accession=request.accession, as_of=as_of_dt)
        if isinstance(loaded, Mapping):
            raw_content = str(loaded.get("content") or "")
            accession = str(loaded.get("accession") or accession)
            filed_date_val = date.fromisoformat(str(loaded["filed_date"])) if loaded.get("filed_date") else filed_date_val
            accepted_at_val = parse_iso_datetime(str(loaded["accepted_at"])) if loaded.get("accepted_at") else None
            source_url = str(loaded.get("source_url") or "")
            form_type = str(loaded.get("form") or "10-K")
    elif not request.cache_only:
        from .fin_data.adapters.sec_events.pacing import fetch_company_submissions, sec_get_text

        ua = os.getenv("FORESIGHTNINE_SEC_USER_AGENT") or os.getenv("SEC_EDGAR_USER_AGENT") or "ForesightNine/1.0 research@foresightnine.local"
        lim = SecPacingLimiter.from_env()
        pol = load_fin_data_policy()
        subs = fetch_company_submissions(cust_cik, user_agent=ua, max_pages=0, limiter=lim, policy=pol, use_ttl_cache=True)
        rows_10k = [
            r for r in subs.rows
            if r.form.upper() in ("10-K", "10-K/A")
            and (r.filing_date is None or r.filing_date <= as_of_dt.date())
            and (not request.accession or r.accession == request.accession)
        ]
        if rows_10k:
            chosen = rows_10k[0]
            accession = chosen.accession
            filed_date_val = chosen.filing_date or filed_date_val
            accepted_at_val = chosen.acceptance_datetime
            form_type = chosen.form
            prim = chosen.primary_document
            if prim:
                source_url = f"https://www.sec.gov/Archives/edgar/data/{int(cust_cik)}/{accession.replace('-', '')}/{prim}"
                raw_content, _ = sec_get_text(source_url, category="filings", user_agent=ua, limiter=lim, policy=pol)

    if not raw_content or not accession or not source_url:
        return SupplyChainScanResponse(
            customer_cik=cust_cik,
            customer_symbol=cust_sym,
            accession=accession or "unavailable",
            relationships=[],
            gaps=["supply_chain_10k_unavailable"],
        )

    directory: list[IssuerAlias] = [
        IssuerAlias(
            name=a.name,
            cik=cik10(a.cik),
            known_at=parse_iso_datetime(a.known_at),
        )
        for a in request.aliases
    ]
    epoch_known = datetime(1990, 1, 1, tzinfo=timezone.utc)
    for _k, val in PEER_COMPANY_SNAPSHOTS.items():
        if isinstance(val, Mapping) and val.get("cik") and val.get("company_name"):
            directory.append(
                IssuerAlias(name=str(val["company_name"]), cik=cik10(str(val["cik"])), known_at=epoch_known)
            )

    bundle = split_filing_sections(raw_content, form=form_type)
    extraction = extract_named_suppliers(
        bundle,
        customer_cik=cust_cik,
        accession=accession,
        filed_date=filed_date_val,
        accepted_at=accepted_at_val,
        source_url=source_url,
        research_allowed=True,
        display_allowed=True,
        is_simulated=False,
        directory=directory,
        as_of=as_of_dt,
    )

    rel_views: list[SupplyChainRelationshipView] = []
    for rel in extraction.relationships:
        sup_cik = cik10(rel.supplier_cik)
        sup_sym = _lookup_symbol_by_cik(sup_cik)
        doc = serialize_relationship(
            rel,
            supplier_symbol=sup_sym,
            customer_symbol=cust_sym,
            customer_name=cust_name,
        )
        SUPPLY_CHAIN_RELATIONS.put(doc["relation_id"], doc)
        rel_views.append(relationship_to_view(rel, doc))

    return SupplyChainScanResponse(
        customer_cik=cust_cik,
        customer_symbol=cust_sym,
        accession=accession,
        relationships=rel_views,
        gaps=list(extraction.gaps),
    )


@app.post(
    "/v2/research/supply-chain/readthrough/evaluate",
    response_model=SupplyChainEvaluateResponse,
    response_model_exclude_none=True,
    responses=ERROR_RESPONSES,
)
def evaluate_supply_chain_readthrough_endpoint(
    request: SupplyChainEvaluateRequest,
    http_request: Request,
) -> SupplyChainEvaluateResponse:
    account = _authenticated_account(http_request.headers.get("Authorization"))
    try:
        as_of_dt = parse_iso_datetime(request.as_of, default=lifecycle_clock.now())
    except ValueError as error:
        raise ApiProblem(422, "invalid_request", f"Invalid as_of timestamp: {error}") from error

    view, gaps, _stored = evaluate_and_store_readthrough(
        request=request,
        relations_repo=SUPPLY_CHAIN_RELATIONS,
        readthrough_repo=SUPPLY_CHAIN_READTHROUGHS,
        as_of=as_of_dt,
        symbol_by_cik_fn=_lookup_symbol_by_cik,
    )
    inbox_id: str | None = None
    if view is not None:
        emitted = _project_supply_chain_for_account(
            account.account_id,
            only_signal_id=view.signal_id,
        )
        if emitted:
            inbox_id = emitted[0]
    return SupplyChainEvaluateResponse(readthrough=view, gaps=gaps, inbox_item_id=inbox_id)


@app.get("/v2/research/openapi.json", include_in_schema=False)
def research_openapi() -> dict[str, Any]:
    """Expose v2 schemas without changing the pinned v1 OpenAPI snapshot."""
    routes = []
    for route in app.routes:
        if getattr(route, "path", "").startswith("/v2/research/") and getattr(route, "path", "") != "/v2/research/openapi.json":
            route_copy = copy(route)
            route_copy.include_in_schema = True
            routes.append(route_copy)
    return get_openapi(title="ForesightNine Research API", version="2", routes=routes)


def canonical_openapi() -> dict[str, Any]:
    if app.openapi_schema:
        return app.openapi_schema
    document = get_openapi(title=app.title, version=app.version, description=app.description, routes=app.routes)
    document["openapi"] = "3.1.0"
    document["info"]["x-contract-sha256"] = sha256(
        __import__("json").dumps(CONTRACT_SCHEMA, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    component_schemas = deepcopy(CONTRACT_SCHEMA["$defs"])

    def rewrite_refs(value: Any) -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                if key == "$ref" and isinstance(child, str) and child.startswith("#/$defs/"):
                    value[key] = child.replace("#/$defs/", "#/components/schemas/", 1)
                else:
                    rewrite_refs(child)
        elif isinstance(value, list):
            for child in value:
                rewrite_refs(child)

    rewrite_refs(component_schemas)
    # OAuth is deliberately a narrow API-only contract and is not part of the
    # research payload schema authority.  Preserve its strict route models in
    # generated OpenAPI while keeping the canonical research schemas unchanged.
    for name in ("OAuthAuthorizationResponse", "OAuthProviderReadiness", "OAuthProvidersResponse", "OAuthSessionResponse", "OAuthStartRequest", "OAuthTicketExchangeRequest"):
        route_schema = document.get("components", {}).get("schemas", {}).get(name)
        if route_schema is not None:
            component_schemas[name] = route_schema
    document.setdefault("components", {})["schemas"] = component_schemas
    app.openapi_schema = document
    return document


app.openapi = canonical_openapi
