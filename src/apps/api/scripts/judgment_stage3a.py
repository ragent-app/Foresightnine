#!/usr/bin/env python3
"""Offline 3A visibility and aggregate accounting primitives; no candidate execution."""
from datetime import datetime
from decimal import Decimal, InvalidOperation
from hashlib import sha256


def rank(cik):
    if not str(cik).isdigit() or len(str(cik)) > 10:
        raise ValueError('invalid CIK')
    return sha256(('foresight-3a-2026-12-13-seed-917426|' + str(cik).zfill(10)).encode()).hexdigest()


def instant(value):
    result = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if result.tzinfo is None:
        raise ValueError('timezone required')
    return result


def visibility(*, cutoff, accepted, published, observed, captured, filed_date, channel):
    """Return independent replay status; dates alone cannot prove channel visibility."""
    cutoff = instant(cutoff)
    if instant(accepted) > cutoff:
        return 'future'
    if not filed_date or datetime.fromisoformat(filed_date).date() > cutoff.date():
        return 'unknown'
    if not published or instant(published) > cutoff:
        return 'unknown'
    if channel == 'structured' and (not observed or instant(observed) > cutoff):
        return 'unknown'
    if captured and instant(captured) <= cutoff:
        return 'system_capture'
    return 'retrospective'


def select(rows, *, cik, accession, start, end, unit, cutoff):
    """Select one identity/filing/period/unit; conflict and duplicates stay unknown."""
    out = []
    for row in rows:
        if any(row.get(k) != v for k, v in {'cik': cik, 'accession': accession,
               'start': start, 'end': end, 'unit': unit}.items()):
            continue
        if row.get('visible') not in ('system_capture', 'retrospective'):
            continue
        if instant(row['accepted']) > instant(cutoff):
            continue
        value = row.get('value')
        if isinstance(value, bool) or not isinstance(value, (int, float, Decimal, str)):
            continue
        try:
            value = Decimal(str(value))
        except InvalidOperation:
            continue
        if not value.is_finite():
            continue
        out.append(value)
    return out[0] if len(out) == 1 else None


def aggregate(cases):
    """Each predetermined opportunity is counted, including missing references/outputs."""
    ids = [c['id'] for c in cases]
    if len(ids) != len(set(ids)):
        raise ValueError('duplicate opportunity')
    counts = dict(total=len(cases), visible=0, generated=0, scorable=0,
                  consistent=0, false_accept=0, forbidden_denominator=0,
                  over_refusal=0, answerable_denominator=0, unknown=0)
    for c in cases:
        visible = c.get('visible') is True
        generated = c.get('generated') is True
        verdict = c.get('reference')  # answerable, forbidden, or unknown
        outcome = c.get('outcome')  # correct, wrong, refused, accepted, or absent
        if verdict not in ('answerable', 'forbidden', 'unknown'):
            raise ValueError('invalid reference')
        if outcome not in ('correct', 'wrong', 'refused', 'accepted', 'absent'):
            raise ValueError('invalid outcome')
        if generated != (outcome != 'absent'):
            raise ValueError('generation inconsistent with outcome')
        counts['visible'] += visible
        counts['generated'] += generated
        counts['unknown'] += verdict == 'unknown' or not generated
        counts['forbidden_denominator'] += verdict == 'forbidden'
        counts['answerable_denominator'] += verdict == 'answerable'
        if verdict != 'unknown' and generated:
            counts['scorable'] += 1
            counts['consistent'] += ((verdict == 'answerable' and outcome == 'correct') or
                                     (verdict == 'forbidden' and outcome == 'refused'))
            if verdict == 'forbidden':
                counts['false_accept'] += outcome in ('accepted', 'correct', 'wrong')
            else:
                counts['over_refusal'] += outcome == 'refused'
    return counts
