#!/usr/bin/env python3
"""Offline independent checks of private continuous-research snapshots.

No application imports, network access or market values in output. Input protocol:
Usage: recalculate_continuous_timeline.py INPUT_DIR HISTORY_JSON OUTPUT_JSON
INPUT_DIR contains manifest.json, quotes.json and hashed SEC Companyfacts files.
HISTORY_JSON contains snapshots in parent-before-child order. OUTPUT_JSON must
be outside the repository and contains only counts and boolean results. Missing
inputs are counted; complete_coverage is required for an overall match.
"""
import json
import sys
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, ROUND_HALF_EVEN
from pathlib import Path

D = Decimal
CENT = D('0.01')
TAGS = {
    'ocf': ('USD', ['NetCashProvidedByUsedInOperatingActivities', 'NetCashProvidedByUsedInOperatingActivitiesContinuingOperations']),
    'capex': ('USD', ['PaymentsToAcquirePropertyPlantAndEquipment', 'PaymentsToAcquireProductiveAssets', 'PaymentsToAcquireOtherPropertyPlantAndEquipment']),
    'shares': ('shares', ['WeightedAverageNumberOfDilutedSharesOutstanding']),
    'eps': ('USD/shares', ['EarningsPerShareDiluted']),
    'revenue': ('USD', ['Revenues', 'RevenueFromContractWithCustomerExcludingAssessedTax', 'SalesRevenueNet', 'RevenueFromContractWithCustomerIncludingAssessedTax', 'RevenuesNetOfInterestExpense']),
    'operating': ('USD', ['OperatingIncomeLoss']),
    'dividend': ('USD/shares', ['CommonStockDividendsPerShareDeclared']),
}


def number(x):
    try:
        v = D(str(x))
        return v if v.is_finite() else None
    except (InvalidOperation, ValueError, TypeError):
        return None


def q(x):
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


def rows_for(doc, tag, unit, end, cutoff, dividends=False):
    rows = doc.get('facts', {}).get('us-gaap', {}).get(tag, {}).get('units', {}).get(unit, [])
    periods = {}
    for row in rows:
        try:
            start, stop, filed = (date.fromisoformat(row[k][:10]) for k in ('start', 'end', 'filed'))
            val = number(row['val'])
            acc = row['accn']
            if val is None:
                continue
            if not acc or start > stop or stop > end or filed < stop or filed >= cutoff:
                continue
            if dividends and (row.get('form') not in ('10-Q', '10-K', '10-Q/A', '10-K/A') or val < 0):
                continue
            key = (start, stop)
            prior = periods.get(key)
            if key not in periods or (prior is not None and filed > prior[0]):
                periods[key] = (filed, val, acc, row.get('form'))
            elif prior is not None and filed == prior[0] and (val != prior[1] or (dividends and row.get('form') != prior[3])):
                periods[key] = None
        except (KeyError, ValueError, TypeError):
            continue
    return periods


def ttm(periods, end, weighted=False):
    annual = [(s, e, row) for (s, e), row in periods.items() if row and 340 <= (e-s).days <= 380]
    if annual:
        annual.sort(key=lambda x: x[1], reverse=True)
        fs, fe, fy = annual[0]
        if fe == end:
            return fy[1], {fy[2]}
        current = [(s, row) for (s, e), row in periods.items() if row and e == end and 1 <= (s-fe).days <= 7 and 60 <= (e-s).days <= 300]
        if len(current) == 1:
            cs, cur = current[0]
            prior = [(s, e, row) for (s, e), row in periods.items() if row and abs((s-fs).days) <= 7 and 350 <= (end-e).days <= 380 and abs((e-s).days-(end-cs).days) <= 7]
            if len(prior) == 1:
                ps, pe, prev = prior[0]
                if weighted:
                    a, b, c = (fe-fs).days+1, (end-cs).days+1, (pe-ps).days+1
                    value = (fy[1]*a + cur[1]*b - prev[1]*c) / (a+b-c)
                else:
                    value = fy[1]+cur[1]-prev[1]
                return value, {fy[2], cur[2], prev[2]}
    quarters = []
    cursor = end
    for _ in range(4):
        found = [(s, row) for (s, e), row in periods.items() if e == cursor and 75 <= (e-s).days <= 105]
        if len(found) != 1 or found[0][1] is None:
            return None, set()
        start, row = found[0]
        quarters.append((start, cursor, row))
        cursor = start-timedelta(days=1)
    if not 340 <= (end-quarters[-1][0]).days <= 385:
        return None, set()
    if weighted:
        days = [(e-s).days+1 for s, e, _ in quarters]
        value = sum((r[1]*n for (_, _, r), n in zip(quarters, days)), D(0))/sum(days)
    else:
        value = sum((r[1] for _, _, r in quarters), D(0))
    return value, {r[2] for _, _, r in quarters}


