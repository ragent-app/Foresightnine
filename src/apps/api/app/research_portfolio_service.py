"""Online service bridge for Phase D manual portfolios and V5 supply-chain readthroughs."""
from __future__ import annotations

from datetime import date, datetime, time, timezone
from decimal import Decimal
from hashlib import sha256
from typing import Any, Callable, Literal, Mapping, Sequence
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field

from .fin_data.adapters.sec_edgar import cik10
from .research_portfolio_exposure import (
    Diagnostic,
    Exposure,
    FactorLink,
    Mode,
    PortfolioEvidence,
    PortfolioSnapshot,
    Position,
    RuleEvaluation,
    calculate_exposure,
)
from .research_radar_scheduler import ChangeInboxItem, InboxImpactLevel
from .research_supply_chain import (
    CapexObservation,
    Evidence,
    NamedCounterparty,
    Readthrough,
    Relationship,
    evaluate_readthrough,
)
from .research_supply_chain_projection import (
    IssuerAlias,
    capex_from_annual_statement,
    portfolio_factor_from_readthrough,
)
from .storage import JsonDocumentRepository, account_items

_NY_TZ = ZoneInfo("America/New_York")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def parse_iso_datetime(raw: str | None, *, default: datetime | None = None) -> datetime:
    if not raw or not str(raw).strip():
        if default is not None:
            return default if default.tzinfo is not None else default.replace(tzinfo=timezone.utc)
        return _utcnow()
    text = str(raw).strip()
    if len(text) == 10:
        d = date.fromisoformat(text)
        return datetime.combine(d, time(23, 59, 59), tzinfo=_NY_TZ).astimezone(timezone.utc)
    dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _norm_security_id(symbol: str | None, security_id: str | None) -> str:
    if security_id and security_id.strip():
        raw = security_id.strip()
        if ":" in raw:
            exch, _, sym = raw.partition(":")
            return f"{exch.strip().upper()}:{sym.strip().upper()}"
        return f"US:{raw.upper()}"
    if symbol and symbol.strip():
        return f"US:{symbol.strip().upper()}"
    raise ValueError("symbol or security_id is required")


def _symbol_from_security_id(security_id: str) -> str:
    if ":" in security_id:
        return security_id.partition(":")[2]
    return security_id


# ---------------------------------------------------------------------------
# Strict API Models
# ---------------------------------------------------------------------------


class _StrictApiModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PortfolioPositionInput(_StrictApiModel):
    symbol: str | None = Field(default=None, max_length=24)
    security_id: str | None = Field(default=None, max_length=48)
    issuer_id: str | None = Field(default=None, max_length=20)
    company_name: str | None = Field(default=None, max_length=160)
    weight_pct: str | None = Field(default=None, max_length=64)
    holding_thesis: str | None = Field(default=None, max_length=600)
    is_watchlist: bool | None = None


class PortfolioPutRequest(_StrictApiModel):
    mode: Mode = "real"
    effective_at: str | None = None
    expected_version: int | None = Field(default=None, ge=1)
    positions: list[PortfolioPositionInput] = Field(default_factory=list, max_length=100)
    auto_watch: bool = False
    cache_only: bool = False


class PortfolioPositionView(_StrictApiModel):
    security_id: str
    symbol: str
    issuer_id: str | None = None
    company_name: str | None = None
    weight_pct: str | None = None
    is_watchlist: bool
    holding_thesis: str | None = None


class PortfolioSnapshotResponse(_StrictApiModel):
    account_id: str
    mode: Mode
    version: int
    recorded_at: str
    effective_at: str
    input_weight_pct: str
    unallocated_pct: str
    positions: list[PortfolioPositionView] = Field(default_factory=list)


class SupplyChainEvidenceQuoteView(_StrictApiModel):
    evidence_id: str
    role: Literal["relationship", "previous_capex", "current_capex", "calendar", "diagnostic"]
    cik: str
    accession: str
    form: str | None = None
    filed_date: str
    accepted_at: str | None = None
    source_url: str
    start: int
    end: int
    quote: str


class SupplyChainRelationshipView(_StrictApiModel):
    relation_id: str
    supplier_cik: str
    supplier_symbol: str | None = None
    supplier_name: str | None = None
    customer_cik: str
    customer_symbol: str | None = None
    customer_name: str | None = None
    product: str
    purpose: str
    status: Literal["active", "terminated"]
    concentration: str | None = None
    concentration_denominator: str | None = None
    evidence: SupplyChainEvidenceQuoteView


class SupplyChainReadthroughView(_StrictApiModel):
    signal_id: str
    version: int
    active: bool
    supplier_cik: str
    supplier_symbol: str | None = None
    customer_cik: str
    customer_symbol: str | None = None
    product: str
    purpose: str
    kind: str
    period_start: str
    period_end: str
    previous_period_start: str | None = None
    previous_period_end: str | None = None
    previous_amount: str
    current_amount: str
    change: str
    change_percent: str | None = None
    currency: str
    unit: str
    factor_id: str
    recorded_at: str
    effective_at: str
    limitations: list[str] = Field(default_factory=list)
    evidence_quotes: list[SupplyChainEvidenceQuoteView] = Field(default_factory=list)


class FactorExposureSummaryView(_StrictApiModel):
    factor_id: str
    weight_pct: str
    affected_security_ids: list[str] = Field(default_factory=list)
    readthrough: SupplyChainReadthroughView | None = None


class PositionExposureView(_StrictApiModel):
    security_id: str
    symbol: str
    issuer_id: str | None = None
    company_name: str | None = None
    weight_pct: str | None = None
    is_watchlist: bool
    holding_thesis: str | None = None
    checked: bool
    red_flag: bool
    diagnostic_evidence_refs: list[str] = Field(default_factory=list)
    factor_ids: list[str] = Field(default_factory=list)
    factor_evidence_refs: dict[str, list[str]] = Field(default_factory=dict)
    evidence_gaps: list[str] = Field(default_factory=list)


class PortfolioExposureResponse(_StrictApiModel):
    account_id: str
    mode: Mode
    has_snapshot: bool
    as_of: str
    portfolio_version: int
    input_weight_pct: str
    checked_pct: str
    unknown_pct: str
    unallocated_pct: str
    red_flag_pct: str
    factor_exposures: list[FactorExposureSummaryView] = Field(default_factory=list)
    positions: list[PositionExposureView] = Field(default_factory=list)


