# JPM background radar replay

Run from `src/apps/api`:

```sh
uv run pytest -q -s -p no:cacheprovider tests/test_background_continuous_jpm.py
```

The replay supplies an SEC submissions subset, SEC archive bytes, and captured
companyfacts through an offline transport. The 2026-01-13 8-K submissions row
is copied from the SEC response. The 2025-Q3 8-K and 10-Q rows are reconstructed
from the adjacent `continuous_v1_jpm_bac/manifest.json`; this subset does not
represent a complete SEC submissions history. The transport returns 404 for
other documents, including the prior 10-Q tables. The fixture is not evidence
that a live SEC endpoint or every data source is available.

SEC archive captures use the paths under:

- `https://www.sec.gov/Archives/edgar/data/19617/000162828025044845/`
- `https://www.sec.gov/Archives/edgar/data/19617/000162828026001902/`

The two compressed supplements retain their downloaded bytes. SHA-256 of the
uncompressed 2025-Q3 and 2025-Q4 files are respectively
`ae6329d827ea2e632dafa8de7ded7adfd7d41a96241c8984b523a95ae0f2fa64` and
`6f987a86fdfcc523e5a7e4f40bfb045ec4ec69422c6bca0c8b9ecd2eebb3cedc`.
The Q4 `index.json` SHA-256 is
`683178a84448bc120646cf0a0a44b3f938f82470991448c6b2ff503a52f5a167`.
The companyfacts capture can contain later observations; production extraction
uses the frozen request cutoff. Market quotes are not included: the test uses
an unchanged, explicitly manual QA price of USD 200 for both periods.

The test creates a fresh in-memory topic and tracked subscription, then starts
FastAPI's lifespan and lets it run: T0 at 2025-11-05 21:30 UTC, T1 at
2026-01-13 21:30 UTC, and a repeat six minutes later. A shortened test-only
scheduler interval permits those ticks without wall-clock waiting. It checks
completed lease timestamps, subscription last/next times, HTTP topic and inbox
reads, event provenance, parent binding, and unchanged complete inbox IDs on
repeat. No external model calls or manual sweep/check-now calls are made.