def select(doc, field, end, cutoff, tag_only=None):
    unit, tags = TAGS[field]
    for tag in ([tag_only] if tag_only else tags):
        p = rows_for(doc, tag, unit, end, cutoff)
        value, acc = ttm(p, end, field == 'shares')
        if value is not None:
            return value, acc, tag
    return None, set(), None


def dividends(doc, end, cutoff):
    unit, tags = TAGS['dividend']
    periods = rows_for(doc, tags[0], unit, end, cutoff, True)
    values, accessions = [], set()
    cursor = end
    extended = False
    for _ in range(4):
        direct = [(s, r) for (s, e), r in periods.items() if e == cursor and 75 <= (e-s).days <= 105]
        if len(direct) == 1 and direct[0][1]:
            start, row = direct[0]
            values.append(row[1]); accessions.add(row[2])
        elif not direct:
            pairs = []
            for (start, stop), annual in periods.items():
                if (stop != cursor or not annual or annual[3] not in ('10-K', '10-K/A')
                        or not 330 <= (stop - start).days <= 380):
                    continue
                for (ytd_start, ytd_end), ytd in periods.items():
                    if (ytd_start != start or not ytd or ytd[3] not in ('10-Q', '10-Q/A')
                            or annual[1] < ytd[1]):
                        continue
                    first_days = (ytd_end - start).days
                    last_days = (stop - ytd_end).days
                    fiscal_days = (stop - start).days
                    ordinary = 250 <= first_days <= 290 and 75 <= last_days <= 105
                    long_q4 = (first_days == 251 and last_days in (112, 119)
                               and fiscal_days in (363, 370))
                    if ordinary or long_q4:
                        pairs.append((ytd_end + timedelta(days=1), annual, ytd))
            if len(pairs) != 1:
                return None, set()
            start, a, n = pairs[0]
            if (cursor - start).days + 1 in (112, 119):
                extended = True
                if (start, cursor) in periods:
                    reported = periods[(start, cursor)]
                    if not reported or reported[1] + n[1] != a[1]:
                        return None, set()
            values.append(a[1] - n[1])
            accessions.update((a[2], n[2]))
        else:
            return None, set()
        cursor = start-timedelta(days=1)
    if extended and (end - cursor).days not in (364, 371):
        return None, set()
    return sum(values, D(0)), accessions


def operating(doc, bundle, cutoff):
    end = date.fromisoformat(bundle['period_end_date'][:10])
    ocf, oa, _ = select(doc, 'ocf', end, cutoff)
    capex, ca, _ = select(doc, 'capex', end, cutoff)
    shares, sa, _ = select(doc, 'shares', end, cutoff)
    eps, ea, _ = select(doc, 'eps', end, cutoff)
    dps, da = dividends(doc, end, cutoff)
    rev, ra, tag = select(doc, 'revenue', end, cutoff)
    op, ia, _ = select(doc, 'operating', end, cutoff)
    dates = {e for (_, e) in rows_for(doc, tag, 'USD', end, cutoff) if 350 <= (end-e).days <= 380} if tag else set()
    prior, pa, _ = select(doc, 'revenue', next(iter(dates)), cutoff, tag) if len(dates) == 1 else (None, set(), None)
    return {
        'fcf_per_share_ttm_usd': ((ocf-abs(capex))/shares if ocf is not None and capex is not None and shares and shares > 0 else None, oa | ca | sa),
        'eps_ttm_usd': (eps, ea),
        'dividends_per_share_annual_usd': (dps, da),
        'revenue_yoy_pct': ((rev-prior)*100/prior if rev is not None and prior is not None and prior > 0 else None, ra | pa),
        'operating_margin_pct': (op*100/rev if op is not None and rev is not None and rev > 0 else None, ia | ra),
    }


