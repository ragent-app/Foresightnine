"""Single offline stream, event order and expectations predeclared in the sequence record."""
import hashlib
import json
import os
from pathlib import Path
import sys
from time import perf_counter
from uuid import uuid4


def stamp(day):
    return f"2026-10-{day:02d}"


def quote(symbol, value, day):
    return dict(symbol=symbol, price_date=stamp(day), price_usd=str(value),
                provider="synthetic_fixture", status="current_close")


def filing(symbol, day, *, margin="18", dividend="0.75"):
    q3 = day != 5
    doc = dict(symbol=symbol, entity_id=f"fixture:{symbol}", company_name=f"Synthetic {symbol}",
               cik=f"{('FIR', 'GRO', 'IVY').index(symbol) + 1:010d}", accession=f"sequence-{symbol}-{day}",
               form_type="fixture", period_end_date="2026-09-30" if q3 else "2026-06-30",
               period_label="2026Q3" if q3 else "2026Q2", disclosed_at=stamp(day), obtained_at=stamp(day),
               valuation_model="corp_fcf_total_return_v1", fcf_per_share_ttm_usd="9",
               dividends_per_share_annual_usd=dividend, operating_margin_pct=margin, revenue_yoy_pct="7")
    return {**doc, "content_sha256": hashlib.sha256(json.dumps(doc, sort_keys=True).encode()).hexdigest()}


def main():
    out = Path(sys.argv[1])
    if out.exists():
        raise FileExistsError(out)
    os.environ.update(FORESIGHTNINE_STORAGE_MODE="memory", FORESIGHTNINE_LOCAL_AUTH_MODE="mock",
                      FORESIGHTNINE_RADAR_BG_ENABLED="0", FORESIGHTNINE_GDELT_ENABLED="0")
    for key in ("FORESIGHTNINE_POSTGRES_DSN", "FORESIGHTNINE_POSTGRES_URL", "DATABASE_URL"):
        os.environ.pop(key, None)
    from fastapi.testclient import TestClient
    import app.main as api

    # This offline, isolated in-process replay deliberately injects synthetic data.
    api.app.dependency_overrides[api._allow_raw_continuous_test_fixtures] = lambda: True
    client = TestClient(api.app)

    def request(route, body=None):
        response = client.get(route) if body is None else client.post(route, json=body)
        response.raise_for_status()
        return response.json()

    auth = request("/v1/auth/local/register", dict(email=f"{uuid4().hex}@example.test", password=uuid4().hex))
    client.headers["Authorization"] = f"Bearer {auth['access_token']}"
    topic = request("/v2/research/topics", {"question": "Compare three companies over 12 months"})
    path = f"/v2/research/topics/{topic['topic_id']}/continuous"
    initial = {"as_of": stamp(5), "candidates": [
        dict(fact_bundle=filing(s, 5), reference_price=quote(s, p, 5))
        for s, p in (("FIR", 120), ("GRO", 150), ("IVY", 180))]}
    first = request(path + "/snapshots", initial)
    assert first["ranking_order"] == ["FIR", "GRO", "IVY"]
    assert not request("/v2/research/inbox")["items"]
    rows = []
    known = set()
    for day, symbol, value, order, expected, count in [
        (6, "GRO", 149, "FGI", 0, 2),
        (7, "IVY", 90, "IFG", 1, 3),
        (8, "GRO", filing("GRO", 8, margin="19"), "IFG", 0, 4),
        (9, "IVY", None, "IFG", 0, 4),
        (12, "FIR", filing("FIR", 12, dividend=None), "IG", 1, 5),
        (13, "FIR", filing("FIR", 13), "IFG", 1, 6),
        (14, "GRO", 148, "IFG", 0, 7),
        (15, "GRO", 80, "GIF", 1, 8),
    ]:
        event = dict(as_of=stamp(day), canonical_event_key=f"sequence:{symbol}:{day}")
        if day == 9:
            event = {**rows[1]["event"], "parent_snapshot_id": first["snapshot_id"]}
        elif isinstance(value, dict):
            event.update(trigger_kind="filing_update", updated_bundles={symbol: value})
        else:
            event.update(trigger_kind="price_update", updated_prices={symbol: quote(symbol, value, day)})
        start = perf_counter()
        response = request(path + "/updates", event)
        inbox = request("/v2/research/inbox")["items"]
        elapsed = round((perf_counter() - start) * 1000, 3)
        history = request(path + "/snapshots")
        head = history["latest_snapshot"]
        new = [item for item in inbox if item["inbox_item_id"] not in known]
        ids = {item["inbox_item_id"] for item in inbox}
        checks = dict(
            ranking="".join(s[0] for s in head["ranking_order"]) == order,
            versions=len(history["snapshots"]) == count,
            deduplication=bool(response.get("deduplicated")) == (day == 9),
            inbox=len(new) == expected and known <= ids,
            linkage=all(i["event_thread_key"] == event["canonical_event_key"]
                        and i["snapshot_id"] == head["snapshot_id"]
                        and i["symbol"] == symbol and i["inbox_item_id"] == response.get("inbox_item_id") for i in new),
            scope=head["ranking_scope"] == ("partial" if day == 12 else "complete"),
            headline=all({12: "仅部分可比", 13: "恢复可比"}.get(day, "情景排序变化") in i["headline"] for i in new))
        rows.append(dict(step=stamp(day), event=event, expected_order=order, expected_inbox=expected,
                         expected_versions=count, order=head["ranking_order"], current_id=head["snapshot_id"],
                         versions=len(history["snapshots"]), new_items=new, checks=checks, post_to_read_ms=elapsed,
                         deduplicated=bool(response.get("deduplicated")), returned_inbox_id=response.get("inbox_item_id")))
        known = ids
    result = dict(mode="synthetic memory API, no scheduler or external calls", initial=initial,
                  script_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                  external_calls=0, external_cost_usd=0, steps=rows)
    with out.open("x") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    for row in rows:
        print(row["step"], row["order"], len(row["new_items"]), row["post_to_read_ms"],
              [k for k, v in row["checks"].items() if not v])
    return 0 if all(all(row["checks"].values()) for row in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
