"""Point-in-time, attributable corporate cash-flow diagnostics.

Only SEC companyfacts are used; directional evidence does not prove a cause.
"""
from datetime import date
from decimal import Decimal, InvalidOperation

from .research_continuous_corporate import prior_day_snapshot, _select_ttm, _ttm_amount
from .research_operating_types import OperatingComponent, OperatingReview

# XBRL increase in an asset is a cash outflow, increase in a liability an inflow.
_MOVEMENTS = {
    'cash_change_receivables': ('应收账款现金贡献', -1),
    'cash_change_inventory': ('存货现金贡献', -1),
    'cash_change_payables': ('应付账款现金贡献', 1),
    'cash_change_contract_liabilities': ('合同负债现金贡献', 1),
    'cash_change_taxes': ('应付所得税现金贡献', 1),
}


def operating_cash_review(snap, cutoff: date, period_end: date) -> OperatingReview:
    if not getattr(snap, 'facts_by_line', None):
        return OperatingReview(method='corporate_cash_v1', period_end=period_end.isoformat(),
            status='unavailable', summary='缺少公司财报事实，无法拆解现金流。',
            gaps=['公司申报事实不可用。'], watch=['取得同口径的公司申报后复核。'])
    safe = prior_day_snapshot(snap, cutoff, period_end)
    components, gaps, used = [], [], set()
    cik = str(getattr(snap, 'cik', ''))

    def sources(tag, accs):
        used.update(accs)
        return [f'sec:{cik}:{acc}#{tag}' for acc in accs]

    def add(key, label, value, unit, formula, refs):
        if refs:
            components.append(OperatingComponent(key=key, label=label, value=str(value),
                                                 unit=unit, formula=formula, sources=list(dict.fromkeys(refs))))

    # Identify a unique preceding same-quarter end from revenue, not a calendar guess.
    _, _, revenue_tag = _select_ttm(safe, 'revenue', 'USD', period_end)
    rows = safe.facts_by_line.get('revenue', {}).get(revenue_tag, {}).get('USD', [])
    ends = set()
    for row in rows:
        try:
            end = date.fromisoformat(row['end'][:10])
            if 350 <= (period_end - end).days <= 380:
                ends.add(end)
        except (KeyError, TypeError, ValueError):
            pass
    prior = next(iter(ends)) if len(ends) == 1 else None
    if prior is None:
        gaps.append('无法唯一确定可比的上一年同季度期间。')

    share_restatement = False

    def pair(line, unit='USD', weighted=False):
        nonlocal share_restatement
        current, ca, tag = _select_ttm(safe, line, unit, period_end, weighted=weighted)
        if current is None or not tag or not ca or prior is None:
            return None
        previous, pa, _ = _select_ttm(safe, line, unit, prior, weighted=weighted, tag=tag)
        if previous is None or not pa:
            return None
        # Equal filing dates with different values for the same period are a
        # conflict, not an invitation to fall back to a different window.
        rows = safe.facts_by_line.get(line, {}).get(tag, {}).get(unit, [])
        seen = {}
        for row in rows:
            key = (row.get('start'), row.get('end'), row.get('filed'))
            if row.get('accn') not in set(pa + ca):
                continue
            try:
                val = Decimal(str(row.get('val')))
            except InvalidOperation:
                continue
            if key in seen and seen[key] != val:
                gaps.append(f'{line} 同日申报值冲突，无法可靠比较。')
                return None
            seen[key] = val
        if line == 'shares_diluted':
            # Compare originals and later disclosures of the same selected
            # start/end, including the constituent periods of a TTM value.
            selected = { (r.get('start'), r.get('end')) for r in rows
                         if r.get('accn') in set(pa + ca) and r.get('start') and r.get('end') }
            by_period = {}
            for row in rows:
                key = (row.get('start'), row.get('end'))
                if key not in selected:
                    continue
                try:
                    value = Decimal(str(row['val']))
                    filed = date.fromisoformat(row['filed'][:10])
                except (InvalidOperation, ValueError, TypeError, KeyError):
                    continue
                if value.is_finite() and row.get('accn'):
                    by_period.setdefault(key, []).append((filed, value, row['accn']))
            for index, (key, versions) in enumerate(sorted(by_period.items())):
                versions.sort()
                if len({entry[1] for entry in versions}) <= 1:
                    continue
                share_restatement = True
                first, last = versions[0], versions[-1]
                add(f'shares_restatement_{index}_original', f'稀释股数原值（{key[0]} 至 {key[1]}）',
                    first[1], 'shares', f'{first[0]} 申报的同期间原值', sources(tag, [first[2]]))
                add(f'shares_restatement_{index}_latest', f'稀释股数最新值（{key[0]} 至 {key[1]}）',
                    last[1], 'shares', f'{last[0]} 申报的同期间最新值', sources(tag, [last[2]]))
            if share_restatement:
                gaps.append('同期间稀释股数原值与最新值不同；重述或拆并股未核实，停止每股归因。')
        return previous, current, sources(tag, pa), sources(tag, ca), tag

    data = {key: pair(key, unit, weighted) for key, unit, weighted in (
        ('revenue', 'USD', False), ('operating_cash_flow', 'USD', False),
        ('capex', 'USD', False), ('shares_diluted', 'shares', True),
        ('net_income', 'USD', False))}
    historical_note = None
    if prior and data['operating_cash_flow']:
        earlier_ends = set()
        for row in rows:
            try:
                end = date.fromisoformat(row['end'][:10])
                if 350 <= (prior - end).days <= 380:
                    earlier_ends.add(end)
            except (KeyError, TypeError, ValueError):
                pass
        if len(earlier_ends) == 1:
            earlier_end = next(iter(earlier_ends))
            ocf_pair = data['operating_cash_flow']
            earlier, ea, tag = _select_ttm(safe, 'operating_cash_flow', 'USD', earlier_end, tag=ocf_pair[4])
            if earlier is not None and ea:
                add('operating_cash_flow_earlier', f'经营现金流（{earlier_end.isoformat()}）', earlier,
                    'USD', '同标签 TTM 报告值', sources(tag, ea))
                if earlier > ocf_pair[0] and ocf_pair[1] > ocf_pair[0]:
                    historical_note = '经营现金流先下降后回升；这只能说明历史恢复，不能证明未来或临时原因。'
                elif earlier > ocf_pair[0] > ocf_pair[1]:
                    historical_note = '经营现金流连续两次下降；历史连续承压不能单独证明未来仍将恶化。'
    labels = {'revenue': '营收', 'operating_cash_flow': '经营现金流', 'capex': '现金资本开支',
              'shares_diluted': '稀释加权平均股数', 'net_income': '净利润'}
    for key, pair_data in data.items():
        if pair_data:
            a, b, sa, sb, _ = pair_data
            unit = 'shares' if key == 'shares_diluted' else 'USD'
            add(key + '_prior', labels[key] + '（上期）', a, unit, '同口径 TTM 报告值', sa)
            add(key + '_current', labels[key] + '（本期）', b, unit, '同口径 TTM 报告值', sb)
        elif key != 'net_income':
            gaps.append(f'{labels[key]}缺少同标签、同单位的可比两期 TTM。')

    ocf, capex, shares = (data[x] for x in ('operating_cash_flow', 'capex', 'shares_diluted'))
    result_status = 'partial' if components else 'unavailable'
    summary = '披露不足以完成每股现金流变化拆解。'
    # Compare the selected period starts wherever reported. This prevents
    # mixing annual and interim/quarterly values across the three lines.
    def period_starts(line, item, end, unit):
        refs = item[2] if end == prior else item[3]
        accs = {ref.split('#')[0].rsplit(':', 1)[-1] for ref in refs}
        rows = safe.facts_by_line.get(line, {}).get(item[4], {}).get(unit, [])
        starts = {r.get('start') for r in rows if r.get('end') == end.isoformat()
                  and r.get('accn') in accs and r.get('start')}
        if not starts:
            return set()
        # FY/YTD reconstruction uses the longest period ending here; the
        # four-quarter fallback uses the last quarter, not a YTD row that
        # happens to be present in the same filing.
        annual_method, _ = _ttm_amount(safe, line, item[4], unit, end,
                                      weighted=(line == 'shares_diluted'))
        return {min(starts) if annual_method is not None else max(starts)}

    aligned = bool(ocf and capex and shares) and not share_restatement
    if aligned:
        for end in (prior, period_end):
            starts = [period_starts(line, item, end, unit) for line, item, unit in (
                ('operating_cash_flow', ocf, 'USD'), ('capex', capex, 'USD'),
                ('shares_diluted', shares, 'shares'))]
            if any(not s for s in starts) or not set.intersection(*starts):
                aligned = False
                gaps.append('经营现金流、资本开支及股数的申报期间起点无法对齐。')
                break
    if aligned:
        o0, o1, os0, os1, _ = ocf
        c0, c1, cs0, cs1, _ = capex
        s0, s1, ss0, ss1, _ = shares
        if c0 < 0 or c1 < 0:
            gaps.append('现金资本开支报告值为负，无法确认支付方向。')
        elif s0 <= 0 or s1 <= 0:
            gaps.append('稀释加权平均股数非正，停止每股拆解。')
        else:
            f0, f1 = o0-c0, o1-c1
            numerator_ocf = (o1-o0)/s0
            numerator_capex = -(c1-c0)/s0
            denominator = f1*(Decimal(1)/s1-Decimal(1)/s0)
            all_refs = os0+os1+cs0+cs1+ss0+ss1
            for key, label, value, formula, refs in (
                ('fcf_prior', '研究口径自由现金流（上期）', f0, '经营现金流 - 现金资本开支', os0+cs0),
                ('fcf_current', '研究口径自由现金流（本期）', f1, '经营现金流 - 现金资本开支', os1+cs1),
                ('fcf_per_share_prior', '每股研究口径自由现金流（上期）', f0/s0, '(经营现金流 - 现金资本开支) / 稀释加权平均股数', os0+cs0+ss0),
                ('fcf_per_share_current', '每股研究口径自由现金流（本期）', f1/s1, '(经营现金流 - 现金资本开支) / 稀释加权平均股数', os1+cs1+ss1),
                ('ocf_per_share_effect', '经营现金流变化贡献', numerator_ocf, '(本期经营现金流 - 上期经营现金流) / 上期股数', os0+os1+ss0),
                ('capex_per_share_effect', '资本开支变化贡献', numerator_capex, '-(本期资本开支 - 上期资本开支) / 上期股数', cs0+cs1+ss0),
                ('shares_per_share_effect', '股数变化贡献', denominator, '本期自由现金流 × (1 / 本期股数 - 1 / 上期股数)', all_refs),
                ('residual_per_share', '拆解未解释余额', f1/s1-f0/s0-numerator_ocf-numerator_capex-denominator, '每股变化减三项贡献；有限精度舍入余额', all_refs),
            ):
                add(key, label, value, 'USD' if key.startswith('fcf_') and 'per_share' not in key else 'USD/share', formula, refs)
            result_status = 'observed'
            largest = max((('经营现金流', numerator_ocf), ('资本开支', numerator_capex),
                           ('稀释股数', denominator)), key=lambda p: abs(p[1]))
            summary = (f'研究口径每股现金流由 {f0/s0:.4f} 变为 {f1/s1:.4f} 美元，'
                       f'变化 {f1/s1-f0/s0:+.4f} 美元；最大绝对贡献为{largest[0]} '
                       f'{largest[1]:+.4f} 美元/股。方向本身不能证明原因。')

    # These are components of OCF, never additional components of FCF change.
    movements = []
    movement_observations = []
    for line, (label, sign) in _MOVEMENTS.items():
        item = pair(line)
        if not item:
            continue
        a, b, sa, sb, _ = item
        if not ocf or any(not period_starts(line, item, end, 'USD')
                          or period_starts(line, item, end, 'USD') !=
                             period_starts('operating_cash_flow', ocf, end, 'USD')
                          for end in (prior, period_end)):
            gaps.append(f'{label}与经营现金流期间起点未对齐，未纳入经营现金变化拆解。')
            continue
        change = (b-a)*sign
        movements.append(change)
        movement_observations.append((line, label, change, b*sign))
        add(line + '_prior', label + '（上期）', a*sign, 'USD', '报告资产增加额取反；负债增加额保留符号', sa)
        add(line + '_current', label + '（本期）', b*sign, 'USD', '报告资产增加额取反；负债增加额保留符号', sb)
        add(line + '_delta', label + '变化', change, 'USD', '本期带符号现金贡献 - 上期带符号现金贡献；已包含在经营现金流中', sa+sb)
    if ocf and movements:
        # Residual includes net income, noncash items and all unreported movements.
        refs = ocf[2]+ocf[3]+[ref for c in components if c.key.startswith('cash_change_') and c.key.endswith('_delta') for ref in c.sources]
        add('ocf_unexplained_change', '其他及未披露经营现金变化', ocf[1]-ocf[0]-sum(movements, Decimal(0)), 'USD',
            '经营现金流变化 - 已列营运资本贡献变化；包括利润、非现金项目及其他项目', refs)
    gaps.extend(['未核验管理层对变化的解释及其兑现记录，不能断定临时错位或持续恶化。',
                 '未核验公司披露的自由现金流定义、股本调整及拆并股；研究口径不等同可分配现金。'])
    if len(movements) < len(_MOVEMENTS):
        gaps.append('部分营运资本现金流项目未披露或不可比，剩余变化不得归因。')
    alternatives, watch = [], []
    if movement_observations:
        line, label, change, current = max(movement_observations, key=lambda item: abs(item[2]))
        if change:
            explanations = {
                'cash_change_receivables': ('回款时点或客户付款放缓', '回款恢复与应收持续占用现金'),
                'cash_change_inventory': ('备货时点或库存积压', '库存释放与库存持续占用现金'),
                'cash_change_payables': ('付款时点或供应商账期变化', '应付贡献回落与较长账期持续'),
                'cash_change_contract_liabilities': ('预收款时点或客户需求变化', '合同负债贡献回落与持续增长'),
                'cash_change_taxes': ('税款支付时点或持续税负变化', '税款时点恢复与持续占用现金'),
            }
            possible, contrast = explanations[line]
            alternatives.append(f'{label}变化 {change:+} 美元，可能反映{possible}；现金流方向本身不能确定原因。')
            watch.append(f'下一次同口径披露核对{label}（当前 TTM {current} 美元），比较{contrast}；同时核对公司原文。')
    if capex and capex[1] != capex[0]:
        alternatives.append(f'现金资本开支由 {capex[0]} 变为 {capex[1]} 美元；可能反映阶段性项目，也可能持续，需核实项目披露。')
        watch.append(f'下一次同口径披露核对现金资本开支是否从 {capex[1]} 美元回落或继续上升，并核对项目进度。')
    if shares and shares[1] != shares[0] and not share_restatement:
        alternatives.append(f'稀释加权股数由 {shares[0]} 变为 {shares[1]}；回购、股权支付和股本调整均可能影响股数，尚不能归因。')
        watch.append(f'下一次同口径披露核对稀释加权股数相对 {shares[1]} 股的变化及回购、股权支付和拆并股。')
    if share_restatement:
        watch.append('核对同期间稀释股数原值与最新值、重述说明及拆并股后，再比较每股变化。')
    if not watch:
        watch.append('下一次披露核对可比经营现金流和公司对变化的说明；取得缺失数据后再定位驱动。')
    if historical_note:
        alternatives.insert(0, historical_note)
    return OperatingReview(method='corporate_cash_v1', period_end=period_end.isoformat(),
        prior_period_end=prior.isoformat() if prior else None, status=result_status, interpretation='unresolved',
        summary=summary, components=components,
        alternatives=alternatives,
        gaps=gaps, watch=watch,
        source_ids=[f'sec:{cik}:{acc}' for acc in sorted(used)])
