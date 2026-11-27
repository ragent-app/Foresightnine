"""Conservative, offline SEC REIT evidence gate and table extraction.

Documents are caller-supplied SEC HTML and metadata; no network access or implicit
latest filing fallback is performed. Ambiguous table cells are left unreported.
"""
from __future__ import annotations

from calendar import monthrange
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from typing import Any, Mapping, Sequence

from ...research_clock import us_equity_instant
from ..models import is_real_source

_RULES = json.loads(Path(__file__).with_name('v4b_reit_rules.json').read_text())
_NON_ACTUAL = re.compile(
    r'\b(?:guidance|outlook|forecast(?:s|ed)?|estimat(?:e|es|ed)|project(?:ion|ions|ed)|targets?|pro[ -]forma)\b',
    re.I,
)
_ACTUAL = re.compile(r'\bactual(?:s)?\b', re.I)
# A total may have a share basis, common-holder attribution and footnote markers.
# Reconciliation components, payout ratios and amounts after distributions have different definitions.
_FUND_TOTAL = re.compile(
    r'(?:(?:basic|diluted|normalized|core|Nareit) )*(?P<fund>adjusted funds from operations|funds from operations|affo|ffo)'
    r'(?: (?:available|attributable) to common (?:stockholders|shareholders))?'
    r'(?: per (?:(?:basic|diluted|common) )?(?:share|unit)(?:[, -]+(?:basic|diluted))?)?'
    r'(?: \((?:(?:normalized|core) )?(?:affo|ffo)\))?(?:\s*\(\d+\))*', re.I,
)
_RECONCILIATION_SOURCE = re.compile(
    r'\breconciliation (?:of|from) (?P<label>[a-z][a-z -]{1,90}?)\s*'
    r'\((?P<description>[^()]*)\)\s+to\b', re.I,
)
_PERIOD_HEADING = re.compile(r'\b(?:ended|ending|as of|20\d{2})\b', re.I)
_MONTHS = {name.lower(): n for n, name in enumerate(('January February March April May June July August September October November December').split(), 1)}
_DATE = re.compile(r'\b(January|February|March|April|May|June|July|August|September|October|November|December|Jan\.?|Feb\.?|Mar\.?|Apr\.?|Jun\.?|Jul\.?|Aug\.?|Sep\.?|Sept\.?|Oct\.?|Nov\.?|Dec\.?)\s+(\d{1,2}),?\s+(20\d{2})\b', re.I)


def _instant(value: Any) -> datetime | None:
    try:
        return us_equity_instant(value)
    except ValueError:
        return None


def _documents(documents: Sequence[Mapping[str, Any]], as_of: str, issuer_cik: str | int) -> list[Mapping[str, Any]]:
    cutoff = _instant(as_of)
    if cutoff is None or not re.fullmatch(r"[0-9]{1,10}", str(issuer_cik)) or not int(issuer_cik):
        return []
    out = []
    for doc in documents:
        if not is_real_source(doc):
            continue
        cik = str(doc.get('cik', ''))
        published = _instant(doc.get('published_at'))
        if not re.fullmatch(r"[0-9]{1,10}", cik) or int(cik) != int(issuer_cik) or not doc.get('accession') or not doc.get('source_ref') or not published or published > cutoff:
            continue
        out.append(doc)
    return out


