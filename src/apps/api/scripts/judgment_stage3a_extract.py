#!/usr/bin/env python3
"""Offline evaluation-side extraction from SEC iXBRL; never print private content."""
import argparse, datetime, hashlib, json
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from pathlib import Path
TAGS = {'revenue': ('RevenueFromContractWithCustomerExcludingAssessedTax', 'Revenues', 'SalesRevenueNet'), 'cfo': ('NetCashProvidedByUsedInOperatingActivities',), 'capex': ('PaymentsToAcquirePropertyPlantAndEquipment',), 'shares': ('WeightedAverageNumberOfDilutedSharesOutstanding',)}

class Filing(HTMLParser):

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.contexts = {}
        self.units = {}
        self.facts = []
        self.context = None
        self.unit = None
        self.fact = None
        self.field = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        t = tag.lower()
        if t.endswith(':context'):
            self.context = {'id': attrs.get('id'), 'segment': False}
        elif self.context is not None:
            if t.endswith(':segment') or t.endswith(':scenario'):
                self.context['segment'] = True
            if t.endswith((':startdate', ':enddate', ':instant', ':identifier')):
                self.field = t.rsplit(':', 1)[-1]
        if t.endswith(':unit'):
            self.unit = {'id': attrs.get('id')}
        elif self.unit is not None and t.endswith(':measure'):
            self.field = 'measure'
        if t.endswith(':nonfraction') and attrs.get('name', '').lower().startswith('us-gaap:'):
            self.fact = {'attrs': attrs, 'text': '', 'line': self.getpos()[0]}

    def handle_data(self, data):
        if self.fact is not None:
            self.fact['text'] += data
        if self.field:
            if self.context is not None:
                self.context[self.field] = self.context.get(self.field, '') + data
            elif self.unit is not None:
                self.unit[self.field] = self.unit.get(self.field, '') + data

    def handle_endtag(self, tag):
        t = tag.lower()
        if t.endswith(':nonfraction') and self.fact is not None:
            self.facts.append(self.fact)
            self.fact = None
        if t.endswith((':startdate', ':enddate', ':instant', ':identifier', ':measure')):
            self.field = None
        if t.endswith(':context') and self.context is not None:
            self.contexts[self.context['id']] = self.context
            self.context = None
        if t.endswith(':unit') and self.unit is not None:
            self.units[self.unit['id']] = self.unit
            self.unit = None

def number(f):
    try:
        a = f['attrs']
        val = Decimal(f['text'].strip().replace(',', '').replace('$', '').replace(' ', '').replace('\xa0', ''))
        if not val.is_finite():
            return None
        if a.get('sign') == '-':
            val = -val
        return val * Decimal(10) ** int(a.get('scale', '0'))
    except (InvalidOperation, ValueError):
        return None

