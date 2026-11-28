# Frozen Real `JPM` vs `BAC` T0 / T1 Fixture Pack (`continuous_v1.0`)

Captured 2026-11-28 directly from SEC EDGAR and Twelve Data (`dev_personal_non_commercial`, stored for local offline deterministic replay; non-exportable when commercial market-data export restrictions apply).

## Cutoffs & Staggered Disclosure Design

1. **T0 (`2025-11-05T16:30:00-05:00`, post NYSE regular close)**:
   - **JPM** (`0000019617`): `2025-Q3` (`10-Q` `0001628280-25-048859`, filed `2025-11-04T21:18:08Z`; `8-K EX-99.2` `0001628280-25-044845`, `TBVPS=$105.70`, `ROTCE=20.00%`, `CET1=14.80%`, trailing 4Q DPS `$5.55`).
   - **BAC** (`0000070858`): `2025-Q3` (`10-Q` `0000070858-25-000405`, filed `2025-10-31T20:36:23Z`; `8-K EX-99.3` `0000070858-25-000390`, `TBVPS=$28.39`, `ROTCE=15.43%`, `CET1=11.60%`, trailing 4Q DPS `$1.06`).
   - Same-day NYSE close (`2025-11-05`): `JPM = $311.68`, `BAC = $52.45`.
2. **T1 (`2026-01-13T16:30:00-05:00`, post NYSE regular close)**:
   - **JPM**: `2025-Q4` `8-K EX-99.2` (`0001628280-26-001902`, accepted pre-market `2026-01-13T11:41:09Z`, `TBVPS=$107.56`, `ROTCE=18.00%`, `CET1=14.50%`, FY25 DPS `$5.80`).
   - **BAC**: Staggered — BAC's `4Q25` `8-K` (`0000070858-26-000020`) was not accepted until `2026-01-14T11:45:47Z`, so as of `T1` (`2026-01-13`) BAC reuses its `2025-Q3` fact bundle with explicit period-mismatch disclosure.
   - Same-day NYSE close (`2026-01-13`): `JPM = $310.90`, `BAC = $54.54`.
3. **Simulated Price-Only Control (`t0_jpm_discount_flip`)**:
   - Copies `T0` operating bundles identically and moves ONLY `JPM`'s simulated price to `$240.00` (`is_simulated=true`) to verify ranking flip decomposition while keeping `reused_operating_research=true`.