class CompanyReadthroughResponse(_StrictApiModel):
    cik: str
    symbol: str | None = None
    as_of: str
    relationships: list[SupplyChainRelationshipView] = Field(default_factory=list)
    readthroughs: list[SupplyChainReadthroughView] = Field(default_factory=list)


class SupplyChainAliasInput(_StrictApiModel):
    name: str = Field(min_length=1, max_length=200)
    cik: str = Field(min_length=1, max_length=20)
    known_at: str


class SupplyChainScanRequest(_StrictApiModel):
    customer_symbol: str | None = Field(default=None, max_length=24)
    customer_cik: str | None = Field(default=None, max_length=20)
    accession: str | None = Field(default=None, max_length=32)
    aliases: list[SupplyChainAliasInput] = Field(default_factory=list, max_length=50)
    as_of: str | None = None
    cache_only: bool = False


class SupplyChainScanResponse(_StrictApiModel):
    customer_cik: str
    customer_symbol: str | None = None
    accession: str
    relationships: list[SupplyChainRelationshipView] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)


class SupplyChainCalendarAnchorInput(_StrictApiModel):
    cik: str = Field(min_length=1, max_length=20)
    accession: str = Field(min_length=10, max_length=32)
    form: str = "10-K"
    filed_date: str
    accepted_at: str | None = None
    source_url: str
    content: str
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    quote: str = Field(min_length=1)
    research_allowed: bool = True
    display_allowed: bool = True
    is_simulated: bool = False


class SupplyChainCapexAnchorInput(_StrictApiModel):
    cik: str = Field(min_length=1, max_length=20)
    accession: str = Field(min_length=10, max_length=32)
    form: str = "8-K"
    filed_date: str
    accepted_at: str | None = None
    source_url: str
    content: str
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    quote: str = Field(min_length=1)
    fiscal_year: int = Field(ge=1990, le=2100)
    period_start: str
    period_end: str
    reporting_currency: str = "USD"
    research_allowed: bool = True
    display_allowed: bool = True
    is_simulated: bool = False
    calendar_anchor: SupplyChainCalendarAnchorInput | None = None


class SupplyChainEvaluateRequest(_StrictApiModel):
    supplier_cik: str = Field(min_length=1, max_length=20)
    supplier_symbol: str | None = Field(default=None, max_length=24)
    customer_cik: str = Field(min_length=1, max_length=20)
    customer_symbol: str | None = Field(default=None, max_length=24)
    product: str = Field(min_length=1, max_length=200)
    previous: SupplyChainCapexAnchorInput
    current: SupplyChainCapexAnchorInput
    as_of: str | None = None
    retract: bool = False


class SupplyChainEvaluateResponse(_StrictApiModel):
    readthrough: SupplyChainReadthroughView | None = None
    gaps: list[str] = Field(default_factory=list)
    inbox_item_id: str | None = None


# ---------------------------------------------------------------------------
# Evidence & Domain Serialization Helpers
# ---------------------------------------------------------------------------


def serialize_evidence(ev: Evidence) -> dict[str, Any]:
    return {
        "cik": ev.cik,
        "accession": ev.accession,
        "filed_date": ev.filed_date.isoformat(),
        "accepted_at": ev.accepted_at.isoformat() if ev.accepted_at else None,
        "source_url": ev.source_url,
        "content": ev.content,
        "content_sha256": ev.content_sha256,
        "start": ev.start,
        "end": ev.end,
        "quote": ev.quote,
        "research_allowed": ev.research_allowed,
        "display_allowed": ev.display_allowed,
        "form": ev.form,
        "is_simulated": ev.is_simulated,
    }


def deserialize_evidence(raw: Mapping[str, Any]) -> Evidence:
    return Evidence(
        cik=str(raw["cik"]),
        accession=str(raw["accession"]),
        filed_date=date.fromisoformat(str(raw["filed_date"])),
        accepted_at=parse_iso_datetime(str(raw["accepted_at"])) if raw.get("accepted_at") else None,
        source_url=str(raw["source_url"]),
        content=str(raw["content"]),
        content_sha256=str(raw["content_sha256"]),
        start=int(raw["start"]),
        end=int(raw["end"]),
        quote=str(raw["quote"]),
        research_allowed=bool(raw.get("research_allowed", False)),
        display_allowed=bool(raw.get("display_allowed", False)),
        form=str(raw["form"]) if raw.get("form") else None,
        is_simulated=bool(raw.get("is_simulated", False)),
    )


def evidence_to_quote_view(
    ev: Evidence,
    *,
    role: Literal["relationship", "previous_capex", "current_capex", "calendar", "diagnostic"],
) -> SupplyChainEvidenceQuoteView:
    return SupplyChainEvidenceQuoteView(
        evidence_id=ev.evidence_id,
        role=role,
        cik=cik10(ev.cik),
        accession=ev.accession,
        form=ev.form,
        filed_date=ev.filed_date.isoformat(),
        accepted_at=ev.accepted_at.isoformat() if ev.accepted_at else None,
        source_url=ev.source_url,
        start=ev.start,
        end=ev.end,
        quote=ev.quote,
    )


def serialize_relationship(
    rel: Relationship,
    *,
    supplier_symbol: str | None = None,
    customer_symbol: str | None = None,
    customer_name: str | None = None,
) -> dict[str, Any]:
    nc = rel.named_counterparty
    return {
        "relation_id": _relation_key(rel.supplier_cik, rel.customer_cik or "", rel.product, rel.evidence.accession),
        "supplier_cik": cik10(rel.supplier_cik),
        "supplier_symbol": supplier_symbol,
        "supplier_name": nc.name if nc else None,
        "customer_cik": cik10(rel.customer_cik or rel.discloser_cik),
        "customer_symbol": customer_symbol,
        "customer_name": customer_name,
        "discloser_cik": cik10(rel.discloser_cik),
        "product": rel.product,
        "purpose": rel.purpose,
        "status": rel.status,
        "identity_resolved": rel.identity_resolved,
        "relation_verified": rel.relation_verified,
        "concentration": str(rel.concentration) if rel.concentration is not None else None,
        "concentration_denominator": rel.concentration_denominator,
        "named_counterparty": (
            {
                "name": nc.name,
                "cik": cik10(nc.cik),
                "start": nc.start,
                "end": nc.end,
                "known_at": nc.known_at.isoformat(),
                "role": nc.role,
            }
            if nc is not None
            else None
        ),
        "evidence": serialize_evidence(rel.evidence),
    }


