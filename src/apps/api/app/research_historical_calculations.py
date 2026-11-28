"""Bind a historical calculation to the current request before delivering it."""
from __future__ import annotations

from dataclasses import dataclass, replace
from hashlib import sha256
import re
import unicodedata
from typing import Any, Mapping

from .model_protocol import canonical_json_dumps
from .research_evidence_requirements import _period_key
from .storage import _drop_legacy_null_fields

_YEAR = r'(?:19|20)[0-9]{2}'
_QUARTER = rf'(?:Q[1-4]\s*{_YEAR}|{_YEAR}\s*(?:Q[1-4]|年\s*第?\s*[一二三四1-4]\s*季度))'
ORDERED_SUBTRACTION = re.compile(
    rf'(?<![A-Za-z0-9])({_QUARTER})\s*(?:minus|减去?|−|–|-)\s*({_QUARTER})(?![A-Za-z0-9])', re.I,
)
_ID = re.compile(r'(?<![A-Za-z0-9_-])calc-[A-Za-z0-9_-]+')
_ORDINALS = ('first', 'second', 'third', 'fourth', 'fifth', 'sixth', 'seventh', 'eighth', 'ninth', 'tenth')
_TURN = re.compile(rf'\b(?:({"|".join(_ORDINALS)})\s+turn|turn\s+([0-9]+))\b|第\s*([0-9]+|[一二三四五六七八九十])\s*轮', re.I)
_HISTORICAL = re.compile(r'\b(?:saved|historical|earlier|previous|original)\b|历史|此前|保存|原始', re.I)
_SAVED_CALCULATION = re.compile(r'\b(?:saved|historical)\s+(?:calculation|difference|result)\b|(?:保存的|历史)计算', re.I)
_CALCULATION = re.compile(r'\b(?:calculation|difference|subtraction|result|amount)\b|计算|差额|差值|结果|金额', re.I)
_SUBTRACTION = re.compile(r'\b(?:difference|subtraction)\b|差额|差值|相减', re.I)
_RECALCULATE = re.compile(r'\b(?:recalculat\w*|recomput\w*|revers\w*|updat\w*|modify)\b|重算|重新计算|反向|更新|修改', re.I)

# A receipt-only shortcut recognizes a small vocabulary for referring to saved
# output. Any remaining words could carry another constraint or deliverable.
_LOOKUP_WORDS = frozenset('''
    a amount as at by calculation difference from for give historical how i in
    its me much number of original prior previous read result retrieve saved
    show source subtraction tell that the this to value was what with
    per common share shares percentage point points percent
'''.split())
_LOOKUP_CN = re.compile(
    r'(?:请|给出|提供|显示|返回|读取|告诉我|查阅|历史|此前|原始|原来的|原|保存|记录|计算|差额|差值|'
    r'结果|金额|来源|是多少|多少|是什么|那笔|这笔|这项|这条|的|为|及其|及|以及|单位|每股|百分点|百分比)+'
)
_CURRENCY = re.compile(r'(?<![A-Za-z])(?:USD|EUR|GBP|JPY|CNY|KRW|CAD|AUD|CHF|HKD)(?![A-Za-z])|美元|欧元|英镑|日元|人民币|韩元', re.I)
_CURRENCY_NAMES = dict(zip(('美元', '欧元', '英镑', '日元', '人民币', '韩元'), ('USD', 'EUR', 'GBP', 'JPY', 'CNY', 'KRW')))


@dataclass(frozen=True)
class HistoricalCalculationMatch:
    status: str
    message: str = ''
    calculation_id: str | None = None
    fact_ids: tuple[str, ...] = ()
    binding: str | None = None


def _normalized(text: str) -> str:
    return ' '.join(''.join(ch if ch.isalnum() else ' ' for ch in unicodedata.normalize('NFKC', text).casefold()).split())


def metric_label(fact: Mapping[str, Any]) -> str:
    label = str(fact.get('label') or '').casefold().strip()
    period = str(fact.get('period') or '')
    normalized = _normalized(label)
    period_label = _normalized(period)
    if period_label and _period_key(period) is not None and normalized.endswith(' ' + period_label):
        return normalized[:-(len(period_label) + 1)]
    suffix = re.search(r'(?:\s|[,，@:(-])+\s*(q[1-4])\s*((?:19|20)\d{2})\s*[)]?\s*$', label)
    if suffix and _period_key(period) == (int(suffix[2]), suffix[1]):
        label = label[:suffix.start()]
    return _normalized(label)


