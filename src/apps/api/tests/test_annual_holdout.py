from decimal import Decimal
import pytest
from scripts.validate_annual_holdout import Gap, forecast, values, summary


def make_period(r, ocf, s):
    return {'facts': {k:{'value':str(v)} for k,v in dict(revenue=r, ocf=ocf, capex=0, shares=s).items()}}


def test_only_one_forecast_driver_changes_at_each_step():
    row = forecast(make_period(100, 20, 10), make_period(110, 11, 11))
    assert row['counter_flag']
    assert row['forecasts'] == dict(production_proxy='1.10',flat='1.00',fixed6='1.06',
                                    conversion_only='1.65',conversion_and_shares='1.50')
    with pytest.raises(Gap, match='nonpositive_origin'):
        forecast(make_period(100, 20, 10), make_period(110, -11, 11))


def test_restatement_from_another_accession_is_never_input():
    filing = dict(accession='old', end='2023-12-31', filed='2024-02-01')
    row = dict(accn='old',start='2023-01-01',end=filing['end'],filed=filing['filed'],form='10-K', val=100)
    rows = [row,{**row, 'accn':'new','val':150},{**row,'start':'2023-10-01','val':33}]
    doc = {'facts':{'us-gaap':{'Revenues':{'units':{'USD':rows}}}}}
    assert values(doc,'revenue',filing,filing['end'])['value'] == '100'
    rows.append({**row,'val':120})
    with pytest.raises(Gap, match='conflicting'):
        values(doc,'revenue',filing,filing['end'])


def test_repeated_years_do_not_count_as_separate_issuers():
    def scored(x):
        return dict(errors={k:str(x) for k in ('production_proxy','flat','fixed6','conversion_only','conversion_and_shares')},
                    origin_fcf='10', counter_flag=True)
    report=summary([dict(issuer='a',cases=[scored(2),scored(2)]),
                    dict(issuer='b',cases=[scored(4),dict(gap='scope')])])
    assert report['models']['flat']['mean_scaled_error']==Decimal('.3')
    assert report['total']==4 and report['scored']==3 and report['flagged']['equal']==3