def deserialize_relationship(raw: Mapping[str, Any]) -> tuple[Relationship, dict[str, Any]]:
    nc_raw = raw.get("named_counterparty")
    nc = (
        NamedCounterparty(
            name=str(nc_raw["name"]),
            cik=str(nc_raw["cik"]),
            start=int(nc_raw["start"]),
            end=int(nc_raw["end"]),
            known_at=parse_iso_datetime(str(nc_raw["known_at"])),
            role=str(nc_raw["role"]),  # type: ignore[arg-type]
        )
        if isinstance(nc_raw, Mapping)
        else None
    )
    rel = Relationship(
        supplier_cik=str(raw["supplier_cik"]),
        customer_cik=str(raw["customer_cik"]) if raw.get("customer_cik") else None,
        discloser_cik=str(raw["discloser_cik"]),
        product=str(raw["product"]),
        purpose=str(raw["purpose"]),
        status=str(raw.get("status", "active")),  # type: ignore[arg-type]
        evidence=deserialize_evidence(raw["evidence"]),
        identity_resolved=bool(raw.get("identity_resolved", False)),
        relation_verified=bool(raw.get("relation_verified", False)),
        concentration=Decimal(str(raw["concentration"])) if raw.get("concentration") is not None else None,
        concentration_denominator=(
            str(raw["concentration_denominator"]) if raw.get("concentration_denominator") else None
        ),
        named_counterparty=nc,
    )
    meta = {
        "relation_id": str(raw.get("relation_id") or ""),
        "supplier_symbol": raw.get("supplier_symbol"),
        "supplier_name": raw.get("supplier_name"),
        "customer_symbol": raw.get("customer_symbol"),
        "customer_name": raw.get("customer_name"),
    }
    return rel, meta


def _relation_key(supplier_cik: str, customer_cik: str, product: str, accession: str) -> str:
    digest = sha256(f"{cik10(supplier_cik)}|{cik10(customer_cik)}|{product}|{accession}".encode()).hexdigest()[:20]
    return f"rel_{digest}"


def relationship_to_view(rel: Relationship, meta: Mapping[str, Any] | None = None) -> SupplyChainRelationshipView:
    m = meta or {}
    nc = rel.named_counterparty
    cust_cik = cik10(rel.customer_cik or rel.discloser_cik)
    sup_cik = cik10(rel.supplier_cik)
    return SupplyChainRelationshipView(
        relation_id=str(m.get("relation_id") or _relation_key(sup_cik, cust_cik, rel.product, rel.evidence.accession)),
        supplier_cik=sup_cik,
        supplier_symbol=m.get("supplier_symbol"),
        supplier_name=m.get("supplier_name") or (nc.name if nc else None),
        customer_cik=cust_cik,
        customer_symbol=m.get("customer_symbol"),
        customer_name=m.get("customer_name"),
        product=rel.product,
        purpose=rel.purpose,
        status=rel.status,
        concentration=str(rel.concentration) if rel.concentration is not None else None,
        concentration_denominator=rel.concentration_denominator,
        evidence=evidence_to_quote_view(rel.evidence, role="relationship"),
    )


def serialize_readthrough_record(
    signal: Readthrough,
    *,
    trusted_relation: Relationship,
    evaluation: RuleEvaluation,
    version: int,
    active: bool,
    recorded_at: datetime,
    supplier_symbol: str | None = None,
    customer_symbol: str | None = None,
) -> dict[str, Any]:
    link = evaluation.observation
    assert isinstance(link, FactorLink)
    return {
        "signal_id": signal.signal_id,
        "version": version,
        "active": active,
        "recorded_at": recorded_at.isoformat(),
        "effective_at": link.effective_at.isoformat(),
        "factor_id": link.factor_id,
        "supplier_cik": cik10(signal.supplier_cik),
        "supplier_symbol": supplier_symbol,
        "customer_cik": cik10(signal.customer_cik),
        "customer_symbol": customer_symbol,
        "product": signal.product,
        "purpose": signal.purpose,
        "kind": signal.kind,
        "period_start": signal.period_start.isoformat(),
        "period_end": signal.period_end.isoformat(),
        "previous_period_start": signal.previous_period_start.isoformat() if signal.previous_period_start else None,
        "previous_period_end": signal.previous_period_end.isoformat() if signal.previous_period_end else None,
        "previous_amount": str(signal.previous_amount),
        "current_amount": str(signal.current_amount),
        "change": str(signal.change),
        "change_percent": str(signal.change_percent) if signal.change_percent is not None else None,
        "currency": signal.currency,
        "unit": signal.unit,
        "limitations": list(signal.limitations),
        "relation_evidence": serialize_evidence(signal.relation_evidence),
        "previous_evidence": serialize_evidence(signal.previous_evidence),
        "current_evidence": serialize_evidence(signal.current_evidence),
        "calendar_evidence": [serialize_evidence(e) for e in signal.calendar_evidence],
        "trusted_relation": serialize_relationship(
            trusted_relation,
            supplier_symbol=supplier_symbol,
            customer_symbol=customer_symbol,
        ),
    }