def unit_compatible(question: str, calc: Mapping[str, Any]) -> bool:
    unit = str(calc.get('unit') or '').casefold()
    currency = str(calc.get('currency') or '').upper()
    if any(_CURRENCY_NAMES.get(m[0], m[0].upper()) != currency for m in _CURRENCY.finditer(question)):
        return False
    points = bool(re.search(r'percentage\s+points?|百分点', question, re.I))
    if points and 'point' not in unit and '百分点' not in unit:
        return False
    if not points and re.search(r'\bpercent(?:age)?\b|%|百分比', question, re.I) and '%' not in unit and 'percent' not in unit:
        return False
    if re.search(r'per (?:common )?share|每股', question, re.I) and not re.search(r'per (?:common )?share|/share|每股', unit, re.I):
        return False
    return True


def _turn_index(match: re.Match[str]) -> int:
    if match[1]:
        return _ORDINALS.index(match[1].casefold()) + 1
    raw = match[2] or match[3]
    return int(raw) if raw.isascii() else '一二三四五六七八九十'.index(raw) + 1


def _lookup_text_matches(residual: str, facts: list[Mapping[str, Any]]) -> bool:
    if re.search(r'[+−=÷×]|(?<!\w)-(?!\w)', residual):
        return False
    text = _normalized(_CURRENCY.sub(' ', residual))
    labels = {metric_label(fact) for fact in facts}
    if len(labels) == 1 and (label := next(iter(labels))):
        if label.isascii():
            text = re.sub(rf'(?<!\w){re.escape(label)}(?!\w)', ' ', text)
        else:
            text = text.replace(label, ' ')
    text = _LOOKUP_CN.sub(' ', text)
    return set(text.split()) <= _LOOKUP_WORDS


def _binding(question: str, state: dict, calc: Mapping[str, Any], facts: list[Mapping[str, Any]],
             sources: Mapping[str, Any]) -> str:
    return sha256(canonical_json_dumps(_drop_legacy_null_fields({
        'version': 1,
        'parent_version_id': state.get('prior_parent_version_id'),
        'question': question,
        'user_instructions': [(row.get('sequence'), row.get('text')) for row in state.get('user_instructions', [])],
        'calculation': calc,
        'sources': [{'source_id': f['source_id'], 'content_sha256': sources[f['source_id']].content_sha256,
                     'start': f.get('character_start'), 'end': f.get('character_end'), 'label': f.get('label')}
                    for f in facts],
    })).encode()).hexdigest()


