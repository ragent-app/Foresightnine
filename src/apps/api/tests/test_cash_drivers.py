from decimal import Decimal as D
from datetime import date
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location('cash_drivers', Path(__file__).resolve().parents[1] / 'scripts' / 'validate_cash_drivers.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def snap(revenue, ocf, capex, shares, tag='same'):
    return {'fields': {k: {'value': str(v), 'tag': tag} for k,v in
                       zip(module.FIELDS, (revenue, ocf, capex, shares))}}


def test_driver_and_ablations():
    result = module.calculate(snap(100,30,10,10),snap(110,33,11,11),snap(121,36,11,11))
    assert result['actual'] == '2.27'
    assert result['forecast']['production'] == '2.20'
    assert result['forecast']['driver'] == '2.00'
    assert result['forecast']['no_share_trend'] == '2.20'
    assert result['forecast']['no_margin_smoothing'] == '2.00'
    assert result['interval_observation']['driver']['status'] == 'within'


def test_missing_and_tag_change_never_impute():
    prior, start, end = snap(100,30,10,10),snap(110,33,11,11),snap(121,36,11,11)
    start['fields']['shares']['value'] = None
    assert module.calculate(prior,start,end)['missing'] == 'incomplete_fields'
    start = snap(110,33,11,11,'other')
    assert module.calculate(prior,start,end)['missing'] == 'changed_tag'


def test_selector_excludes_late_filings():
    def fact(value, filed, accession):
        return {'start':'2022-10-01','end':'2023-09-30','filed':filed,'val':value,'accn':accession,'form':'10-K'}
    doc = {'facts':{'us-gaap':{'Revenues':{'units':{'USD':[
        fact(100,'2023-11-01','old'),fact(999,'2023-12-11','future')]}}}}}
    value, sources, _ = module.select(doc,'revenue',date(2023,9,30),date(2023,12,11))
    assert value == D(100)
    assert sources == {'old'}