def _reconstruct_readthrough_evaluation(
    raw: Mapping[str, Any],
) -> tuple[Readthrough, Relationship, RuleEvaluation, dict[str, Any]]:
    trusted_rel, rel_meta = deserialize_relationship(raw["trusted_relation"])
    rel_ev = deserialize_evidence(raw["relation_evidence"])
    prev_ev = deserialize_evidence(raw["previous_evidence"])
    curr_ev = deserialize_evidence(raw["current_evidence"])
    cal_evs = tuple(deserialize_evidence(item) for item in (raw.get("calendar_evidence") or ()))
    signal = Readthrough(
        signal_id=str(raw["signal_id"]),
        supplier_cik=cik10(str(raw["supplier_cik"])),
        customer_cik=cik10(str(raw["customer_cik"])),
        product=str(raw["product"]),
        purpose=str(raw["purpose"]),
        kind=str(raw["kind"]),
        period_start=date.fromisoformat(str(raw["period_start"])),
        period_end=date.fromisoformat(str(raw["period_end"])),
        previous_amount=Decimal(str(raw["previous_amount"])),
        current_amount=Decimal(str(raw["current_amount"])),
        change=Decimal(str(raw["change"])),
        change_percent=Decimal(str(raw["change_percent"])) if raw.get("change_percent") is not None else None,
        currency=str(raw["currency"]),
        unit=str(raw["unit"]),
        relation_evidence=rel_ev,
        previous_evidence=prev_ev,
        current_evidence=curr_ev,
        limitations=tuple(str(x) for x in (raw.get("limitations") or ())),
        previous_period_start=(
            date.fromisoformat(str(raw["previous_period_start"])) if raw.get("previous_period_start") else None
        ),
        previous_period_end=(
            date.fromisoformat(str(raw["previous_period_end"])) if raw.get("previous_period_end") else None
        ),
        calendar_evidence=cal_evs,
        original_relationship=trusted_rel,
    )
    version = int(raw["version"])
    recorded_at = parse_iso_datetime(str(raw["recorded_at"]))
    active = bool(raw.get("active", True))
    base_eval = portfolio_factor_from_readthrough(
        signal,
        version=version,
        recorded_at=recorded_at,
        trusted_relation=trusted_rel,
    )
    obs = base_eval.observation
    assert isinstance(obs, FactorLink)
    if not active:
        obs = FactorLink(
            event_id=obs.event_id,
            scope=obs.scope,
            subject_id=obs.subject_id,
            mode=obs.mode,
            version=obs.version,
            known_at=obs.known_at,
            effective_at=obs.effective_at,
            factor_id=obs.factor_id,
            active=False,
            evidence_refs=obs.evidence_refs,
            owner_account_id=obs.owner_account_id,
        )
        base_eval = RuleEvaluation(
            obs,
            base_eval.rule_id,
            base_eval.rule_version,
            base_eval.rule,
            base_eval.sources,
        )
    meta = {
        "version": version,
        "active": active,
        "recorded_at": recorded_at,
        "effective_at": obs.effective_at,
        "factor_id": obs.factor_id,
        "supplier_symbol": raw.get("supplier_symbol") or rel_meta.get("supplier_symbol"),
        "customer_symbol": raw.get("customer_symbol") or rel_meta.get("customer_symbol"),
    }
    return signal, trusted_rel, base_eval, meta


def readthrough_to_view(
    signal: Readthrough,
    *,
    meta: Mapping[str, Any],
) -> SupplyChainReadthroughView:
    quotes = [
        evidence_to_quote_view(signal.relation_evidence, role="relationship"),
        evidence_to_quote_view(signal.previous_evidence, role="previous_capex"),
        evidence_to_quote_view(signal.current_evidence, role="current_capex"),
        *(evidence_to_quote_view(cal, role="calendar") for cal in signal.calendar_evidence),
    ]
    rec_dt = meta["recorded_at"]
    eff_dt = meta["effective_at"]
    return SupplyChainReadthroughView(
        signal_id=signal.signal_id,
        version=int(meta["version"]),
        active=bool(meta["active"]),
        supplier_cik=cik10(signal.supplier_cik),
        supplier_symbol=meta.get("supplier_symbol"),
        customer_cik=cik10(signal.customer_cik),
        customer_symbol=meta.get("customer_symbol"),
        product=signal.product,
        purpose=signal.purpose,
        kind=signal.kind,
        period_start=signal.period_start.isoformat(),
        period_end=signal.period_end.isoformat(),
        previous_period_start=signal.previous_period_start.isoformat() if signal.previous_period_start else None,
        previous_period_end=signal.previous_period_end.isoformat() if signal.previous_period_end else None,
        previous_amount=str(signal.previous_amount),
        current_amount=str(signal.current_amount),
        change=str(signal.change),
        change_percent=str(signal.change_percent) if signal.change_percent is not None else None,
        currency=signal.currency,
        unit=signal.unit,
        factor_id=str(meta["factor_id"]),
        recorded_at=rec_dt.isoformat() if isinstance(rec_dt, datetime) else str(rec_dt),
        effective_at=eff_dt.isoformat() if isinstance(eff_dt, datetime) else str(eff_dt),
        limitations=list(signal.limitations),
        evidence_quotes=quotes,
    )


# ---------------------------------------------------------------------------
# Portfolio Persistence & Replay
# ---------------------------------------------------------------------------


def _portfolio_head_key(account_id: str, mode: Mode) -> str:
    return f"{account_id}:portfolio:{mode}:head"


def _portfolio_version_key(account_id: str, mode: Mode, version: int) -> str:
    return f"{account_id}:portfolio:{mode}:v{version}"


