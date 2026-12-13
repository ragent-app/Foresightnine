"""Run the preregistered calculation offline with a verified SEC capture.

Usage: PYTHONPATH=.:scripts python scripts/eval_independent_adp_payx.py
  --sec-dir /private/sec-capture --quotes /private/quotes.json --output-dir /private/new-directory
The output directory must not exist. Raw SEC and quote inputs are never copied
there; the private snapshot does contain restricted prices and derived values.
"""
import argparse
import hashlib
import json
import os
import re
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from app.fin_data.adapters.sec_events.pacing import _extract_rows_from_columnar
from app.fin_data.adapters.sec_periodic import select_periodic_rows
from app.research_continuous import CompanyFactBundleRef, ReferencePriceAnchor, build_initial_continuous_snapshot
from app.research_continuous_corporate import corporate_metrics
from app.research_peer_compare import project_companyfacts_to_snapshot
from recalculate_continuous_timeline import operating, scenario_results, ordering

CIKS = {"ADP": "0000008670", "PAYX": "0000723531"}
AS_OF = "2026-12-11T16:30:00-05:00"


def verify_capture(sec_dir):
    """Verify all four exact source records and files before parsing or use."""
    entries = json.loads((sec_dir / 'capture.json').read_text())
    expected = {(symbol, kind) for symbol in CIKS for kind in ('submissions', 'companyfacts')}
    if not isinstance(entries, list) or len(entries) != len(expected):
        raise ValueError('Capture must contain exactly four records')
    digests = {}
    for row in entries:
        if not isinstance(row, dict):
            raise ValueError('Invalid capture record')
        key = (row.get('symbol'), row.get('kind'))
        if key not in expected or key in digests or row.get('status') != 'ok':
            raise ValueError('Invalid, duplicate, or failed capture record')
        symbol, kind = key
        cik = CIKS[symbol]
        url = (f'https://data.sec.gov/submissions/CIK{cik}.json' if kind == 'submissions'
               else f'https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json')
        digest = hashlib.sha256((sec_dir / f'{symbol}-{kind}.json').read_bytes()).hexdigest()
        if row.get('url') != url or row.get('sha256') != digest:
            raise ValueError('Capture URL or SHA-256 mismatch')
        digests[key] = digest
    return digests


def validate_filing(filing, cutoff):
    """Require a dated, accepted periodic filing strictly before the cutoff day."""
    if not filing or not filing.period_of_report or not filing.accepted_at:
        raise ValueError('Incomplete periodic filing')
    if (filing.filed_at >= cutoff.date() or filing.accepted_at > cutoff
            or filing.period_of_report > cutoff.date()):
        raise ValueError('Filing is outside the frozen cutoff')


def metric_comparison(actual, value, accessions):
    expected = str(value.quantize(Decimal('.01'), rounding=ROUND_HALF_UP)) if value is not None else None
    return {'actual': actual, 'independent': expected, 'matches': actual == expected if expected is not None else None,
            'reference_accessions': sorted(accessions)}


def sanitize_snapshot(snapshot, scenario_audit, rank_match):
    """Explicit allowlist: never serialize price anchors or price-derived values."""
    if not set(snapshot['ranking_order']).issubset(CIKS) or not set(scenario_audit).issubset(CIKS):
        raise ValueError('Unexpected symbol in sanitized snapshot')
    for row in scenario_audit.values():
        if any(not isinstance(s, str) or not re.fullmatch(r'[a-z_]+(?::[a-z_]+)?', s)
               for s in row['missing_inputs'] + row['verification_reasons']):
            raise ValueError('Unexpected free text in sanitized snapshot')
    return {'snapshot_exportable': snapshot['exportable'], 'comparison_status': snapshot['comparison_status'],
            'ranking_scope': snapshot['ranking_scope'], 'ranking_order': snapshot['ranking_order'],
            'scenario_audit': {symbol: {k: row[k] for k in ('scenarios', 'independent_scenarios', 'matches',
                'tier', 'missing_inputs', 'counter_evidence_count', 'verification_reasons')}
                for symbol, row in scenario_audit.items()}, 'ranking_matches_independent': rank_match}