def resolve_historical_calculation(question: str, state: dict, sources: Mapping[str, Any], as_of: Any) -> HistoricalCalculationMatch | None:
    """Return a scoped verdict for saved-calculation queries and None for other research."""
    from .research_observations import verified_partial_calculation_ids

    ids = list(_ID.finditer(question))
    turns = list(_TURN.finditer(question))
    operations = list(ORDERED_SUBTRACTION.finditer(question))
    if not ids and not (turns and (operations or _CALCULATION.search(question))
                        or operations and _HISTORICAL.search(question) or _SAVED_CALCULATION.search(question)):
        return None
    instructions = state.get('user_instructions') or []
    if instructions:
        # A later standalone lookup may replace the old one. An instruction
        # that only changes part of the request needs interpretation first.
        latest = instructions[-1].get('text') or ''
        revised = resolve_historical_calculation(latest, {**state, 'user_instructions': []}, sources, as_of)
        if revised is not None and revised.status == 'matched':
            calculation = next(row for row in state['prior_calculations'] if row['calculation_id'] == revised.calculation_id)
            facts_by_id = {row['fact_id']: row for row in state['prior_facts']}
            revised_facts = [facts_by_id[fid] for fid in revised.fact_ids]
            return replace(revised, binding=_binding(question, state, calculation, revised_facts, sources))
        if revised is not None:
            return revised
        return HistoricalCalculationMatch('needs_review', '追加指令改变了历史计算请求，请重新核对计算范围。')
    if _RECALCULATE.search(question):
        return HistoricalCalculationMatch('recalculate')
    if len({m[0] for m in ids}) > 1 or len({_turn_index(m) for m in turns}) > 1 or len(operations) > 1:
        return HistoricalCalculationMatch('needs_review', '请明确这次要查看的计算记录、轮次和操作数。')

    requested_id = ids[0][0] if ids else None
    requested_turn = _turn_index(turns[0]) if turns else None
    desired_periods = tuple(_period_key(value) for value in operations[0].groups()) if operations else ()
    requires_subtraction = bool(operations or _SUBTRACTION.search(question))
    residual = question
    for match in sorted([*ids, *turns, *operations], key=lambda m: m.start(), reverse=True):
        residual = residual[:match.start()] + ' ' + residual[match.end():]
    facts = {f.get('fact_id'): f for f in state.get('prior_facts', ()) if isinstance(f, Mapping)}
    turns_by_id = {t.get('turn_id'): t.get('index') for t in state.get('prior_turns', ()) if isinstance(t, Mapping)}
    matching = []
    for record in state.get('prior_calculations', ()):
        if not isinstance(record, Mapping):
            continue
        cid = record.get('calculation_id')
        if not cid or requested_id is not None and cid != requested_id:
            continue
        operands = [facts.get(i.get('fact_id')) for i in record.get('inputs', ()) if isinstance(i, Mapping)]
        if not operands or len(operands) != len(record['inputs']) or any(not fact for fact in operands):
            continue
        operand_ids = tuple(f['fact_id'] for f in operands)
        verified = requested_id is not None and cid in verified_partial_calculation_ids(
            {**state, 'facts': [], 'calculations': []}, sources, as_of, fact_ids=set(operand_ids), calculation_ids={cid},
        )
        if requested_id is not None and not verified:
            continue
        turn = turns_by_id.get(record.get('turn_id'))
        if turn != requested_turn and requested_turn is not None:
            if requested_id and turn is not None:
                return HistoricalCalculationMatch('conflict', f'该计算 ID 属于第 {turn} 轮，你指定了第 {requested_turn} 轮。请确认以计算 ID 还是轮次为准。')
            continue
        periods = tuple(_period_key(str(fact.get('period') or '')) for fact in operands)
        wrong_formula = requires_subtraction and record.get('formula_id') not in ('difference', 'subtract')
        if wrong_formula or desired_periods and periods != desired_periods:
            if requested_id and (wrong_formula or all(periods)):
                return HistoricalCalculationMatch('conflict', '该计算 ID 的公式或操作数顺序与本次请求冲突。请确认要查看原计算，还是按本次顺序重新计算。')
            continue
        if not unit_compatible(question, record):
            if requested_id:
                return HistoricalCalculationMatch('conflict', '该计算 ID 的单位或币种与本次请求冲突。请确认要查看的口径。')
            continue
        if not _lookup_text_matches(residual, operands):
            continue
        if verified or cid in verified_partial_calculation_ids({**state, 'facts': [], 'calculations': []}, sources, as_of,
                                                               fact_ids=set(operand_ids), calculation_ids={cid}):
            matching.append(HistoricalCalculationMatch('matched', calculation_id=cid, fact_ids=operand_ids,
                                                        binding=_binding(question, state, record, operands, sources)))
    if len(matching) == 1:
        return matching[0]
    if matching:
        return HistoricalCalculationMatch('needs_review', '找到多笔符合条件的历史计算，请指定要查看的计算。')
    return HistoricalCalculationMatch('needs_review', '未能确认哪笔历史计算同时符合本次指定的指标、轮次、顺序和口径。')


def saved_historical_binding_valid(question: str, state: dict, sources: Mapping[str, Any], as_of: Any,
                                   *, parent_version_id: str | None = None) -> bool:
    """Recheck a finished historical submission across crash recovery."""
    submission = state.get('submission') or {}
    stored = submission.get('historical_binding')
    current = resolve_historical_calculation(question, state, sources, as_of)
    if not stored and (current is None or current.status == 'recalculate'):
        return True
    return bool(stored and current is not None and current.status == 'matched' and current.binding == stored
                and current.calculation_id == submission.get('historical_calculation_id')
                and (parent_version_id is None or state.get('prior_parent_version_id') == parent_version_id))