def load_account_portfolio_snapshots(
    repo: JsonDocumentRepository[Any],
    account_id: str,
    mode: Mode,
    *,
    metadata_version: int | None = None,
    metadata_as_of: datetime | None = None,
) -> tuple[list[PortfolioSnapshot], dict[str, dict[str, Any]]]:
    """Load snapshots and metadata for the requested version or effective time."""
    prefix = f"{account_id}:portfolio:{mode}:v"
    records: list[tuple[int, PortfolioSnapshot, dict[str, dict[str, Any]]]] = []
    for key, val in account_items(repo, account_id):
        if not key.startswith(prefix) or not isinstance(val, Mapping):
            continue
        if val.get("account_id") != account_id or val.get("mode") != mode:
            continue
        ver = int(val["version"])
        pos_list: list[Position] = []
        meta_map: dict[str, dict[str, Any]] = {}
        for p in val.get("positions") or ():
            sec_id = str(p["security_id"])
            iss_id = str(p["issuer_id"]) if p.get("issuer_id") else None
            w_raw = p.get("weight_pct")
            pos_list.append(Position(security_id=sec_id, issuer_id=iss_id, weight_pct=w_raw))
            meta_map[sec_id] = {
                "symbol": str(p.get("symbol") or _symbol_from_security_id(sec_id)),
                "company_name": p.get("company_name"),
                "holding_thesis": p.get("holding_thesis"),
                "is_watchlist": p.get("is_watchlist", w_raw is None),
            }
        snap = PortfolioSnapshot(
            account_id=account_id,
            mode=mode,
            version=ver,
            recorded_at=parse_iso_datetime(str(val["recorded_at"])),
            effective_at=parse_iso_datetime(str(val["effective_at"])),
            positions=tuple(pos_list),
        )
        records.append((ver, snap, meta_map))
    records.sort(key=lambda item: item[0])
    if not records:
        return [], {}
    metadata_records = records
    if metadata_version is not None:
        metadata_records = [r for r in records if r[0] == metadata_version]
    elif metadata_as_of is not None:
        metadata_records = [r for r in records if r[1].recorded_at <= metadata_as_of and r[1].effective_at <= metadata_as_of]
    return [r[1] for r in records], metadata_records[-1][2] if metadata_records else {}


def _snapshot_to_response(
    snap: PortfolioSnapshot,
    meta_by_sec: Mapping[str, Mapping[str, Any]],
) -> PortfolioSnapshotResponse:
    total = sum((p.weight_pct for p in snap.positions if p.weight_pct is not None), Decimal("0"))
    positions_view = [
        PortfolioPositionView(
            security_id=p.security_id,
            symbol=str(meta_by_sec.get(p.security_id, {}).get("symbol") or _symbol_from_security_id(p.security_id)),
            issuer_id=p.issuer_id,
            company_name=meta_by_sec.get(p.security_id, {}).get("company_name"),
            weight_pct=str(p.weight_pct) if p.weight_pct is not None else None,
            is_watchlist=meta_by_sec.get(p.security_id, {}).get("is_watchlist", p.weight_pct is None),
            holding_thesis=meta_by_sec.get(p.security_id, {}).get("holding_thesis"),
        )
        for p in snap.positions
    ]
    return PortfolioSnapshotResponse(
        account_id=snap.account_id,
        mode=snap.mode,
        version=snap.version,
        recorded_at=snap.recorded_at.isoformat(),
        effective_at=snap.effective_at.isoformat(),
        input_weight_pct=str(total),
        unallocated_pct=str(Decimal("100") - total),
        positions=positions_view,
    )


def save_account_portfolio_snapshot(
    repo: JsonDocumentRepository[Any],
    account_id: str,
    request: PortfolioPutRequest,
    *,
    now_dt: datetime,
    resolve_symbol_fn: Callable[[str], tuple[str | None, str | None]],
) -> PortfolioSnapshotResponse:
    """Persist a new immutable portfolio version with optimistic concurrency (`expected_version`)."""
    recorded_at = now_dt if now_dt.tzinfo is not None else now_dt.replace(tzinfo=timezone.utc)
    effective_at = parse_iso_datetime(request.effective_at, default=recorded_at)

    head_key = _portfolio_head_key(account_id, request.mode)
    existing_head = repo.get(head_key)
    current_ver = int(existing_head["version"]) if isinstance(existing_head, Mapping) else 0
    current_repo_ver = repo.version(head_key)

    if request.expected_version is not None:
        if request.expected_version != current_ver:
            from .storage import StorageConflictError

            raise StorageConflictError(
                f"Portfolio version conflict: expected v{request.expected_version}, current is v{current_ver}."
            )
    elif current_ver > 0:
        from .storage import StorageConflictError

        raise StorageConflictError(
            f"expected_version is required to update existing v{current_ver} {request.mode} portfolio."
        )

    next_ver = current_ver + 1
    domain_positions: list[Position] = []
    stored_positions: list[dict[str, Any]] = []
    meta_map: dict[str, dict[str, Any]] = {}

    for item in request.positions:
        sec_id = _norm_security_id(item.symbol, item.security_id)
        sym = (item.symbol or _symbol_from_security_id(sec_id)).strip().upper()
        iss_id = cik10(item.issuer_id) if (item.issuer_id and item.issuer_id.strip()) else None
        comp_name = item.company_name.strip() if (item.company_name and item.company_name.strip()) else None
        if iss_id is None or comp_name is None:
            resolved_cik, resolved_name = resolve_symbol_fn(sym)
            if iss_id is None and resolved_cik:
                iss_id = resolved_cik
            if comp_name is None and resolved_name:
                comp_name = resolved_name
        w_val: str | None = item.weight_pct.strip() if (item.weight_pct is not None and item.weight_pct.strip() != "") else None
        is_watchlist = item.is_watchlist if item.is_watchlist is not None else w_val is None
        if is_watchlist and w_val is not None:
            raise ValueError("A watchlist entry cannot have a portfolio weight.")
        pos_obj = Position(security_id=sec_id, issuer_id=iss_id, weight_pct=w_val)
        domain_positions.append(pos_obj)
        thesis = item.holding_thesis.strip() if (item.holding_thesis and item.holding_thesis.strip()) else None
        stored_positions.append(
            {
                "security_id": pos_obj.security_id,
                "symbol": sym,
                "issuer_id": pos_obj.issuer_id,
                "company_name": comp_name,
                "weight_pct": str(pos_obj.weight_pct) if pos_obj.weight_pct is not None else None,
                "holding_thesis": thesis,
                "is_watchlist": is_watchlist,
            }
        )
        meta_map[pos_obj.security_id] = {
            "symbol": sym,
            "company_name": comp_name,
            "holding_thesis": thesis,
            "is_watchlist": is_watchlist,
        }

    snap = PortfolioSnapshot(
        account_id=account_id,
        mode=request.mode,
        version=next_ver,
        recorded_at=recorded_at,
        effective_at=effective_at,
        positions=tuple(domain_positions),
    )

    version_doc = {
        "account_id": account_id,
        "mode": request.mode,
        "version": next_ver,
        "recorded_at": recorded_at.isoformat(),
        "effective_at": effective_at.isoformat(),
        "positions": stored_positions,
    }
    head_doc = {
        "account_id": account_id,
        "mode": request.mode,
        "version": next_ver,
        "updated_at": recorded_at.isoformat(),
    }
    if current_repo_ver is None:
        repo.put(head_key, head_doc)
    else:
        repo.put(head_key, head_doc, expected_version=current_repo_ver)
    repo.put(_portfolio_version_key(account_id, request.mode, next_ver), version_doc)
    return _snapshot_to_response(snap, meta_map)