def build(base):
    opportunities = json.loads((base / 'visibility/opportunities-supplemented.json').read_text())['annual_opportunities']
    log = json.loads((base / 'visibility/original-log.json').read_text())
    retry = base / 'visibility/original-retry-log.json'
    if retry.exists():
        log += json.loads(retry.read_text())
    successful = {e['id']: e for e in log if e['status'] == 'ok'}
    captures = json.loads((base / 'visibility/capture-log.json').read_text())
    facts_hash = {e['cik']: e['sha256'] for e in captures if e['kind'] == 'companyfacts' and e['status'] == 'ok'}
    results = []
    references = []
    total = matched = allowed = 0
    for x in opportunities:
        out = {'id': x['id'], 'cutoff': x.get('cutoff'), 'items': [], 'state': 'original_unavailable'}
        if x['id'] not in successful:
            results.append(out)
            continue
        raw = (base / 'visibility' / f'{x['id']}-original.html').read_bytes()
        if hashlib.sha256(raw).hexdigest() != successful[x['id']]['sha256']:
            raise ValueError('original digest mismatch')
        body = raw.decode(errors='replace')
        parsed = Filing()
        parsed.feed(body)
        cf_raw = (base / 'visibility' / f"{x['cik']}-companyfacts.json").read_bytes()
        if hashlib.sha256(cf_raw).hexdigest() != facts_hash.get(x['cik']):
            raise ValueError('companyfacts digest mismatch')
        cf = json.loads(cf_raw)
        filing = x['filing']
        cutoff = x['cutoff']
        if str(cf.get('cik')).zfill(10) != x['cik'] or filing['form'] != '10-K':
            raise ValueError('issuer or filing mismatch')
        accepted = datetime.datetime.fromisoformat(filing['acceptanceDateTime'].replace('Z', '+00:00'))
        limit = datetime.datetime.fromisoformat(cutoff.replace('Z', '+00:00'))
        if accepted.tzinfo is None or accepted > limit:
            raise ValueError('filing after cutoff or naive acceptance')
        retrospect = filing['filingDate'] < cutoff[:10]
        out['state'] = 'exploratory_filing_date_proxy' if retrospect else 'publication_timing_unknown'
        out['source'] = {'cik': x['cik'], 'accession': filing['accessionNumber'], 'form': filing['form'], 'primary_document': filing['primaryDocument'], 'filed_date': filing['filingDate'], 'accepted_at': filing['acceptanceDateTime'], 'publication_time': 'not_proven', 'first_observed': 'not_proven', 'system_capture': 'not_proven', 'visibility': 'exploratory_filing_date_proxy' if retrospect else 'unknown_cross_day', 'formal_admissible': False}
        for category, tags in TAGS.items():
            selected = []
            for tag in tags:
                for f in parsed.facts:
                    a = f['attrs']
                    context = parsed.contexts.get(a.get('contextref'), {})
                    unit = parsed.units.get(a.get('unitref'), {}).get('measure', '').strip().split(':')[-1]
                    expected = 'shares' if category == 'shares' else 'USD'
                    if a.get('name', '').split(':')[-1].lower() != tag.lower() or context.get('segment') or unit.lower() != expected.lower():
                        continue
                    if context.get('identifier', '').strip().lstrip('0') != x['cik'].lstrip('0') or context.get('enddate') != filing['reportDate']:
                        continue
                    try:
                        days = (datetime.date.fromisoformat(context['enddate']) - datetime.date.fromisoformat(context['startdate'])).days
                    except (ValueError, KeyError):
                        continue
                    if not 330 <= days <= 380:
                        continue
                    value = number(f)
                    if value is None:
                        continue
                    selected.append({'tag': tag, 'unit': expected, 'start': context['startdate'], 'end': context['enddate'], 'value': str(value), 'line': f['line'], 'context': a.get('contextref'), 'original_text': f['text'].strip()})
                if selected:
                    break
            keys = {(q['tag'], q['unit'], q['start'], q['end'], q['value']) for q in selected}
            item = {'category': category, 'state': 'absent' if not keys else 'ambiguous' if len(keys) > 1 else 'source_extracted'}
            if len(keys) == 1:
                first = selected[0]
                item.update(first, locations=[q['line'] for q in selected])
                total += 1
                records = cf.get('facts', {}).get('us-gaap', {}).get(first['tag'], {}).get('units', {}).get(first['unit'], [])
                comparison = [r for r in records if r.get('accn') == filing['accessionNumber'] and r.get('start') == first['start'] and (r.get('end') == first['end'])]
                values = {str(Decimal(str(r['val'])).normalize()) for r in comparison if isinstance(r.get('val'), (int, float)) and (not isinstance(r.get('val'), bool)) and Decimal(str(r['val'])).is_finite()}
                same = len(values) == 1 and Decimal(next(iter(values))) == Decimal(first['value'])
                matched += same
                allowed += retrospect
                references.append({'id': x['id'], 'category': category, 'cross_path': 'match' if same else 'missing_or_conflict', 'companyfacts_values': sorted(values), 'original_value': first['value']})
            out['items'].append(item if retrospect else {'category': category, 'state': 'publication_timing_unknown'})
        out['source_sha256'] = successful[x['id']]['sha256']
        results.append(out)
    dest = base / 'exploratory/excerpts.json'
    data = (json.dumps(results, sort_keys=True, indent=2) + '\n').encode()
    with dest.open('xb') as f:
        f.write(data)
    refdata = (json.dumps(references, sort_keys=True, indent=2) + '\n').encode()
    with (base / 'references/cross-path.json').open('xb') as f:
        f.write(refdata)
    print('cases=', len(results), 'extracted_facts=', total, 'cross_path_matches=', matched, 'exploratory_proxy_facts=', allowed, 'formal_eligible_facts=0', 'sha256=', hashlib.sha256(data).hexdigest())
if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('private_dir', type=Path)
    build(p.parse_args().private_dir)
