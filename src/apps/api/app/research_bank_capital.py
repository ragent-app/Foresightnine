"""Evidence-bound bank capital bridge. Scenario results are illustrations, not approvals."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import json
import re
from pathlib import Path
from decimal import Decimal, InvalidOperation

from .research_continuous import CompanyFactBundleRef
from .research_operating_types import OperatingComponent, OperatingReview


def _number(value: object) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        result = Decimal(str(value))
        return result if result.is_finite() else None
    except (InvalidOperation, ValueError):
        return None


def _date(value: str) -> date | None:
    try:
        return date.fromisoformat(value[:10])
    except (TypeError, ValueError):
        return None


@dataclass(frozen=True)
class CapitalRequirement:
    entity_id: str  # Exact regulated reporting entity, not merely a ticker.
    basis: str  # e.g. standardized; must match the actual ratio.
    effective_from: str
    effective_to: str  # inclusive; do not infer open-ended validity
    published_at: str
    total_pct: str
    components_pct: dict[str, str]  # non-overlapping components already included in total
    source: str  # public source and table/row locator


@dataclass(frozen=True)
class CapitalActual:
    entity_id: str
    basis: str
    period_end: str
    pct: str
    source: str  # accession and row/column locator


@dataclass(frozen=True)
class CapitalScenario:
    name: str  # base or stress
    entity_id: str
    basis: str
    start_period_end: str
    end_period: str
    currency: str
    starting_cet1: str
    starting_tbv: str
    starting_rwa: str
    income: str
    dividends: str
    buybacks: str
    cet1_adjustment: str
    tbv_adjustment: str
    ending_rwa: str
    ending_shares: str
    source: str  # input evidence and explicit assumptions
    cet1_adjustment_explanation: str = ""
    tbv_adjustment_explanation: str = ""
    amount_scale: str = "1"
    share_scale: str = "1"


def bank_capital_review(bundle: CompanyFactBundleRef, *, actual: CapitalActual | None = None,
                        requirement: CapitalRequirement | None = None,
                        scenarios: tuple[CapitalScenario, ...] = ()) -> OperatingReview:
    """Calculate only evidence-qualified buffers and separately bridge CET1 and TBV.

    Caller is responsible for selecting source records visible at the cutoff. The
    requirement must also have been published by the bundle's disclosure time.
    Scenario values are amounts in one currency and shares in matching scale.
    """
    gaps: list[str] = []
    components: list[OperatingComponent] = []
    watch = ['核对下期实际资本、风险加权资产、利润及分派，并复核监管要求。']
    def add(key: str, label: str, value: Decimal, unit: str, formula: str, sources: list[str]) -> None:
        components.append(OperatingComponent(key=key, label=label, value=str(value), unit=unit, formula=formula, sources=sources))

    period = _date(bundle.period_end_date)
    available = _date(bundle.disclosed_at)
    pct = _number(actual.pct) if actual else None
    if actual and pct is not None and pct >= 0 and actual.source and bundle.accession in actual.source and actual.period_end == bundle.period_end_date and actual.entity_id == bundle.entity_id and actual.basis == 'standardized':
        # A separate record cannot silently contradict the selected bundle.
        selected = _number(bundle.cet1_pct)
        if selected is not None and selected != pct:
            gaps.append('实际 CET1 与研究数据包冲突。')
            actual_ok = False
        else:
            actual_ok = True
            add('cet1_pct', '实际 CET1 比率', pct, '%', '报告的实际比率', [actual.source])
    else:
        actual_ok = False
        gaps.append('缺少绑定申报号、报告期、监管主体及口径的实际 CET1。')

    req_pct = _number(requirement.total_pct) if requirement else None
    pieces = [_number(v) for v in requirement.components_pct.values()] if requirement else []
    req_ok = bool(requirement and actual_ok and requirement.entity_id == actual.entity_id
                  and requirement.basis == actual.basis and requirement.source and period and available
                  and _date(requirement.effective_from) and _date(requirement.effective_to)
                  and _date(requirement.effective_from) <= period <= _date(requirement.effective_to)
                  and _date(requirement.published_at) and (_date(requirement.published_at) < available
                       or (_date(requirement.published_at) == available and bundle.accession in requirement.source))
                  and req_pct is not None and req_pct > 0 and pieces
                  and {"minimum", "scb", "gsib"} <= requirement.components_pct.keys()
                  and requirement.components_pct.keys() <= {"minimum", "scb", "gsib", "countercyclical"}
                  and all(p is not None and p >= 0 for p in pieces)
                  and sum(pieces, Decimal(0)) == req_pct)
    buffer = None
    if req_ok:
        buffer = (pct - req_pct) * 100
        add('cet1_requirement_pct', '当期适用总要求', req_pct, '%', '非重叠要求组成之和', [requirement.source])
        add('cet1_buffer_bps', '实际 CET1 距离总要求', buffer, 'bps', '(实际比率 − 当期适用总要求) × 100', [actual.source, requirement.source])
    else:
        gaps.append('缺少同主体、同口径、当期生效且已公布的完整资本要求或其非重叠组成。')

    if not scenarios:
        gaps.append('仅凭当前缓冲无法判断未来分派或回购可行性；缺少基准及压力资本滚动。')
    elif len(scenarios) != 2 or {s.name for s in scenarios} != {'base', 'stress'}:
        gaps.append('须同时提供唯一的基准及压力情景。')
    else:
        projected: dict[str, tuple[Decimal, Decimal, Decimal]] = {}
        base, stress = sorted(scenarios, key=lambda s: s.name)
        same_start = all(getattr(base, k) == getattr(stress, k) for k in ('entity_id', 'basis', 'start_period_end', 'end_period', 'currency', 'starting_cet1', 'starting_tbv', 'starting_rwa', 'amount_scale', 'share_scale'))
        for scenario in scenarios:
            vals = [_number(getattr(scenario, k)) for k in ('starting_cet1', 'starting_tbv', 'starting_rwa', 'income', 'dividends', 'buybacks', 'cet1_adjustment', 'tbv_adjustment', 'ending_rwa', 'ending_shares')]
            if (not req_ok or not same_start or scenario.entity_id != actual.entity_id or scenario.basis != actual.basis
                or scenario.start_period_end != bundle.period_end_date or not re.fullmatch(r'[A-Z]{3}', scenario.currency) or not scenario.source.strip()
                or not _date(scenario.end_period) or _date(scenario.end_period) <= period
                or not _date(requirement.effective_from) <= _date(scenario.end_period) <= _date(requirement.effective_to)
                or any(v is None for v in vals)):
                gaps.append(f'{scenario.name} 情景缺少可比输入、资本要求或来源。')
                continue
            cet1, tbv, rwa, income, div, buy, cadj, tadj, end_rwa, shares = vals
            amount_scale, share_scale = _number(scenario.amount_scale), _number(scenario.share_scale)
            if amount_scale is None or share_scale is None or amount_scale <= 0 or share_scale <= 0:
                gaps.append(f'{scenario.name} 金额或股数单位比例无效。')
                continue
            if cet1 <= 0 or tbv <= 0 or rwa <= 0 or end_rwa <= 0 or shares <= 0 or div < 0 or buy < 0:
                gaps.append(f'{scenario.name} 情景金额或分母无效。')
                continue
            if (cadj and not scenario.cet1_adjustment_explanation) or (tadj and not scenario.tbv_adjustment_explanation):
                gaps.append(f'{scenario.name} 资本或有形净资产调整缺少解释。')
                continue
            # CET1 ratio and disclosed ratio may differ due to reporting rounding.
            if abs(cet1 / rwa * 100 - pct) > Decimal('0.05'):
                gaps.append(f'{scenario.name} 起始资本与实际 CET1 比率不一致。')
                continue
            if income < div + buy:
                gaps.append(f'{scenario.name} 盈利不足以支持假设分派；不认证分派。')
                continue
            end_cet1 = cet1 + income - div - buy + cadj
            end_tbv = tbv + income - div - buy + tadj
            if end_cet1 <= 0 or end_tbv <= 0:
                gaps.append(f'{scenario.name} 期末资本或有形净资产非正。')
                continue
            projected[scenario.name] = (end_cet1 / end_rwa * 100, end_tbv * amount_scale / (shares * share_scale), end_cet1 * amount_scale)
        if len(projected) == 2 and (projected['stress'][0] > projected['base'][0] or projected['stress'][1] > projected['base'][1]):
            gaps.append('压力情景的资本比率或每股有形净资产高于基准，无法作为下行情景。')
            projected.clear()
        if len(projected) == 2:
            for scenario in scenarios:
                ratio, tbvps, capital = projected[scenario.name]
                sources = [actual.source, requirement.source, scenario.source]
                add(f'{scenario.name}_cet1', f'{scenario.name} 期末 CET1', capital, scenario.currency, '期初 CET1 + 利润 − 股息 − 回购 + 资本调整；金额单位倍数 ' + scenario.amount_scale, sources)
                add(f'{scenario.name}_tbvps', f'{scenario.name} 期末每股有形净资产', tbvps, f'{scenario.currency}/share', '(期初有形净资产 + 利润 − 股息 − 回购 + 有形净资产调整) × 金额单位倍数 / (期末股数 × 股数单位倍数)', sources)
                add(f'{scenario.name}_buffer_bps', f'{scenario.name} 资本缓冲', (ratio - req_pct) * 100, 'bps', '(期末 CET1 / 期末 RWA × 100 − 适用要求) × 100', sources)
                if ratio < req_pct:
                    gaps.append(f'{scenario.name} 低于假设的适用总要求；不可认证假设分派。')
            gaps.append('情景是条件试算，未核对其他监管限制、资本规划或分派许可。')
    interpretation = 'capital_constraint' if buffer is not None and buffer <= 0 else 'capital_headroom' if buffer is not None else 'unresolved'
    return OperatingReview(method='bank_capital_v1', period_end=bundle.period_end_date,
        status='partial' if components else 'unavailable', interpretation=interpretation,
        summary=f'当期 CET1 {pct}%、适用要求 {req_pct}%，差额 {buffer:+} 个基点。未来分派仍需完整情景与监管核查。' if buffer is not None else '资本要求或实际比率证据不足，无法计算当期缓冲。',
        source_ids=list(dict.fromkeys([*bundle.source_ids, *([f'sec:{bundle.cik}:{bundle.accession}'] if actual_ok else []), *([requirement.source] if req_ok else []), *[s.source for s in scenarios if s.source]])),
        components=components, alternatives=['资本要求或监管主体变化可能改变缓冲；比率不等于可分派资金。'], gaps=gaps, watch=watch)


def bank_review_from_disclosure(bundle: CompanyFactBundleRef, disclosure: object, cutoff: date) -> OperatingReview:
    """Adapt a verified consolidated periodic-table cell; never carry an older filing forward.

    No regulator requirement is inferred from the legacy minimum field, whose
    composition and effective period are not captured by the disclosure schema.
    """
    actual = None
    period = getattr(disclosure, 'period_end_date', None)
    accession = getattr(disclosure, 'periodic_accession', None)
    filed = _date(getattr(disclosure, 'periodic_filed_at', None))
    cik = str(getattr(disclosure, 'cik', ''))
    if (cik.isdecimal() and bundle.cik.isdecimal() and int(cik) == int(bundle.cik)
        and bundle.accession == accession and bundle.period_end_date == period
        and bundle.form_type in ('10-Q', '10-K') and filed and filed < cutoff
        and getattr(disclosure, 'cet1_standardized_source', None) == '10q_final'):
        prefix = f'https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace("-", "")}/'
        candidates = []
        for evidence in getattr(disclosure, 'provenance_sources', []):
            if (evidence.get('source') != '10q_capital_table' or evidence.get('accession') != accession
                or evidence.get('period_end') != period or evidence.get('scope') != 'consolidated'
                or evidence.get('approach') != 'standardized' or not str(evidence.get('url', '')).startswith(prefix)
                or not re.fullmatch(r"[0-9a-fA-F]{64}", str(evidence.get("content_sha256", "")))
                or not all(evidence.get(k) for k in ('row', 'column', 'raw_value'))):
                continue
            raw = str(evidence['raw_value']).strip()
            if not raw.endswith('%') or _number(raw[:-1]) != _number(getattr(disclosure, 'cet1_standardized_pct', None)):
                continue
            candidates.append(evidence)
        if len(candidates) == 1:
            evidence = candidates[0]
            source = (f"{accession} {evidence['url']} — {evidence['row']}, {evidence['column']}"
                      f" (sha256={evidence['content_sha256']})")
            actual = CapitalActual(bundle.entity_id, 'standardized', period, str(disclosure.cet1_standardized_pct), source)
    requirement = None
    if actual:
        # A sparse, reviewable evidence index; it is not a comprehensive feed.
        path = Path(__file__).with_name('bank_capital_requirements.json')
        try:
            records = json.loads(path.read_text(encoding='utf-8'))['records']
            matches = [r for r in records if str(r['cik']).isdecimal() and int(r['cik']) == int(cik)
                       and r['basis'] == actual.basis and _date(r['effective_from']) <= _date(period) <= _date(r['effective_to'])
                       and _date(r['published_at']) < cutoff]
            if len(matches) == 1:
                record = matches[0]
                requirement = CapitalRequirement(entity_id=bundle.entity_id, basis=record['basis'],
                    effective_from=record['effective_from'], effective_to=record['effective_to'],
                    published_at=record['published_at'], total_pct=record['total_pct'],
                    components_pct=record['components_pct'], source=record['source'])
        except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
            pass
    return bank_capital_review(bundle, actual=actual, requirement=requirement)