# ---------------------------------------------------------------------------
# Readthrough Evaluation, Replay Exposure & Inbox Projection
# ---------------------------------------------------------------------------


def _load_latest_readthrough_records(
    readthrough_repo: JsonDocumentRepository[Any],
    *,
    supplier_cik: str | None = None,
) -> list[tuple[Readthrough, Relationship, RuleEvaluation, dict[str, Any]]]:
    by_signal: dict[str, tuple[int, Readthrough, Relationship, RuleEvaluation, dict[str, Any]]] = {}
    sup_norm = cik10(supplier_cik) if supplier_cik else None
    for _k, val in readthrough_repo.items():
        if not isinstance(val, Mapping) or "signal_id" not in val:
            continue
        if sup_norm and cik10(str(val.get("supplier_cik", ""))) != sup_norm:
            continue
        sig, rel, ev, meta = _reconstruct_readthrough_evaluation(val)
        ver = int(meta["version"])
        prev = by_signal.get(sig.signal_id)
        if prev is None or ver > prev[0]:
            by_signal[sig.signal_id] = (ver, sig, rel, ev, meta)
    out = [(item[1], item[2], item[3], item[4]) for item in by_signal.values()]
    out.sort(key=lambda r: (r[3]["effective_at"], r[0].signal_id), reverse=True)
    return out


def _load_trusted_account_diagnostics(
    diag_repo: JsonDocumentRepository[Any],
    *,
    account_id: str,
    mode: Mode,
) -> tuple[list[Diagnostic], list[RuleEvaluation]]:
    diags: list[Diagnostic] = []
    evals: list[RuleEvaluation] = []
    for _k, val in account_items(diag_repo, account_id):
        if not isinstance(val, Mapping) or val.get("account_id") != account_id or val.get("mode") != mode:
            continue
        sources: list[PortfolioEvidence] = []
        for s in val.get("sources") or ():
            sources.append(
                PortfolioEvidence(
                    ref_id=str(s["ref_id"]),
                    source_id=str(s["source_id"]),
                    location=str(s["location"]),
                    public_at=parse_iso_datetime(str(s["public_at"])),
                    known_at=parse_iso_datetime(str(s["known_at"])),
                    mode=mode,
                    owner_account_id=str(s["owner_account_id"]) if s.get("owner_account_id") else None,
                    research_allowed=bool(s.get("research_allowed", False)),
                    display_allowed=bool(s.get("display_allowed", False)),
                    verified=bool(s.get("verified", False)),
                    invalidated_at=parse_iso_datetime(str(s["invalidated_at"])) if s.get("invalidated_at") else None,
                    subject_entity_id=str(s["subject_entity_id"]) if s.get("subject_entity_id") else None,
                )
            )
        diag = Diagnostic(
            event_id=str(val["event_id"]),
            scope=str(val.get("scope", "issuer")),  # type: ignore[arg-type]
            subject_id=str(val["subject_id"]),
            mode=mode,
            version=int(val.get("version", 1)),
            known_at=parse_iso_datetime(str(val["known_at"])),
            effective_at=parse_iso_datetime(str(val["effective_at"])),
            checked=bool(val["checked"]),
            red_flag=bool(val["red_flag"]),
            owner_account_id=account_id,
            evidence_refs=tuple(str(r) for r in (val.get("evidence_refs") or ())),
        )
        diags.append(diag)
        evals.append(
            RuleEvaluation(
                diag,
                str(val.get("rule_id", diag.event_id)),
                str(val.get("rule_version", "1")),
                str(val.get("rule", "Verified diagnostic rule.")),
                tuple(sources),
            )
        )
    return diags, evals


def _build_capex_observation(
    inp: SupplyChainCapexAnchorInput,
    *,
    as_of: datetime,
) -> tuple[CapexObservation | None, str | None]:
    content = inp.content
    ev = Evidence(
        cik=inp.cik,
        accession=inp.accession,
        filed_date=date.fromisoformat(inp.filed_date),
        accepted_at=parse_iso_datetime(inp.accepted_at) if inp.accepted_at else None,
        source_url=inp.source_url,
        content=content,
        content_sha256=sha256(content.encode("utf-8")).hexdigest(),
        start=inp.start,
        end=inp.end,
        quote=inp.quote,
        research_allowed=inp.research_allowed,
        display_allowed=inp.display_allowed,
        form=inp.form,
        is_simulated=inp.is_simulated,
    )
    err = ev.check(as_of)
    if err:
        return None, err
    cal_ev: Evidence | None = None
    if inp.calendar_anchor is not None:
        ca = inp.calendar_anchor
        cal_ev = Evidence(
            cik=ca.cik,
            accession=ca.accession,
            filed_date=date.fromisoformat(ca.filed_date),
            accepted_at=parse_iso_datetime(ca.accepted_at) if ca.accepted_at else None,
            source_url=ca.source_url,
            content=ca.content,
            content_sha256=sha256(ca.content.encode("utf-8")).hexdigest(),
            start=ca.start,
            end=ca.end,
            quote=ca.quote,
            research_allowed=ca.research_allowed,
            display_allowed=ca.display_allowed,
            form=ca.form,
            is_simulated=ca.is_simulated,
        )
        cal_err = cal_ev.check(as_of)
        if cal_err:
            return None, cal_err
    obs = capex_from_annual_statement(
        ev,
        fiscal_year=inp.fiscal_year,
        period_start=date.fromisoformat(inp.period_start),
        period_end=date.fromisoformat(inp.period_end),
        reporting_currency=inp.reporting_currency,
        as_of=as_of,
        calendar_evidence=cal_ev,
    )
    if obs is None:
        return None, "capex_statement_unverified"
    return obs, None