class _Parser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[list[list[tuple[str, int, int]]]] = []
        self.table_contexts: list[str] = []
        self.captions: list[str] = []
        self.table_headings: list[str] = []
        self._outside: list[str] = []
        self._heading = ''
        self._section_heading = ''
        self._caption: list[str] | None = None
        self.text: list[str] = []
        self._depth = 0
        self._table: list[list[tuple[str, int, int]]] = []
        self._row: list[tuple[str, int, int]] | None = None
        self._cell: list[str] | None = None
        self._span = self._rowspan = 1
        self._hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attrs_d = dict(attrs)
        if tag in ('script', 'style'):
            self._hidden += 1
        if tag == 'table':
            self._depth += 1
            if self._depth == 1:
                self._table = []
                self._finish_outside_block()
                self.table_headings.append(self._heading or self._section_heading)
                self._heading = ''
                self.captions.append('')
                self.table_contexts.append(' '.join(self.text[-50:])[-1000:])
        elif self._depth == 1 and tag == 'caption':
            self._caption = []
        elif self._depth == 1 and tag == 'tr':
            self._row = []
        elif self._depth == 1 and tag in ('td', 'th') and self._row is not None:
            self._cell = []
            try:
                self._span = max(1, min(100, int(attrs_d.get('colspan') or '1')))
                self._rowspan = max(1, min(100, int(attrs_d.get('rowspan') or '1')))
            except ValueError:
                self._span = self._rowspan = 1

    def handle_endtag(self, tag: str) -> None:
        if self._depth == 0 and tag in ('div', 'p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'li'):
            self._finish_outside_block(tag)
        if tag in ('script', 'style') and self._hidden:
            self._hidden -= 1
        if self._depth == 1 and tag in ('td', 'th') and self._cell is not None and self._row is not None:
            self._row.append((' '.join(' '.join(self._cell).split()), self._span, self._rowspan))
            self._cell = None
        elif self._depth == 1 and tag == 'caption' and self._caption is not None:
            self.captions[-1] = ' '.join(self._caption)
            self._caption = None
        elif self._depth == 1 and tag == 'tr' and self._row is not None:
            self._table.append(self._row)
            self._row = None
        elif tag == 'table' and self._depth:
            if self._depth == 1:
                self.tables.append(self._table)
            self._depth -= 1

    def _finish_outside_block(self, tag: str = '') -> None:
        text = ' '.join(' '.join(self._outside).split())
        self._outside.clear()
        # SEC exhibits commonly print the table title in a preceding paragraph.
        # Neutral unit/unaudited notes can intervene between the heading and table.
        if tag in ('h1', 'h2', 'h3', 'h4', 'h5', 'h6'):
            self._section_heading = text
            self._heading = ''
        elif text and len(text) <= 240:
            if _NON_ACTUAL.search(text) or _ACTUAL.search(text):
                # A preceding paragraph describes the next table, not subsequent tables.
                self._heading = text
            elif re.search(r'financial results|statements of |reconciliation of |results of operations', text, re.I):
                self._heading = ''
                self._section_heading = ''

    def handle_data(self, data: str) -> None:
        if not self._hidden:
            self.text.append(data)
            if self._depth == 0:
                self._outside.append(data)
            if self._caption is not None:
                self._caption.append(data)
            if self._cell is not None:
                self._cell.append(data)


def _parse(html: Any) -> _Parser:
    parser = _Parser()
    parser.feed(html if isinstance(html, str) else '')
    parser.close()
    return parser


def classify_reit(sic: str | int | None, documents: Sequence[Mapping[str, Any]], as_of: str, issuer_cik: str | int) -> dict[str, Any]:
    """Require contemporaneous issuer REIT identity and owned-property operations."""
    if str(sic) != '6798':
        return {'eligible': False, 'status': 'outside_sic', 'reason': 'SIC 6798 required', 'evidence': []}
    evidence = []
    identity = operations = False
    available = _documents(documents, as_of, issuer_cik)
    # Periodic filings establish identity; earnings releases do not supersede them.
    candidates = [d for d in available if str(d.get('form', '')).upper() in ('10-K', '10-Q', '10-K/A', '10-Q/A')]
    if not candidates:
        return {'eligible': False, 'status': 'insufficient_evidence', 'reason': 'No available periodic issuer filing', 'evidence': []}
    latest = max(candidates, key=lambda d: _instant(d['published_at']))
    tied = {d['accession'] for d in candidates if _instant(d['published_at']) == _instant(latest['published_at'])}
    if len(tied) > 1:
        return {'eligible': False, 'status': 'insufficient_evidence', 'reason': 'Ambiguous latest periodic filing', 'evidence': []}
    candidates = [d for d in candidates if d['accession'] == latest['accession']]
    for doc in candidates:
        text = ' '.join(' '.join(_parse(doc.get('html')).text).split())
        issuer_tokens = re.findall(r'[A-Za-z0-9]+', str(doc.get('issuer', '')))
        issuer_pattern = re.escape(issuer_tokens[0]) if issuer_tokens and len(issuer_tokens[0]) >= 4 else r'(?!)'
        for kind, pattern in (
            ('mortgage_or_hybrid', r'\b(?:we|company|our business)\s+(?:are|is|operates as)\s+(?:a[n]?\s+)?(?:mortgage|hybrid)\s+(?:real estate investment trust|REIT)\b|\binvestment groups?\s+(?:are|is)\s+primarily comprised.{0,300}\binvests?\s+in\s+(?:agency\s+)?mortgage[- ]backed securities\b|\b(?:company|we)\s+owns?\s+a portfolio of real estate related investments,? including mortgage\b'),
            ('identity', issuer_pattern + r'\b[^.]{0,160}\boperates as a (?:real estate investment trust|REIT)\b|' + r'\b(?:we|company|corporation|trust|parent|inc\.)\s+(?:are|is|operate|operates|has elected|have elected|qualifies|qualified|intends to qualify|elects)\b.{0,120}\b(?:real estate investment trust|REIT)\b|\b(?:equity|self-administered|self-managed|net lease)\s+(?:real estate investment trust|REIT)\b'),
            ('operations', r'\b(?:we|company)\s+(?:own|owns|owned|acquire|acquires|lease|leases|operate|operates)(?:,?\s+(?:manage|develop|and|or|owned|operated|had|investments|in))*\b.{0,120}\b(?:properties|property|buildings|facilities|hotels|communications sites|data centers)\b|\b(?:ownership|acquisition|development|operation)\b.{0,80}\b(?:properties|facilities|hotels)\b|\b(?:lease|leasing)\b.{0,80}\b(?:data cent(?:er|re)|properties|facilities)\b')):
            match = re.search(pattern, text, re.I)
            if match:
                evidence.append({'kind': kind, 'excerpt': match.group(0), 'source_ref': doc['source_ref'], 'accession': doc['accession'], 'published_at': doc['published_at']})
                identity |= kind == 'identity'
                operations |= kind == 'operations'
                if kind == 'mortgage_or_hybrid':
                    return {'eligible': False, 'status': 'mortgage_or_hybrid', 'reason': 'Mortgage or hybrid REIT evidence', 'evidence': evidence}
    eligible = identity and operations
    return {'eligible': eligible, 'status': 'equity_reit' if eligible else 'insufficient_evidence', 'reason': 'Issuer identity and property operations supported' if eligible else 'Issuer REIT identity and property operations both required', 'evidence': evidence}


def _date_from_text(text: str) -> date | None:
    m = _DATE.search(text)
    if not m:
        return None
    month = next((n for name, n in _MONTHS.items() if name.startswith(m.group(1).lower().rstrip('.'))), None)
    try:
        return date(int(m.group(3)), month, int(m.group(2))) if month else None
    except ValueError:
        return None


def _number(value: str) -> Decimal | None:
    s = value.strip().replace(',', '').replace('$', '').replace('%', '').strip()
    neg = s.startswith('(') and s.endswith(')')
    if neg:
        s = s[1:-1].strip()
    if not re.fullmatch(r'[+-]?\d+(?:\.\d+)?', s):
        return None
    try:
        n = Decimal(s)
        return -n if neg else n
    except InvalidOperation:
        return None


def _apply_share_evidence(row: dict[str, Any], doc: Mapping[str, Any], as_of: str) -> None:
    """Attach a separately verified share/split definition for this exact filing cell.

    The acquisition caller may supply share_basis_evidence records for reviewed
    source cells. A filing-level default cannot establish comparability after splits.
    """
    entries = doc.get('share_basis_evidence')
    if not isinstance(entries, (list, tuple)):
        return
    cutoff = _instant(as_of)
    usable = []
    for item in entries:
        if not isinstance(item, Mapping) or not is_real_source(item):
            continue
        published = _instant(item.get('published_at'))
        if not published or published > cutoff:
            continue
        if (item.get('target_ref') != row['source_ref'] or item.get('accession') != row['accession']
                or str(item.get('cik', '')).zfill(10) != row['cik'] or item.get('period_end') != row['period_end']
                or not all(isinstance(item.get(k), str) and item[k].strip()
                           for k in ('source_ref', 'share_class', 'split_basis', 'definition'))
                or (item.get('split_epoch') is not None and not isinstance(item['split_epoch'], str))
                or item.get('scope') != 'common' or item.get('share_basis') not in ('basic', 'diluted')):
            continue
        usable.append(item)
    if not usable:
        return
    latest = max(_instant(item['published_at']) for item in usable)
    current = [item for item in usable if _instant(item['published_at']) == latest]
    fields = ('share_class', 'share_basis', 'split_basis', 'scope', 'definition')
    if len({tuple(item[k] for k in fields) + (item.get('split_epoch'),) for item in current}) != 1:
        return
    item = current[0]
    if any(row.get(k) not in (None, 'unspecified', item[k]) for k in fields):
        return
    row.update({k: item[k] for k in fields}, split_epoch=item.get('split_epoch'), share_evidence_ref=item['source_ref'],
               share_evidence_published_at=item['published_at'])
    if latest > _instant(row['published_at']):
        row['published_at'] = item['published_at']


def _table_grid(table: list[list[tuple[str, int, int]]]) -> list[list[str]]:
    """Align multi-row headings before attributing dates and guidance labels to cells."""
    grid = []
    spanning: dict[int, tuple[int, str]] = {}
    for ri, row in enumerate(table):
        spanning = {col: cell for col, cell in spanning.items() if cell[0] > ri}
        occupied = {col: value for col, (_, value) in spanning.items()}
        ci = 0
        for text, width, height in row:
            while ci in occupied:
                ci += 1
            repeat = _number(text) is None or re.fullmatch(r'20\d{2}', text)
            for col in range(ci, ci + width):
                if col in occupied:
                    return []  # overlapping spans do not identify an unambiguous data column
                occupied[col] = text if repeat or col == ci else ''
                if height > 1:
                    spanning[col] = (ri + height, text if repeat else '')
            ci += width
        grid.append([occupied.get(col, '') for col in range(max(occupied, default=-1) + 1)])
    return grid


def _document_currency(doc: Mapping[str, Any], references: Mapping[str, list],
                       available_ids: set[int], as_of: str) -> tuple[str, Any, Any, Any]:
    """Resolve a separately dated currency note before using its denomination."""
    own_ref = doc['source_ref']
    ref = doc.get('currency_source_ref') or own_ref
    declared = doc.get('currency_published_at')
    missing = ('', None, None, doc['published_at'])
    if not isinstance(ref, str):
        return missing
    dates = []
    if declared is not None:
        published = _instant(declared)
        if not doc.get('currency_source_ref') or not published or published > _instant(as_of):
            return missing
        dates.append(declared)
    if ref != own_ref:
        matching = references.get(ref.partition('#')[0], [])
        # Keep the pre-verified external reference contract when the original
        # was not supplied. An included source's identity, mode and time prevail.
        if not matching and not declared:
            return missing
        if any(id(item) not in available_ids for item in matching):
            return missing
        if (len({item['accession'] for item in matching}) > 1 or
                len({item['sha256'] for item in matching if item.get('sha256')}) > 1):
            return missing
        dates.extend(item['published_at'] for item in matching)
    support_time = max(dates, key=_instant) if dates else None
    effective = max([doc['published_at'], *dates], key=_instant)
    return str(doc.get('currency', '')).upper(), ref, support_time, effective


def extract_reit_disclosures(documents: Sequence[Mapping[str, Any]], as_of: str, issuer_cik: str | int) -> list[dict[str, Any]]:
    """Extract reported table cells with explicit period, scale and source locator."""
    results = []
    available = _documents(documents, as_of, issuer_cik)
    available_ids = {id(doc) for doc in available}
    references = defaultdict(list)
    for document in documents:
        if isinstance(document.get('source_ref'), str):
            references[document['source_ref'].partition('#')[0]].append(document)
    for doc in available:
        denomination = _document_currency(doc, references, available_ids, as_of)
        parser = _parse(doc.get('html'))
        for ti, table in enumerate(parser.tables):
            offset = doc.get('table_index_offset', 0)
            if not isinstance(offset, int) or offset < 0:
                continue
            grid = _table_grid(table)
            title = parser.captions[ti]
            if not (_NON_ACTUAL.search(title) or _ACTUAL.search(title)):
                title = parser.table_headings[ti]
            non_actual_table = bool(_NON_ACTUAL.search(title))
            # A bridge to a projected measure may identify its reported starting
            # measure by name. Only that exact row can override the table title.
            reported_source_label = None
            bridge = _RECONCILIATION_SOURCE.search(title)
            if (non_actual_table and bridge and not _NON_ACTUAL.search(title[:bridge.end()])
                    and re.search(r'\b(?:GAAP|reported|actual)\b', bridge['description'], re.I)):
                reported_source_label = bridge['label'].strip().casefold()
            period_headers = []
            saw_data = False
            non_actual_columns: dict[int, bool] = {}
            for ri, row in enumerate(grid):
                # EDGAR uses both td and th for multilevel column headings. Track each
                # column separately so an adjacent guidance column cannot disqualify actuals.
                if not any(_number(c) is not None and not re.fullmatch(r'20\d{2}', c) for c in row):
                    if saw_data and any(_PERIOD_HEADING.search(header) for header in row):
                        period_headers.clear()
                        saw_data = False
                    period_headers.append(row)
                    if row and (_NON_ACTUAL.search(row[0]) or _ACTUAL.search(row[0])):
                        non_actual_table = bool(_NON_ACTUAL.search(row[0]))
                        non_actual_columns.clear()
                        reported_source_label = None
                    for ci, header in enumerate(row):
                        if _NON_ACTUAL.search(header):
                            non_actual_columns[ci] = True
                        elif _ACTUAL.search(header):
                            non_actual_columns[ci] = False
                else:
                    saw_data = True
                label = next((cell for cell in row if cell and _number(cell) is None and cell not in ('$', '%', '(', ')')), '')
                # The denominator must explicitly name its fund measure and its share scale.
                shares_for = []
                shares_scale = re.search(r'\bin (thousands|millions|billions)\b', label, re.I)
                if (shares_scale and re.search(r'weighted[- ]average|shares used in computing', label, re.I)
                        and re.search(r'\bshares\b', label, re.I) and re.search(r'\b(?:basic|diluted)\b', label, re.I)):
                    shares_for = [fund for fund in ('ffo', 'affo') if re.search(r'\b' + fund + r'\b', label, re.I)]
                if not label or len(label) > 200 or _NON_ACTUAL.search(label):
                    continue
                if shares_for:
                    metric = 'weighted_average_shares'
                else:
                    if re.search(r'\b(?:shares|units)\s+(?:used|outstanding|issuable)', label, re.I):
                        continue
                    if re.search(r'\bffo\b', label, re.I) and re.search(r'\baffo\b', label, re.I):
                        continue
                    total = _FUND_TOTAL.fullmatch(label)
                    if total:
                        metric = 'affo' if total['fund'].lower() in ('affo', 'adjusted funds from operations') else 'ffo'
                    else:
                        metric = next((mid for mid, pat in _RULES['metrics'] if re.search(pat, label, re.I)), None)
                if not metric:
                    continue
                per_share = not shares_for and bool(re.search(r'per (?:common |diluted |basic )?(?:share|unit)', label, re.I))
                if metric in ('ffo', 'affo') and per_share:
                    metric += '_per_share'
                unit = 'shares' if shares_for else 'USD_per_share' if per_share or metric == 'nav_per_share' else 'percent' if '%' in label or re.search(r'\b(?:growth|change|percent)\b', label, re.I) else 'USD'
                context = parser.table_contexts[ti] + ' ' + ' '.join(' '.join(r) for r in grid[max(0, ri-12):ri])
                scale_match = re.search(r'\bin\s+(thousands|millions|billions)\b', context, re.I)
                scale = {'thousands': 1000, 'millions': 1000000, 'billions': 1000000000}.get(scale_match.group(1).lower(), 1) if scale_match and unit == 'USD' else 1
                basis = 'affo' if metric.startswith('affo') else 'core_ffo' if re.search(r'\bcore\b', label, re.I) else 'normalized_ffo' if re.search(r'\bnormalized\b', label, re.I) else 'ffo' if metric.startswith('ffo') else 'gaap' if metric in ('net_income', 'property_depreciation', 'property_sale_gain') else 'reported'
                for ci, cell in enumerate(row):
                    val = _number(cell)
                    default_non_actual = non_actual_table and label.casefold() != reported_source_label
                    if val is None or non_actual_columns.get(ci, default_non_actual):
                        continue
                    cell_unit = 'percent' if '%' in cell or (ci + 1 < len(row) and row[ci + 1].strip() == '%') else unit
                    currency, currency_ref, currency_time, effective_time = denomination
                    if not currency and re.search(r'\b(?:US|U\.S\.)\s+dollars?\b', context, re.I):
                        currency = 'USD'
                        currency_ref = doc['source_ref']
                        currency_time = None
                        effective_time = doc['published_at']
                    if cell_unit == 'USD' and not scale_match:
                        continue
                    if cell_unit in ('USD', 'USD_per_share') and currency != 'USD':
                        continue
                    cell_scale = scale if cell_unit == 'USD' else 1
                    if cell_unit == 'shares':
                        cell_scale = {'thousands': 1000, 'millions': 1000000, 'billions': 1000000000}[shares_scale[1].lower()]
                    headers = ' '.join(r[ci] for r in period_headers if ci < len(r) and r[ci])
                    # A local table or column currency overrides the issuer reporting currency.
                    if cell_unit != 'percent' and re.search(
                        r'\b(?:CAD|EUR|GBP|AUD|JPY|Canadian dollars?|Australian dollars?|euros?)\b|(?:C|A)\$|[€£¥]',
                        ' '.join((label, headers, cell, parser.table_contexts[ti][-160:])), re.I,
                    ):
                        continue
                    end = _date_from_text(headers)
                    if end is None:
                        year = re.search(r'\b(20\d{2})\b', headers)
                        monthday = re.search(r'\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2})\b', headers, re.I)
                        if year and monthday:
                            end = _date_from_text(f'{monthday.group(1)} {monthday.group(2)}, {year.group(1)}')
                    if end is None or end > _instant(doc["published_at"]).date():
                        continue
                    # Require the duration to be explicitly stated by the table.
                    duration_text = headers
                    dur = re.search(r'\b(three|six|nine|twelve|year|years|quarter)\s+(?:months?\s+)?ended\b', duration_text, re.I)
                    start = None
                    if dur and end.day == monthrange(end.year, end.month)[1]:
                        months = {'three': 3, 'six': 6, 'nine': 9, 'twelve': 12, 'year': 12, 'years': 12, 'quarter': 3}[dur.group(1).lower()]
                        month_index = end.year * 12 + end.month - months
                        year, month0 = divmod(month_index, 12)
                        start = date(year, month0 + 1, 1).isoformat()
                    if metric != 'nav_per_share' and start is None:
                        continue
                    monetary = cell_unit in ('USD', 'USD_per_share')
                    common = bool(re.search(r'\bcommon\b', label, re.I))
                    consolidated = bool(re.search(r'\bconsolidated\b', label, re.I))
                    share_basis = None
                    if metric in ('weighted_average_shares', 'ffo', 'affo') or per_share:
                        if re.search(r'\bdiluted\b', label, re.I):
                            share_basis = 'diluted'
                        elif re.search(r'\bbasic\b', label, re.I):
                            share_basis = 'basic'
                    fact = {
                        'cik': str(int(doc['cik'])).zfill(10),
                        'metric_id': metric, 'value': format(val * cell_scale, 'f'),
                        'unit': cell_unit, 'period_start': start, 'period_end': end.isoformat(),
                        'published_at': effective_time if monetary else doc['published_at'],
                        'filing_published_at': doc['published_at'], 'accession': doc['accession'],
                        'basis': basis, 'scope': 'common' if common else 'consolidated' if consolidated else 'unspecified',
                        'cohort': None, 'currency_source_ref': currency_ref if monetary else None,
                        'currency_published_at': currency_time if monetary else None,
                        'share_class': 'common' if per_share and common else None,
                        'share_basis': share_basis, 'split_basis': None,
                        'source_ref': f"{doc['source_ref']}#table={ti + 1 + offset}&row={ri + 1}&column={ci + 1}",
                        'source_sha256': doc.get('sha256'), 'raw_label': label, 'raw_value': cell,
                        'column_label': headers, 'scale': cell_scale,
                        'period_kind': (
                            'ytd' if re.search(r'\bytd\b|year[- ]to[- ]date', headers, re.I)
                            else {3: 'quarter', 6: 'half_year', 9: 'nine_months', 12: 'annual'}.get(months)
                            if start else 'instant'
                        ),
                    }
                    if shares_for:
                        fact['applies_to'] = shares_for
                    if metric in ('weighted_average_shares', 'ffo', 'affo', 'ffo_per_share', 'affo_per_share', 'nav_per_share'):
                        _apply_share_evidence(fact, doc, as_of)
                    results.append(fact)
    return results
