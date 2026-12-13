"""Review each goal using authorized, version-bound evidence. Never promote notes into market data."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import re

from .research_continuous import ContinuousResearchSnapshot, _assess_evidence
from .research_continuous_task import GoalResult, inspect_attachment

_LABELS = {
    "revenue_ttm_usd": "近十二个月营收（美元）", "revenue_yoy_pct": "营收同比（%）",
    "operating_margin_pct": "营业利润率（%）", "roic_pct": "投入资本回报率（%）",
    "eps_ttm_usd": "每股收益（美元）", "ebitda": "EBITDA",
    "fcf_per_share_ttm_usd": "近十二个月每股自由现金流（美元）",
    "dividends_per_share_annual_usd": "年度每股股息（美元）",
}
# A row must identify one issuer, end date, period basis, metric, unit and amount.
_ROW = re.compile(
    r"(?P<symbol>[A-Z][A-Z0-9.-]{0,9})\s+(?P<end>\d{4}-\d{2}-\d{2})\s+"
    r"(?P<metric>TTM FCF per share|TTM free cash flow per share|近十二个月每股自由现金流|"
    r"annual dividends? per share|年度每股股息|TTM DPS|TTM revenue|近十二个月营收)"
    r"\s*[:：=]?\s*(?:USD|美元)\s*(?P<value>-?\d{1,18}(?:\.\d{1,9})?)", re.I)


def _rows(task, sources):
    records = defaultdict(list)
    selected = task.controls.selected_source_ids
    cutoff = datetime.fromisoformat(task.as_of.replace("Z", "+00:00"))
    for ref in task.attachments:
        source = sources.get(ref.source_id)
        if (source is None or ref.source_id not in task.source_ids
                or (selected is not None and ref.source_id not in selected)
                or ref.sha256 != source.content_sha256 or ref.status != "lead"
                or inspect_attachment(source, task.symbols, cutoff, task.goal).status != "lead"):
            continue
        for part in re.finditer(r"[^;；。\r\n]+", source.text):
            row = _ROW.fullmatch(part.group().strip())
            if not row or row["symbol"].upper() not in task.symbols:
                continue
            try:
                end = date.fromisoformat(row["end"])
            except ValueError:
                continue
            if not source.published_at or end > min(cutoff.date(), source.published_at.date()):
                continue
            label = row["metric"].lower()
            key = ("revenue_ttm_usd" if "营收" in label or "revenue" in label else
                   "fcf_per_share_ttm_usd" if any(x in label for x in ("fcf", "cash flow", "现金流")) else
                   "dividends_per_share_annual_usd")
            if key != "fcf_per_share_ttm_usd" and Decimal(row["value"]) < 0:
                continue
            records[row["symbol"].upper(), row["end"], key].append(
                (Decimal(row["value"]), ref.source_id, part.start(), part.end()))
    return records


def _revenue(bundle, months, answers, gaps):
    series = {}
    for item in bundle.operating_metrics:
        if item.name != "revenue_ttm_usd" or item.unit != "USD" or item.currency != "USD" or item.source_id not in bundle.source_ids:
            continue
        try:
            end, amount = date.fromisoformat(item.period_label), Decimal(item.value)
        except (ValueError, InvalidOperation):
            continue
        if amount.is_finite() and end.isoformat() <= bundle.period_end_date:
            series.setdefault(end, set()).add(amount)
    try:
        cursor = date.fromisoformat(bundle.period_end_date)
    except ValueError:
        cursor = None
    periods = max(1, (months + 11) // 12) if months else 1
    accepted = []
    while cursor and len(accepted) < periods and len(series.get(cursor, ())) == 1:
        accepted.append(f"{cursor} 截至该日的十二个月营收 {next(iter(series[cursor]))} 美元")
        earlier = [d for d in series if 350 <= (cursor - d).days <= 380]
        cursor = earlier[0] if len(earlier) == 1 else None
    answers.extend(reversed(accepted))
    if len(accepted) < periods:
        gaps.append(f"缺少连续可比的营收披露，已核实 {len(accepted)}/{periods} 个年度时点。")
    if months and months % 12:
        gaps.append(f"仅按年度时点列示，未取得精确覆盖 {months} 个月的营收序列。")


def review_goals(snapshot: ContinuousResearchSnapshot, sources: dict) -> ContinuousResearchSnapshot:
    task = snapshot.task
    if not task:
        return snapshot
    rows = _rows(task, sources)
    results = []
    for candidate in snapshot.candidates:
        bundle, symbol = candidate.fact_bundle, candidate.symbol
        for goal in task.goals or [task.goal]:
            answers, gaps, opposing, citations = [], [], [], []
            if goal == "facts" and task.requested_metrics:
                for key in task.requested_metrics:
                    if key == "revenue_ttm_usd":
                        _revenue(bundle, task.lookback_months, answers, gaps)
                        continue
                    value = getattr(bundle, key, None)
                    if value is None:
                        gaps.append("缺少可核实的" + _LABELS[key])
                    else:
                        answers.append(f"{bundle.period_label} · {_LABELS[key]} {value}")
                    if task.lookback_months and task.lookback_months > 12:
                        gaps.append(f"尚未核实过去 {task.lookback_months} 个月的{_LABELS[key]}序列。")
            else:
                assessment = candidate if goal == task.goal else _assess_evidence(bundle, goal, None)
                answers.extend(assessment.decisive_reasons)
                gaps.extend(assessment.missing_inputs)
                opposing.extend(assessment.counter_evidence)
                if goal == "valuation":
                    gaps.extend(assessment.verification_reasons)
                if goal == "dividend_safety":
                    gaps.append("需核对董事会分红政策及最新分派限制。")
                    if any("现金流未覆盖" in a for a in answers):
                        opposing.append("已披露的每股自由现金流低于股息，持续分派需要其他资金来源。")
            supplemental = {}
            for (ticker, end, key), group in rows.items():
                if ticker != symbol or (goal == "facts" and task.requested_metrics and key not in task.requested_metrics):
                    continue
                if goal == "dividend_safety" and key == "revenue_ttm_usd":
                    continue
                values = {v for v, *_ in group}
                for value, sid, start, stop in group:
                    citations.append({"source_id": sid, "character_start": start, "character_end": stop,
                                      "metric": key, "value": str(value), "period_end": end})
                if len(values) != 1:
                    opposing.append(f"{end} 的{_LABELS[key]}在附件间冲突，暂停采用。")
                    gaps.append("请核对附件版本和原始披露。")
                    continue
                val = next(iter(values))
                supplemental[end, key] = val
                answers.append(f"仅据用户资料，未外部核实 · {end} {_LABELS[key]} {val}")
                reported = getattr(bundle, key, None)
                if key == "revenue_ttm_usd":
                    reported = next((m.value for m in bundle.operating_metrics if m.name == key
                                     and m.period_label == end and m.unit == m.currency == "USD"), None)
                if reported is not None and end == bundle.period_end_date:
                    try:
                        if Decimal(reported) != val:
                            opposing.append(f"{end} 附件与披露的{_LABELS[key]}不一致，保留披露口径。")
                            gaps.append("请复核差异的期间、币种和修订时间。")
                    except InvalidOperation:
                        gaps.append("原披露数值格式异常。")
            if goal == "dividend_safety":
                for (end, key), cash in supplemental.items():
                    dps = supplemental.get((end, "dividends_per_share_annual_usd"))
                    if key == "fcf_per_share_ttm_usd" and dps and dps > 0:
                        answers.append(f"附件试算 · {end} 每股现金流 {cash} ÷ 每股股息 {dps} = {cash / dps:.2f} 倍。")
                        if cash < dps:
                            opposing.append("附件试算显示现金流未覆盖股息，需核查一次性项目及筹资安排。")
            if task.source_ids and not citations:
                gaps.append("所选资料未提供可核对的对应记录，请补充代码、期间、指标、币种和单位。")
            if not answers and not gaps:
                gaps.append("未取得可核实的对应数据。")
            results.append(GoalResult(symbol=symbol, goal=goal, findings=list(dict.fromkeys(answers)),
                gaps=list(dict.fromkeys(gaps)), counter_evidence=list(dict.fromkeys(opposing)),
                source_ids=list(dict.fromkeys([*bundle.source_ids, *(c["source_id"] for c in citations)])),
                citations=citations))
    return snapshot.model_copy(update={"goal_results": results})


def scenario_comparison(snapshot: ContinuousResearchSnapshot, tracking: dict[str, list[str]]) -> dict | None:
    """Offer a review of an existing comparison only if a followed alternative loses its lead."""
    from .research_continuous import _base_return
    diff = snapshot.update_diff
    if (snapshot.is_simulated or snapshot.comparison_status != "complete" or not diff
            or not diff.ranking_changed or diff.comparison_scope_changed
            or not diff.old_ranking_groups or len(diff.old_ranking_groups[0]) != 1
            or not diff.new_ranking_groups or len(diff.new_ranking_groups[0]) != 1
            or not diff.primary_driver_symbol or not diff.cumulative_decompositions
            or any(row.unresolved_reason for row in diff.cumulative_decompositions)):
        return None
    target, previous = diff.new_ranking_groups[0][0], diff.old_ranking_groups[0][0]
    if previous == target or not set(tracking.get(previous, ())) & {"holding", "watchlist", "explicit", "this_topic", "other_topic"}:
        return None
    candidates = {c.symbol: c for c in snapshot.candidates}
    if target not in candidates or previous not in candidates:
        return None
    left, right = candidates[target], candidates[previous]
    current, prior = _base_return(left), _base_return(right)
    if (current is None or prior is None or current <= prior or not left.reference_price
            or not right.reference_price or not left.reference_price.price_date
            or left.reference_price.price_date != right.reference_price.price_date):
        return None
    return {"scope": "illustrative", "candidate": target, "alternative": previous, "price_date": left.reference_price.price_date,
            "horizon_months": snapshot.horizon_months, "spread_pp": str(current - prior),
            "driver": diff.primary_driver_symbol,
            "invalid_if": "价格、经营资料或估值假设变化时重算。"}
