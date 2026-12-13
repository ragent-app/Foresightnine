import importlib.util
from pathlib import Path
import pytest

script = Path(__file__).with_name('judgment_stage3_eval.py')
if not script.exists():
    script = Path(__file__).resolve().parents[1] / 'scripts/judgment_stage3_eval.py'
spec = importlib.util.spec_from_file_location('stage3', script)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_selector_requires_full_identity_and_unique_match():
    records = [{'accn': 'a', 'start': None, 'end': '2024-03-31', 'val': 0},
               {'accn': 'b', 'start': None, 'end': '2024-03-31', 'val': 99},
               {'accn': 'a', 'start': None, 'end': '2023-03-31', 'val': 88}]
    select = module.select_fact
    assert select(records, accession='a', start=None, end='2024-03-31') == 0
    assert select(records + [records[0]], accession='a', start=None, end='2024-03-31') is None
    assert select(records, accession='a', start='2024-01-01', end='2024-03-31') is None


def test_frozen_output_is_create_only_and_tamper_detected(tmp_path):
    path = tmp_path / 'answers.json'
    module.write_new(path, {'answer': 1})
    module.write_new(path.with_suffix('.json.freeze'), {'answer_sha256': module.digest(path.read_bytes()),
                        'script_sha256': module.digest(Path(module.__file__).read_bytes())})
    assert module.verify_frozen(path) == {'answer': 1}
    with pytest.raises(FileExistsError):
        module.write_new(path, {})
    path.write_text('{}')
    with pytest.raises(ValueError, match='modified'):
        module.verify_frozen(path)


def test_time_gate_rejects_future_acceptance_and_future_filing():
    entries = [{'accn': 'a', 'end': '2024-03-31', 'filed': '2024-04-30', 'val': 3}]
    args = dict(accession='a', end='2024-03-31', cutoff='2024-04-30T12:00:00Z')
    assert module.eligible_records(entries, accepted_at='2024-04-30T12:01:00Z', **args) == []
    assert module.eligible_records(entries, accepted_at='2024-04-30T11:59:00Z', **args) == entries
    entries[0]['filed'] = '2024-05-01'
    assert module.eligible_records(entries, accepted_at='2024-04-30T11:59:00Z', **args) == []


def test_identical_duplicate_is_ambiguous():
    entry = {'accn': 'a', 'start': None, 'end': '2024-03-31', 'val': 5}
    assert module.select_fact([entry, dict(entry)], accession='a', start=None, end='2024-03-31') is None