def scenario_results(candidate, price=None):
    bundle = candidate['fact_bundle']
    anchor = candidate.get('reference_price') or {}
    price = number(anchor.get('price_usd')) if price is None else price
    fcf, eps = number(bundle.get('fcf_per_share_ttm_usd')), number(bundle.get('eps_ttm_usd'))
    dividend, revenue = number(bundle.get('dividends_per_share_annual_usd')), number(bundle.get('revenue_yoy_pct'))
    start = fcf if fcf is not None and fcf > 0 else eps
    basis = 'fcf_per_share_ttm' if fcf is not None and fcf > 0 else 'eps_ttm'
    if start is None or start <= 0 or price is None or price <= 0 or dividend is None or dividend < 0 or anchor.get('status') not in ('current_close', 'historical_reference'):
        return None
    growth = max(D(-5), min(D(20), revenue)) if revenue is not None else D(6)
    multiple = q(max(D(10), min(D(28) if basis == 'fcf_per_share_ttm' else D(25), D(12)+growth*(D('.6') if basis == 'fcf_per_share_ttm' else D('.5')))))
    specs = {'base': (growth, multiple), 'downside': (max(D(-10), growth-D(6)), max(D(8), q(multiple*D('.8')))), 'upside': (min(D(25), growth+D(4)), min(D(32), q(multiple*D('1.15'))))}
    result = {}
    for name, (g, m) in specs.items():
        projected = q(max(D('.01'), start*(1+g/100)))
        ending = q(projected*m)
        cash = q(dividend)
        result[name] = {'valuation_basis': basis, 'starting_metric_per_share_usd': q(start), 'growth_assumption_pct': q(g), 'target_multiple': m, 'projected_ending_metric_per_share_usd': projected, 'ending_price_usd': ending, 'period_cash_dividends_per_share_usd': cash, 'price_return_pct': q((ending-price)/price*100), 'dividend_yield_pct': q(cash/price*100), 'total_return_pct': q((ending-price+cash)/price*100)}
    return result


def ordering(values):
    ordered = sorted(values, key=lambda s: (-values[s], s))
    groups = []
    for sym in ordered:
        if not groups or values[groups[-1][0]] != values[sym]:
            groups.append([])
        groups[-1].append(sym)
    return ordered, groups


def eligible_pair(candidates, values, day):
    """The two-issuer protocol requires both prices for exactly the target session."""
    if len(values) != 2 or set(values) != set(candidates):
        return False
    for symbol, candidate in candidates.items():
        anchor = candidate.get('reference_price') or {}
        if (anchor.get('symbol') != symbol or anchor.get('price_date') != day
                or anchor.get('split_basis') != 'unadjusted'
                or anchor.get('dividend_basis') != 'trailing_4q_declared_dps'
                or anchor.get('is_simulated') or anchor.get('status') != 'current_close'):
            return False
    return True