def evaluate_and_store_readthrough(
    *,
    request: SupplyChainEvaluateRequest,
    relations_repo: JsonDocumentRepository[Any],
    readthrough_repo: JsonDocumentRepository[Any],
    as_of: datetime,
    symbol_by_cik_fn: Callable[[str], str | None],
) -> tuple[SupplyChainReadthroughView | None, list[str], dict[str, Any] | None]:
    sup_cik = cik10(request.supplier_cik)
    cust_cik = cik10(request.customer_cik)
    matching_rels: list[Relationship] = []
    rel_meta_by_acc: dict[str, dict[str, Any]] = {}
    for _k, val in relations_repo.items():
        if not isinstance(val, Mapping):
            continue
        if cik10(str(val.get("supplier_cik", "0"))) != sup_cik or cik10(str(val.get("customer_cik", "0"))) != cust_cik:
            continue
        if str(val.get("product", "")) != request.product:
            continue
        rel, m = deserialize_relationship(val)
        matching_rels.append(rel)
        rel_meta_by_acc[rel.evidence.accession] = m

    if not matching_rels:
        return None, ["named_relation_missing"], None

    prev_obs, prev_err = _build_capex_observation(request.previous, as_of=as_of)
    if prev_obs is None:
        return None, [prev_err or "previous_capex_unverified"], None
    curr_obs, curr_err = _build_capex_observation(request.current, as_of=as_of)
    if curr_obs is None:
        return None, [curr_err or "current_capex_unverified"], None

    res = evaluate_readthrough(
        supplier_cik=sup_cik,
        customer_cik=cust_cik,
        product=request.product,
        relations=matching_rels,
        coverage=[],
        previous=prev_obs,
        current=curr_obs,
        as_of=as_of,
    )
    if res.gaps or res.readthrough is None:
        return None, list(res.gaps) or ["readthrough_evaluation_failed"], None

    signal = res.readthrough
    trusted_rel = signal.original_relationship or matching_rels[0]
    existing_versions = [
        int(v["version"])
        for _k, v in readthrough_repo.items()
        if isinstance(v, Mapping) and v.get("signal_id") == signal.signal_id
    ]
    next_ver = (max(existing_versions) + 1) if existing_versions else 1
    active = not request.retract

    sup_sym = request.supplier_symbol or symbol_by_cik_fn(sup_cik) or rel_meta_by_acc.get(trusted_rel.evidence.accession, {}).get("supplier_symbol")
    cust_sym = request.customer_symbol or symbol_by_cik_fn(cust_cik) or rel_meta_by_acc.get(trusted_rel.evidence.accession, {}).get("customer_symbol")

    base_eval = portfolio_factor_from_readthrough(
        signal,
        version=next_ver,
        recorded_at=as_of,
        trusted_relation=trusted_rel,
    )
    stored_doc = serialize_readthrough_record(
        signal,
        trusted_relation=trusted_rel,
        evaluation=base_eval,
        version=next_ver,
        active=active,
        recorded_at=as_of,
        supplier_symbol=sup_sym,
        customer_symbol=cust_sym,
    )
    readthrough_repo.put(f"{signal.signal_id}:v{next_ver}", stored_doc)
    _, _, _, meta = _reconstruct_readthrough_evaluation(stored_doc)
    view = readthrough_to_view(signal, meta=meta)
    return view, [], stored_doc


def compute_account_portfolio_exposure(
    *,
    account_id: str,
    mode: Mode,
    as_of: datetime,
    portfolio_repo: JsonDocumentRepository[Any],
    diag_repo: JsonDocumentRepository[Any],
    readthrough_repo: JsonDocumentRepository[Any],
) -> PortfolioExposureResponse:
    snapshots, meta_by_sec = load_account_portfolio_snapshots(portfolio_repo, account_id, mode, metadata_as_of=as_of)
    eligible = [s for s in snapshots if s.recorded_at <= as_of and s.effective_at <= as_of]
    if not eligible:
        return PortfolioExposureResponse(
            account_id=account_id,
            mode=mode,
            has_snapshot=False,
            as_of=as_of.isoformat(),
            portfolio_version=0,
            input_weight_pct="0",
            checked_pct="0",
            unknown_pct="0",
            unallocated_pct="100",
            red_flag_pct="0",
            factor_exposures=[],
            positions=[],
        )

    diags, diag_evals = _load_trusted_account_diagnostics(diag_repo, account_id=account_id, mode=mode)
    # Build FactorLink versions across all stored readthrough versions up to as_of
    factor_links: list[FactorLink] = []
    factor_evals: list[RuleEvaluation] = []
    latest_view_by_factor: dict[str, SupplyChainReadthroughView] = {}

    all_records: list[tuple[int, Readthrough, RuleEvaluation, dict[str, Any]]] = []
    for _k, val in readthrough_repo.items():
        if not isinstance(val, Mapping) or "signal_id" not in val:
            continue
        sig, _rel, ev, meta = _reconstruct_readthrough_evaluation(val)
        obs = ev.observation
        assert isinstance(obs, FactorLink)
        if mode != "real" and obs.mode != mode:
            # Supply-chain SEC facts are real; clone link mode safely if replaying simulation portfolio
            obs_sim = FactorLink(
                event_id=obs.event_id,
                scope=obs.scope,
                subject_id=obs.subject_id,
                mode=mode,
                version=obs.version,
                known_at=obs.known_at,
                effective_at=obs.effective_at,
                factor_id=obs.factor_id,
                active=obs.active,
                evidence_refs=obs.evidence_refs,
                owner_account_id=obs.owner_account_id,
            )
            srcs_sim = tuple(
                PortfolioEvidence(
                    ref_id=s.ref_id,
                    source_id=s.source_id,
                    location=s.location,
                    public_at=s.public_at,
                    known_at=s.known_at,
                    mode=mode,
                    owner_account_id=s.owner_account_id,
                    research_allowed=s.research_allowed,
                    display_allowed=s.display_allowed,
                    verified=s.verified,
                    invalidated_at=s.invalidated_at,
                    subject_entity_id=s.subject_entity_id,
                )
                for s in ev.sources
            )
            ev = RuleEvaluation(obs_sim, ev.rule_id, ev.rule_version, ev.rule, srcs_sim)
            obs = obs_sim
        all_records.append((int(meta["version"]), sig, ev, meta))
        factor_links.append(obs)
        factor_evals.append(ev)

    all_records.sort(key=lambda r: r[0])
    for _ver, sig, ev, meta in all_records:
        obs = ev.observation
        assert isinstance(obs, FactorLink)
        if obs.known_at <= as_of and obs.effective_at <= as_of:
            latest_view_by_factor[obs.factor_id] = readthrough_to_view(sig, meta=meta)

    exposure: Exposure = calculate_exposure(
        account_id,
        mode,
        as_of,
        eligible,
        diagnostics=diags,
        factor_links=factor_links,
        trusted_evaluations=[*diag_evals, *factor_evals],
    )

    pos_views: list[PositionExposureView] = []
    sec_by_factor: dict[str, list[str]] = {}
    for pe in exposure.position_exposures:
        p = pe.position
        m = meta_by_sec.get(p.security_id, {})
        fids = sorted(pe.factor_evidence.keys())
        for fid in fids:
            sec_by_factor.setdefault(fid, []).append(p.security_id)
        pos_views.append(
            PositionExposureView(
                security_id=p.security_id,
                symbol=str(m.get("symbol") or _symbol_from_security_id(p.security_id)),
                issuer_id=p.issuer_id,
                company_name=m.get("company_name"),
                weight_pct=str(p.weight_pct) if p.weight_pct is not None else None,
                is_watchlist=m.get("is_watchlist", p.weight_pct is None),
                holding_thesis=m.get("holding_thesis"),
                checked=pe.checked,
                red_flag=pe.red,
                diagnostic_evidence_refs=list(pe.diagnostic_evidence),
                factor_ids=fids,
                factor_evidence_refs={fid: list(refs) for fid, refs in pe.factor_evidence.items()},
                evidence_gaps=list(pe.evidence_gaps),
            )
        )

    factor_summaries = [
        FactorExposureSummaryView(
            factor_id=fid,
            weight_pct=str(w_dec),
            affected_security_ids=sec_by_factor.get(fid, []),
            readthrough=latest_view_by_factor.get(fid),
        )
        for fid, w_dec in exposure.factor_pct.items()
    ]

    return PortfolioExposureResponse(
        account_id=exposure.account_id,
        mode=exposure.mode,
        has_snapshot=True,
        as_of=exposure.as_of.isoformat(),
        portfolio_version=exposure.portfolio_version,
        input_weight_pct=str(exposure.input_weight_pct),
        checked_pct=str(exposure.checked_pct),
        unknown_pct=str(exposure.unknown_pct),
        unallocated_pct=str(exposure.unallocated_pct),
        red_flag_pct=str(exposure.red_flag_pct),
        factor_exposures=factor_summaries,
        positions=pos_views,
    )


