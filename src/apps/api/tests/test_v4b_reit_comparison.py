from dataclasses import replace
from datetime import date, datetime, timezone
from decimal import Decimal

from app.research_reit_comparison import (
    ReitObservation, compare_reit_peers, match_reit_call, reit_peer_watch,
)


def dt(day):
    return datetime(2026, 2, day, tzinfo=timezone.utc)


def obs(cik, value, **changes):
    base = ReitObservation(
        cik=cik, value=Decimal(value), metric_id="same_store_noi_growth_pct", unit="percent",
        start=date(2025, 1, 1), end=date(2025, 12, 31), published=dt(2),
        source_ref=f"filing-{cik}#table-4", basis="cash", scope="proportionate",
        property_type="industrial", peer_definition="v1:cash-same-store-yoy",
    )
    return replace(base, **changes)


def test_period_definition_and_effective_n_with_new_revision():
    subject = obs("51", "2")
    peers = [subject, obs("52", "2.5"), obs("53", "4.5"),
             obs("53", "8", published=dt(3)), obs("54", "12", peer_definition=""),
             obs("55", "11", property_type="towers"), obs("56", "7", kind="guidance")]
    before = compare_reit_peers(subject, peers, as_of=dt(2))
    assert before.median == Decimal("3.5")
    assert {r.cik for r in before.included} == {"0000000052", "0000000053"}
    assert set(before.excluded.values()) == {"incompatible_property_type", "incompatible_peer_definition", "incompatible_kind"}
    after = compare_reit_peers(subject, peers, as_of=dt(3))
    assert after.primary_minus_median == Decimal("-3.25")
    options = dict(floor_pp=Decimal("-1"), hysteresis_pp=Decimal("0.5"))
    assert reit_peer_watch(before, **options) == "alert"
    assert reit_peer_watch(before, last_alerted_spread_pp=Decimal("-1.5"), **options) == "unchanged"
    assert reit_peer_watch(after, last_alerted_spread_pp=Decimal("-1.5"), **options) == "alert"


def test_single_peer_conflicting_inputs_and_empty_primary_definition():
    s = obs("1", "0")
    r = compare_reit_peers(s, [obs("2", "0"), obs("3", "4"), obs("3", "5")], as_of=dt(2))
    assert r.median is None and len(r.included) == 1
    assert r.excluded == {"0000000003": "conflicting_values"}
    assert reit_peer_watch(r, floor_pp=Decimal("-2"), hysteresis_pp=Decimal("1")) == "insufficient_evidence"
    s = replace(s, peer_definition="")
    assert compare_reit_peers(s, [obs("2", "1", peer_definition="")], as_of=dt(2)).included == ()


def test_call_checks_actual_period_scope_basis_cohort_and_first_publication():
    claim = obs("5", "3.5", source_ref="call#claim-2", cohort="2025-same-store-pool")
    first = replace(claim, value=Decimal("3.4"), published=dt(4), source_ref="initial-filing#row-7")
    later = replace(first, value=Decimal("3.5"), published=dt(5), source_ref="amendment#row-7")
    assert match_reit_call(claim, [first], as_of=dt(3)).status == "unverified"
    match = match_reit_call(claim, [first, later], as_of=dt(7))
    assert (match.status, match.evidence) == ("contradicted", ("initial-filing#row-7",))
    assert match_reit_call(claim, [first], as_of=dt(7), absolute_tolerance=Decimal("0.1")).status == "supported"
    for other in [replace(first, scope="whole_portfolio"), replace(first, cohort="other"),
                  replace(first, basis="GAAP"), replace(first, kind="guidance"),
                  replace(first, source_ref="call#other-claim"), replace(first, end=date(2025, 9, 30))]:
        assert match_reit_call(claim, [other], as_of=dt(7)).status == "unverified"


def test_peer_redefinition_supersedes_prior_basis():
    primary = obs("1", "3")
    entries = [obs("2", "1.5"), obs("3", "2"),
               obs("3", "4", basis="gaap", published=dt(3))]
    qualified = compare_reit_peers(primary, entries, as_of=dt(2))
    assert qualified.median == Decimal("1.75")
    restated = compare_reit_peers(primary, entries, as_of=dt(3))
    assert restated.excluded == {"0000000003": "incompatible_basis"} and restated.median is None


def test_newer_retail_disclosure_does_not_replace_industrial_peer():
    subject = obs('1', '2')
    first = obs('2', '4')
    industrial = obs('3', '6')
    retail = replace(industrial, value=Decimal('7'), property_type='retail',
                     published=dt(3), source_ref='filing-3#retail')
    options = dict(floor_pp=Decimal('-2'), hysteresis_pp=Decimal('0.5'))
    before = compare_reit_peers(subject, [first, industrial], as_of=dt(3))
    assert before.median == Decimal('5')
    after = compare_reit_peers(subject, [first, industrial, retail], as_of=dt(3))
    assert after.median == Decimal('5')
    assert after.included == (first, industrial)
    assert reit_peer_watch(after, **options) == 'alert'


def test_same_value_cannot_verify_a_call_with_a_different_noi_definition():
    claim = obs('5', '3.5', source_ref='call#claim', cohort='2025-same-store',
                peer_definition='cash-noi-excludes-development')
    verified = replace(claim, source_ref='filing#actual', published=dt(4))
    assert match_reit_call(claim, [verified], as_of=dt(5)).status == 'supported'
    for mismatch in (replace(verified, peer_definition='cash-noi-includes-development'),
                     replace(verified, peer_definition=''),
                     replace(verified, property_type='retail')):
        assert match_reit_call(claim, [mismatch], as_of=dt(5)).status == 'unverified'
    assert match_reit_call(replace(claim, peer_definition=''),
                           [replace(verified, peer_definition='')], as_of=dt(5)).status == 'unverified'