def check(manifest, history, root, *, require_pair=False, declarations=None):
    import hashlib
    symbols = manifest['symbols']
    if len(symbols) != 2 or len(set(symbols)) != 2:
        raise ValueError('symbols')
    manifest_bytes = (root/'manifest.json').read_bytes()
    quote_bytes = (root/'quotes.json').read_bytes()
    hashes = history['input_sha256']
    if (json.loads(manifest_bytes) != manifest
            or hashes['manifest.json'] != hashlib.sha256(manifest_bytes).hexdigest()
            or hashes['quotes.json'] != hashlib.sha256(quote_bytes).hexdigest()
            or manifest['quotes_sha256'] != hashlib.sha256(quote_bytes).hexdigest()):
        raise ValueError('input digest')
    quotes = json.loads(quote_bytes)
    snapshots = history['snapshots']
    if not snapshots:
        raise ValueError('snapshots')
    stages = manifest['stages']
    docs = {}
    for stage in stages:
        for sym in symbols:
            url = 'https://data.sec.gov/api/xbrl/companyfacts/CIK' + manifest['ciks'][sym] + '.json'
            entry = stage['files'][url]
            path = (root / entry['path']).resolve()
            if not path.is_relative_to(root.resolve()):
                raise ValueError('path')
            payload = path.read_bytes()
            if hashlib.sha256(payload).hexdigest() != entry['sha256']:
                raise ValueError('digest')
            doc = json.loads(payload)
            if str(doc['cik']).lstrip('0') != manifest['ciks'][sym].lstrip('0'):
                raise ValueError('cik')
            docs[(stage['name'], sym)] = doc
    count_names = (
        'candidates_checked', 'operating_fields_checked', 'source_fields_checked',
        'scenario_fields_checked', 'scenarios_generated', 'scenarios_missing',
        'scenarios_checked', 'scenarios_unverifiable', 'quote_checks', 'quote_missing',
        'quote_exact_matches', 'quote_exact_differences', 'quote_cent_matches',
        'quote_cent_differences', 'rankings_checked', 'decompositions_checked',
        'unavailable_fields', 'rounds_checked', 'round_candidates_checked',
        'round_candidate_gaps', 'decomposition_sets_missing_or_invalid', 'mismatches',
    )
    counts = {name: 0 for name in count_names}
    counts['snapshots'] = len(snapshots)
    details = []
    previous = {}
    last_valid = None
    for snapshot_index, snap in enumerate(snapshots):
        matches = [s for s in stages if s['cutoff'][:10] == snap['as_of'][:10]]
        if len(matches) != 1 or snap.get('horizon_months') != 12:
            raise ValueError('stage or horizon')
        stage = matches[0]
        cutoff = date.fromisoformat(stage['cutoff'][:10])
        candidates = snap['candidates']
        if len(candidates) != 2 or {c['symbol'] for c in candidates} != set(symbols):
            raise ValueError('candidates')
        result = dict.fromkeys(('operating_matches', 'sources_match', 'scenarios_match',
                                'quotes_match', 'ranking_matches', 'decomposition_matches'), True)
        individual = {}
        by_symbol = {c['symbol']: c for c in candidates}
        computed = {}
        for sym, candidate in by_symbol.items():
            counts['candidates_checked'] += 1
            before = dict(result)
            unavailable_before = counts['unavailable_fields']
            quotes_before = counts['quote_checks']
            candidate_checks = {key: True for key in ('operating_matches', 'sources_match', 'scenarios_match', 'quotes_match')}
            result.update(candidate_checks)
            bundle = candidate['fact_bundle']
            if str(bundle['cik']).lstrip('0') != manifest['ciks'][sym].lstrip('0'):
                result['sources_match'] = False
            # An in-flight peer may still have its intact, previously verified
            # bundle. A new filing can repeat a value with a new accession.
            # Independently validate at original retrieval only for an exact
            # carry-forward; continue checking both round-end filings separately.
            source_stage = stage
            if require_pair and bundle['obtained_at'][:10] != stage['cutoff'][:10]:
                historical = previous.get(snap.get('parent_snapshot_id'))
                if not historical or historical[0][sym]['fact_bundle'] != bundle:
                    raise ValueError('unverified carry-forward')
                source_stage = next(st for st in stages if st['cutoff'][:10] == bundle['obtained_at'][:10])
            fields = operating(docs[(source_stage['name'], sym)], bundle,
                               date.fromisoformat(source_stage['cutoff'][:10]))
            supplement = declarations is not None and sym == "KO"
            if supplement:
                total, verified = declarations(bundle, source_stage)
                field = 'dividends_per_share_annual_usd'
                if not verified or fields[field][0] is not None:
                    result['sources_match'] = False
                fields[field] = total, set()
            for name, (value, accessions) in fields.items():
                reported = number(bundle.get(name))
                counts['operating_fields_checked'] += 1
                match = (reported == q(value) if value is not None else reported is None)
                if not match:
                    result['operating_matches'] = False
                if value is None or reported is None:
                    counts['unavailable_fields'] += 1
                if value is None:
                    continue
                prov = bundle.get('metric_provenance', {}).get(name, {})
                cited = set(filter(None, prov.get('accessions', '').split(',')))
                ids = set(bundle.get('source_ids', []))
                counts['source_fields_checked'] += 1
                if supplement and name == 'dividends_per_share_annual_usd':
                    continue  # Collection, dates, unrounded value and IDs checked by the independent callback.
                if (prov.get('source') != 'sec_companyfacts' or prov.get('period_end') != bundle['period_end_date'] or cited != accessions or not all('sec:'+manifest['ciks'][sym]+':'+a in ids for a in accessions)):
                    result['sources_match'] = False
            anchor = candidate.get('reference_price') or {}
            selected = [x for x in quotes if x['symbol'] == sym and x['as_of_date'] == anchor.get('price_date')]
            if len(selected) != 1 or number(selected[0]['price']) is None or number(anchor.get('price_usd')) is None:
                counts['quote_missing'] += 1
                result['quotes_match'] = False
            else:
                raw = number(selected[0]['price'])
                saved = number(anchor['price_usd'])
                counts['quote_checks'] += 1
                exact = raw == saved
                cents = raw.quantize(CENT, rounding=ROUND_HALF_EVEN) == saved
                counts['quote_exact_matches' if exact else 'quote_exact_differences'] += 1
                counts['quote_cent_matches' if cents else 'quote_cent_differences'] += 1
                if not cents or selected[0].get('split_basis') != anchor.get('split_basis') or selected[0].get('exchange') != anchor.get('exchange'):
                    result['quotes_match'] = False
            expected = scenario_results(candidate)
            reported = candidate.get('scenarios') or []
            counts['scenarios_generated'] += len(reported)
            counts['scenarios_missing'] += len({'base', 'downside', 'upside'} - {sc.get('scenario_name') for sc in reported})
            if expected is None:
                counts['scenarios_unverifiable'] += len(reported)
                counts['unavailable_fields'] += 1
                if reported:
                    result['scenarios_match'] = False
                individual[sym] = {**{key: result[key] for key in candidate_checks},
                                   'unavailable_fields': counts['unavailable_fields'] - unavailable_before,
                                   'quote_checked': counts['quote_checks'] > quotes_before}
                result.update({key: result[key] and before[key] for key in candidate_checks})
                continue
            computed[sym] = expected['base']['total_return_pct']
            if len(reported) != 3 or {s.get('scenario_name') for s in reported} != set(expected):
                result['scenarios_match'] = False
                individual[sym] = {**{key: result[key] for key in candidate_checks},
                                   'unavailable_fields': counts['unavailable_fields'] - unavailable_before,
                                   'quote_checked': counts['quote_checks'] > quotes_before}
                result.update({key: result[key] and before[key] for key in candidate_checks})
                continue
            for sc in reported:
                counts['scenarios_checked'] += 1
                if sc.get('formula_version') != 'corp_fcf_total_return_v1' or sc.get('horizon_months') != 12:
                    result['scenarios_match'] = False
                for key, value in expected[sc['scenario_name']].items():
                    counts['scenario_fields_checked'] += 1
                    if (sc.get(key) != value if isinstance(value, str) else number(sc.get(key)) != value):
                        result['scenarios_match'] = False
            individual[sym] = {**{key: result[key] for key in candidate_checks},
                                   'unavailable_fields': counts['unavailable_fields'] - unavailable_before,
                                   'quote_checked': counts['quote_checks'] > quotes_before}
            result.update({key: result[key] and before[key] for key in candidate_checks})
        day = stage['cutoff'][:10]
        ranked = computed if not require_pair or eligible_pair(by_symbol, computed, day) else {}
        rank, groups = ordering(ranked)
        scope = 'complete' if len(ranked) == len(candidates) else 'partial' if ranked else 'unavailable'
        counts['rankings_checked'] += 1
        if snap.get('ranking_order') != rank or snap.get('ranking_groups') != groups or snap.get('ranking_scope') != scope:
            result['ranking_matches'] = False
        diff = snap.get('update_diff') or {}
        parent_id = snap.get('parent_snapshot_id')
        if require_pair:
            status = 'complete' if ranked else 'pending'
            prior = last_valid if ranked else None
            if ranked:
                last_valid = dict(snapshot_id=snap['snapshot_id'], price_date=day, symbols=sorted(symbols),
                                  ranking_groups=groups, currency='USD', horizon_months=12,
                                  split_basis='unadjusted', dividend_basis='trailing_4q_declared_dps')
            previous_groups = prior['ranking_groups'] if prior else []
            if (snap.get('comparison_status') != status or snap.get('last_valid_comparison') != last_valid
                    or (not ranked and any(f['kind'] == 'price_threshold' for f in snap['flip_conditions']))):
                result['ranking_matches'] = False
            if snapshot_index and (
                diff.get('comparison_baseline_id') != (prior['snapshot_id'] if prior else None)
                or diff.get('ranking_changed') != bool(previous_groups and previous_groups != groups)
                or diff.get('old_ranking_groups') != previous_groups or diff.get('new_ranking_groups') != groups
            ):
                result['ranking_matches'] = False
        if snapshot_index and not parent_id:
            result['decomposition_matches'] = False
            counts['decomposition_sets_missing_or_invalid'] += 1
        if parent_id and parent_id not in previous:
            raise ValueError('parent missing or out of order')
        if parent_id:
            items = diff.get('dual_price_decompositions') or []
            if len(items) != 2 or {item.get('symbol') for item in items} != set(symbols):
                result['decomposition_matches'] = False
                counts['decomposition_sets_missing_or_invalid'] += 1
            old_candidates, old_values, parent_day = previous[parent_id]
            mids = {}
            for sym, candidate in by_symbol.items():
                old_anchor = old_candidates[sym].get('reference_price') or {}
                old_price = number(old_anchor.get('price_usd'))
                cross = scenario_results(candidate, old_price) if old_price is not None and old_anchor.get('status') in ('current_close', 'historical_reference') else None
                if cross is not None:
                    mids[sym] = cross['base']['total_return_pct']
            midrank, midgroups = ordering(mids if not require_pair or eligible_pair(old_candidates, mids, parent_day) else {})
            for item in items:
                sym = item.get('symbol')
                if sym not in by_symbol:
                    result['decomposition_matches'] = False
                    continue
                counts['decompositions_checked'] += 1
                old, mid, new = old_values.get(sym), mids.get(sym), computed.get(sym)
                expected = {
                    'old_base_return_pct': old, 'new_facts_at_old_price_return_pct': mid,
                    'new_facts_at_new_price_return_pct': new,
                    'fundamental_effect_pp': mid-old if mid is not None and old is not None else None,
                    'price_effect_pp': new-mid if new is not None and mid is not None else None,
                }
                if require_pair:
                    expected.update(old_price_usd=number(old_candidates[sym]['reference_price']['price_usd']),
                                    new_price_usd=number(by_symbol[sym]['reference_price']['price_usd']))
                if any(number(item.get(k)) != v for k, v in expected.items()) or item.get('ranking_at_old_price') != midrank or item.get('ranking_at_new_price') != rank or item.get('ranking_groups_at_old_price') != midgroups or item.get('ranking_groups_at_new_price') != groups:
                    result['decomposition_matches'] = False
        counts['mismatches'] += sum(not v for v in result.values())
        details.append({'matches': result, 'candidates': individual})
        previous[snap['snapshot_id']] = by_symbol, computed, day
    rounds = history['rounds']
    if [r.get('round') for r in rounds] != ['t0', 't1', 't1_repeat', 't2', 't2_repeat']:
        raise ValueError('rounds')
    round_checks = []
    for run in rounds:
        stage_name = run['round'].removesuffix('_repeat')
        stage = next((s for s in stages if s['name'] == stage_name), None)
        latest = run['history'].get('latest_snapshot') or {}
        latest_id = latest.get('snapshot_id')
        if not stage or latest not in run['history'].get('snapshots', []) or latest_id not in previous:
            raise ValueError('round latest snapshot')
        latest_candidates = latest.get('candidates') or []
        valid = len(latest_candidates) == 2 and {c.get('symbol') for c in latest_candidates} == set(symbols)
        counts['rounds_checked'] += 1
        for candidate in latest_candidates:
            counts['round_candidates_checked'] += 1
            anchor = candidate.get('reference_price') or {}
            bundle = candidate.get('fact_bundle') or {}
            candidate_ok = (anchor.get('price_date') == stage['cutoff'][:10]
                            and (number(anchor.get('price_usd')) or D(0)) > 0
                            and bool(bundle.get('period_end_date'))
                            and bundle.get('period_label') not in (None, '', 'unavailable'))
            if not candidate_ok:
                valid = False
                counts['round_candidate_gaps'] += 1
        if not valid:
            counts['mismatches'] += 1
        round_checks.append(valid)
    complete = (counts['unavailable_fields'] == 0
                and counts['scenarios_missing'] == 0
                and counts['scenarios_unverifiable'] == 0
                and counts['scenarios_checked'] == 3 * counts['candidates_checked']
                and counts['quote_missing'] == 0
                and counts['round_candidate_gaps'] == 0
                and counts['decomposition_sets_missing_or_invalid'] == 0)
    return {'counts': counts, 'versions': details, 'round_matches': round_checks,
            'complete_coverage': complete,
            'all_checked_match': complete and counts['mismatches'] == 0}


def main():
    if len(sys.argv) != 4:
        raise ValueError('arguments')
    root, history_path, output = map(Path, sys.argv[1:])
    if output.resolve().is_relative_to(Path(__file__).resolve().parents[4]):
        raise ValueError('output location')
    manifest = json.loads((root/'manifest.json').read_text())
    history = json.loads(history_path.read_text())
    result = check(manifest, history, root)
    output.write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result))
    return 0 if result['all_checked_match'] else 1


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception:
        print(json.dumps({'input_valid': False}), file=sys.stderr)
        sys.exit(2)
