"""One-shot SEC capture for ADP/PAYX.

Usage: PYTHONPATH=. python scripts/capture_independent_adp_payx.py --output-dir /private/new-directory
Reads only FORESIGHTNINE_SEC_USER_AGENT and FORESIGHTNINE_FIN_DATA_POLICY from
the process environment. The output directory must not already exist.
"""
import argparse
import json
import os
import time
from pathlib import Path

from app.fin_data.adapters.sec_events.pacing import PacingTelemetry, SecPacingLimiter, sec_get_bytes
from app.fin_data.policy import Denied, load_policy

CIKS = {"ADP": "0000008670", "PAYX": "0000723531"}
def main(output_dir):
    env = {key: os.environ.get(key, '') for key in ("FORESIGHTNINE_SEC_USER_AGENT", "FORESIGHTNINE_FIN_DATA_POLICY")}
    if not all(env.values()):
        raise ValueError("Both FORESIGHTNINE_SEC_USER_AGENT and FORESIGHTNINE_FIN_DATA_POLICY are required")
    policy = load_policy(env)
    for category in ("filings", "financials"):
        decision = policy.decide("sec_edgar", category)
        if isinstance(decision, Denied):
            raise RuntimeError("SEC policy denies " + category)
    os.umask(0o077)
    output_dir.mkdir(mode=0o700, exist_ok=False)
    limiter = SecPacingLimiter(rate_per_sec=2, burst=1)
    rows = []
    for symbol, cik in CIKS.items():
        for kind, category, url in (
            ("submissions", "filings", f"https://data.sec.gov/submissions/CIK{cik}.json"),
            ("companyfacts", "financials", f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"),
        ):
            started = time.monotonic()
            telemetry = PacingTelemetry()
            result = {"symbol": symbol, "kind": kind, "url": url}
            try:
                body, _, digest = sec_get_bytes(url, category=category, user_agent=env.get("FORESIGHTNINE_SEC_USER_AGENT"),
                    limiter=limiter, policy=policy, large=True, max_bytes=25000000,
                    max_429_retries=0, telemetry=telemetry)
                json.loads(body)
                (output_dir / f"{symbol}-{kind}.json").write_bytes(body)
                result.update(status="ok", bytes=len(body), sha256=digest)
            except Exception as exc:
                result.update(status="failed", reason=type(exc).__name__)
            result.update(seconds=round(time.monotonic()-started, 3), requests=telemetry.requests_sent,
                          responses=telemetry.response_counts)
            rows.append(result)
            (output_dir / "capture.json").write_text(json.dumps(rows, indent=2))
    print(json.dumps(rows, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, required=True)
    main(parser.parse_args().output_dir)