def build_supply_chain_inbox_item(
    *,
    account_id: str,
    readthrough_view: SupplyChainReadthroughView,
    affected_weight_pct: str,
    affected_security_ids: list[str],
    affected_holding_theses: list[str] | None = None,
) -> ChangeInboxItem:
    sup_label = readthrough_view.supplier_symbol or readthrough_view.supplier_cik
    cust_label = readthrough_view.customer_symbol or readthrough_view.customer_cik
    thread_key = f"supply_chain:{readthrough_view.signal_id}"

    if not readthrough_view.active:
        impact: InboxImpactLevel = "low"
        direction = "neutral"
        headline = f"[{sup_label}] 供应链客户支出风险提示已撤回/下降（{cust_label}）"
        summary = (
            f"原关联客户 {cust_label} 对「{readthrough_view.product}」的支出因子已撤回/失效（{readthrough_view.period_end}），"
            f"当前影响实盘持仓 {affected_weight_pct}%（{'、'.join(affected_security_ids)}）的已确认风险敞口已解除。"
        )
    else:
        chg_pct = Decimal(readthrough_view.change_percent) if readthrough_view.change_percent is not None else Decimal("0")
        impact = "high" if abs(chg_pct) >= Decimal("15") or Decimal(affected_weight_pct) >= Decimal("20") else "medium"
        if readthrough_view.change.startswith("-"):
            direction = "negative"
        elif Decimal(readthrough_view.change) > 0:
            direction = "positive"
        else:
            direction = "neutral"
        pct_text = f"{readthrough_view.change_percent}%" if readthrough_view.change_percent is not None else readthrough_view.change
        headline = (
            f"[{sup_label}] 影响 {affected_weight_pct}% 持仓：客户 {cust_label} {readthrough_view.product} CapEx 变动 {pct_text}"
        )
        summary = (
            f"客户 {cust_label} 披露对「{readthrough_view.product}」的 CapEx ({readthrough_view.kind}) 从 "
            f"{readthrough_view.previous_amount} 变为 {readthrough_view.current_amount} {readthrough_view.currency} {readthrough_view.unit}"
            f"（变化 {readthrough_view.change} / {pct_text}）。涉及实盘持仓 {', '.join(affected_security_ids)}（合计 {affected_weight_pct}%）。"
            f"注意：采购份额、利润与股价影响仍需独立证据。"
        )

    return ChangeInboxItem(
        account_id=account_id,
        cik=readthrough_view.supplier_cik,
        symbol=readthrough_view.supplier_symbol,
        company_name=sup_label,
        source_channel="supply_chain_readthrough",
        event_thread_key=thread_key,
        accession=readthrough_view.evidence_quotes[2].accession if len(readthrough_view.evidence_quotes) >= 3 else None,
        headline=headline[:400],
        summary=summary[:4000],
        impact_level=impact,
        direction=direction,
        affected_pillars=["growth", "risk"],
        scorecard_diff={
            "supply_chain_readthrough": {
                **readthrough_view.model_dump(mode="json"),
                "affected_weight_pct": affected_weight_pct,
                "affected_security_ids": affected_security_ids,
                "affected_holding_theses": affected_holding_theses or [],
                "portfolio_url": "/portfolio",
            }
        },
        disclosed_at=readthrough_view.effective_at[:10],
        report_date=readthrough_view.period_end,
        fiscal_period_key=f"{readthrough_view.period_start}..{readthrough_view.period_end}",
    )
