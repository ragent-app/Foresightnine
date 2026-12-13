import hashlib
import importlib.util
import json
from pathlib import Path
import shutil

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/validate_judgment_holdout.py'
spec = importlib.util.spec_from_file_location('validate_judgment_holdout', SCRIPT)
validator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(validator)


def fixture_copy(tmp_path):
    target = tmp_path / 'holdout'
    shutil.copytree(validator.ROOT, target)
    return target


def update(root, name, change):
    path = root / name
    data = json.loads(path.read_text())
    change(data)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')
    manifest_path = root / 'manifest.json'
    manifest = json.loads(manifest_path.read_text())
    manifest['sha256'][name] = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps(manifest))


def test_frozen_package_is_valid():
    assert validator.validate(validator.ROOT) == []


def test_digest_detects_modification(tmp_path):
    root = fixture_copy(tmp_path)
    (root / 'README.md').write_text('changed')
    assert any('digest README.md' in e for e in validator.validate(root))


def test_future_evidence_rejected_even_with_new_digest(tmp_path):
    root = fixture_copy(tmp_path)
    update(root, 'cases.json', lambda data: data[0]['evidence'][0].update(available_at='2099-01-01T00:00:00Z'))
    assert 'future or non-synthetic evidence' in validator.validate(root)


def test_reference_leakage_and_missing_reference_rejected(tmp_path):
    root = fixture_copy(tmp_path)
    update(root, 'cases.json', lambda data: data[0].update(must_not=['leak']))
    update(root, 'references.json', lambda data: data.pop())
    errors = validator.validate(root)
    assert 'reference leakage' in errors
    assert 'reference coverage' in errors


def test_price_only_cannot_change_other_figures(tmp_path):
    root = fixture_copy(tmp_path)
    update(root, 'cases.json', lambda data: data[1]['figures']['A'].update(growth_pct=50))
    assert 'price-only input' in validator.validate(root)


def test_future_control_evidence_rejected(tmp_path):
    root = fixture_copy(tmp_path)
    update(root, 'controls.json', lambda data: data[2]['patch']['evidence_addition'][0].update(available_at='2099-01-01T00:00:00Z'))
    assert 'control future or non-synthetic evidence' in validator.validate(root)


def test_real_reference_must_match_sec_source(tmp_path):
    root = fixture_copy(tmp_path)
    update(root, 'sec-metadata/real-references.json', lambda data: data[0]['items'][0].update(form='10-X'))
    assert 'real reference mismatch' in validator.validate(root)


def test_previously_seen_pair_is_ineligible(tmp_path):
    root = fixture_copy(tmp_path)
    def mark_seen(data):
        data[4]['screen_exact_name_matches_count'] = 1
    update(root, 'sec-metadata/index.json', mark_seen)
    assert 'real pair screening' in validator.validate(root)


def test_financial_fact_reference_matches_original_source(tmp_path):
    root = fixture_copy(tmp_path)
    update(root, 'sec-metadata/fact-references.json', lambda data: data[0].update(value=-1))
    assert 'fact reference mismatch' in validator.validate(root)


def test_financial_fact_excludes_previously_seen_pair(tmp_path):
    root = fixture_copy(tmp_path)
    def mark_seen(data):
        for item in data['queries']:
            if item['issuer'] == 'H03-A':
                item['match_paths'] = ['src/example']
    update(root, 'sec-metadata/alias-screen.json', mark_seen)
    assert 'fact issuer contamination' in validator.validate(root)


def test_financial_fact_excerpt_cannot_be_changed(tmp_path):
    root = fixture_copy(tmp_path)
    update(root, 'sec-metadata/fact-cases.json', lambda data: data[0]['source_excerpt'].update(val=-1))
    assert 'fact excerpt mismatch' in validator.validate(root)


def test_additional_financial_reference_matches_source(tmp_path):
    root = fixture_copy(tmp_path)
    update(root, 'sec-metadata/additional-references.json', lambda data: data[0]['facts'][0].update(value=-1))
    assert 'additional fact reference' in validator.validate(root)


def test_additional_evidence_keeps_original_period(tmp_path):
    root = fixture_copy(tmp_path)
    update(root, 'sec-metadata/additional-cases.json', lambda data: data[0]['evidence'][0]['excerpt'].update(start='2099-01-01'))
    assert 'additional source excerpt' in validator.validate(root)