def main(sec_dir, quotes_path, output_dir):
    digests = verify_capture(sec_dir)
    quotes = json.loads(quotes_path.read_text())
    if not isinstance(quotes, list) or len(quotes) != 2 or {q.get('symbol') for q in quotes} != set(CIKS):
        raise ValueError('Quotes must contain exactly the two frozen issuers')
    os.umask(0o077)
    output_dir.mkdir(mode=0o700, exist_ok=False)
    candidates, audit = [], {}
    for sym, cik in CIKS.items():
        sub = json.loads((sec_dir / f"{sym}-submissions.json").read_text())
        facts = json.loads((sec_dir / f"{sym}-companyfacts.json").read_text())
        if int(sub['cik']) != int(cik) or int(facts['cik']) != int(cik) or sym not in sub['tickers']:
            raise ValueError('SEC identity mismatch')
        rows, _ = _extract_rows_from_columnar(cik, sub['filings']['recent'])
        filing = select_periodic_rows(rows, as_of=datetime.fromisoformat(AS_OF), forms=('10-Q', '10-K'))
        validate_filing(filing, datetime.fromisoformat(AS_OF))
        snap = project_companyfacts_to_snapshot(cik=cik, symbol=sym, company_name=sub['name'], sic=sub.get('sic'),
            sic_description=sub.get('sicDescription'), latest_periodic_accession=filing.accession,
            latest_periodic_filed_at=filing.filed_at.isoformat(), companyfacts_doc=facts)
        values = corporate_metrics(snap, date(2026, 12, 11), filing.period_of_report)
        fields = {'fcf_per_share_ttm_usd':'fcf', 'eps_ttm_usd':'eps', 'dividends_per_share_annual_usd':'dps',
                  'revenue_yoy_pct':'revenue_yoy', 'operating_margin_pct':'operating_margin'}
        bundle = CompanyFactBundleRef(entity_id=f'cik:{cik}', cik=cik, symbol=sym, company_name=sub['name'],
            accession=filing.accession, form_type=filing.form, period_end_date=filing.period_of_report.isoformat(),
            period_label='TTM ' + filing.period_of_report.isoformat(), disclosed_at=filing.accepted_at.isoformat(),
            obtained_at=AS_OF, content_sha256=digests[(sym, 'companyfacts')], valuation_model='corp_fcf_total_return_v1',
            source_ids=[f'sec:{cik}:{a}' for a in [filing.accession, *values['accessions']]],
            metric_provenance=values['metric_provenance'], **{k:values[v] for k,v in fields.items()})
        quote = next(q for q in quotes if q['symbol'] == sym)
        if (quote['as_of_date'],quote['source'],quote['exchange'],quote['currency'],quote['split_basis'],quote['exportable']) != ('2026-12-11','twelve_data','NASDAQ','USD','unadjusted',False):
            raise ValueError('Quote metadata does not match the frozen protocol')
        price = Decimal(str(quote['price']))
        if not price.is_finite() or price <= 0:
            raise ValueError('Quote price must be positive and finite')
        anchor = ReferencePriceAnchor(symbol=sym, price_usd=str(price.quantize(Decimal('.01'))),
            price_date=quote['as_of_date'], provider='twelve_data', exchange='NASDAQ', split_basis='unadjusted',
            status='current_close', exportable=False)
        independent = operating(facts, bundle.model_dump(), date(2026,12,11))
        checks = {}
        for key, (value, accessions) in independent.items():
            actual = getattr(bundle,key)
            checks[key] = metric_comparison(actual, value, accessions)
        audit[sym] = {'cik':cik, 'company':sub['name'], 'filing':filing.accession, 'form':filing.form,
                      'accepted':filing.accepted_at.isoformat(), 'period_end':filing.period_of_report.isoformat(),
                      'metrics':checks, 'provenance':values['metric_provenance']}
        candidates.append((bundle,anchor))
    result = build_initial_continuous_snapshot(topic_id='offline-independent', account_id='offline',
        question='Compare ADP and PAYX investment attractiveness over 12 months', as_of=AS_OF, candidates=candidates)
    snapshot = result.model_dump(mode='json')
    (output_dir/'private-snapshot.json').write_text(json.dumps(snapshot,indent=2))
    cmp = {}
    for c in snapshot['candidates']:
        ref = scenario_results(c)
        actual = {s['scenario_name']:s for s in c['scenarios']}
        fields = ['valuation_basis','starting_metric_per_share_usd','growth_assumption_pct','target_multiple',
                  'projected_ending_metric_per_share_usd','ending_price_usd','period_cash_dividends_per_share_usd',
                  'price_return_pct','dividend_yield_pct','total_return_pct']
        cmp[c['symbol']] = {'scenarios':len(actual), 'independent_scenarios':len(ref or {}),
            'matches':all(all(Decimal(str(actual[n][k])) == v if k != 'valuation_basis' else actual[n][k] == v
                  for k,v in vals.items() if k in fields) for n,vals in (ref or {}).items()) if ref and set(ref)==set(actual) else None,
            'tier':c['recommendation_tier'], 'missing_inputs':c['missing_inputs'],
            'counter_evidence_count':len(c['counter_evidence']), 'verification_reasons':c['verification_reasons']}
    if all(cmp[s]['scenarios'] and cmp[s]['matches'] for s in CIKS):
        ref_returns = {c['symbol']:Decimal(str(scenario_results(c)['base']['total_return_pct'])) for c in snapshot['candidates']}
        rank_match = ordering(ref_returns)[0] == snapshot['ranking_order']
    else:
        rank_match = None
    output = {'cutoff':AS_OF, 'samples':audit, 'price_metadata_verified':True,
        **sanitize_snapshot(snapshot, cmp, rank_match),
        'product_model_calls':0, 'note':'No raw quotes or price-derived numeric results in this file.'}
    (output_dir/'sanitized-result.json').write_text(json.dumps(output,indent=2))
    print(json.dumps(output,indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sec-dir', required=True, type=Path)
    parser.add_argument('--quotes', required=True, type=Path)
    parser.add_argument('--output-dir', required=True, type=Path)
    args = parser.parse_args()
    main(args.sec_dir, args.quotes, args.output_dir)
