# V4b SEC replay

The manifest identifies eleven domestic issuers’ FY2025 Form 10-Ks and two earnings-release exhibits. Each HTML file consists of the original SEC byte ranges listed in order, separated by a newline. The manifest records both the complete source hash and the hash of the resulting slice. Byte ends are exclusive. For table slices the loader passes the original table index to the parser, so the row and column locators refer to the original SEC exhibit. The manifest ranges locate each identity paragraph in the full filing. These fixtures cover public SEC filings held for this project’s source-verification tests. The project does not grant redistribution rights in third-party content.

| Ground truth | Fixture | Source location |
| --- | --- | --- |
| Property REIT candidates | ADC, AMT, DLR, EGP, EQIX, HST, O, PLD | Issuer tax-status and ownership/operation descriptions; exact text locators are in the manifest. |
| Mortgage investment business | NLY | Investment strategy and portfolio descriptions. SIC 6798 matches the positive candidates. |
| Other businesses | CBRE, MAR | Mortgage origination/service and hotel management descriptions, respectively; the filings have different SIC codes. |
| FY2025 reported FFO/share 4.25 and AFFO/share 4.28. Q4 values 1.07 and 1.08 | O EX-99.1 | Four-period summary table, zero-based table 1. The unqualified per-share labels do not separately establish a basic or diluted denominator. |
| FY2025 basic/diluted FFO/share 27.26/27.19 and AFFO/share 38.42/38.33. Q4 diluted values 6.35 and 8.91 | EQIX EX-99.1 | Five-period per-share table, zero-based table 12. Shares in thousands in the first data row are a share count. |
| FY2025 consolidated net income of USD 1,069,783,000 and FY2024 consolidated net income of USD 867,341,000 | `O-income-statement.html.gz`, `O-derivatives-income-adjustment.html.gz` | Realty Income FY2025 Form 10-K. Table 36 reports net income. Table 71 reports the derivative reclassification's effect on net income. The replay test records the original byte ranges and verifies each excerpt's hash. |

The issuer tests check each cutoff immediately before and at SEC acceptance. Both exhibit filings preceded the annual identity disclosures sampled here. The annual reports also explicitly identify USD as the reporting currency. The replay checks the interval before those statements were public, then joins the dated currency and identity evidence with the earlier operating results. Prices, NAV and cap rates were not supplied with these fixtures. The expected terminal result for the price multiples renderer is a coverage gap. Full-file acquisitions and local live-provider behavior are outside this offline replay.

## Offline entry points

Call `app.research_reit.analyze_reit_documents` with an issuer CIK, SEC SIC code, ISO cutoff and previously acquired documents. Each document supplies its CIK, form, accession, public timestamp, source URL (`source_ref`) and HTML. Pass a verified reporting currency with its evidence and timestamp. For sliced tables, pass the zero-based original table offset. A price supplied to this entry point must identify the issuer CIK and the security, currency, date and share basis expected by the valuation kernel.

The dossier includes supported reported observations, optional calculations and missing-input reasons. A REIT identity check only establishes the industry gate. The HTML path currently yields source-backed FFO/AFFO, NOI and selected income observations where sufficient metadata is present. A complete signed FFO bridge, comparable same-store population, individually dated maturities and split-adjusted share denominator require additional verified input. The standalone diagnostics can compute those quantities when a caller supplies the required dimensions. The comparison, call and watch callbacks use an explicit metric definition and source; their regression examples use controlled observations. No issuer/quote-backed live P/AFFO, NAV or earnings call verdict was established in this replay.

These cases informed implementation and regression fixes and therefore are development fixtures. An independent untouched validation set and production delivery remain separate future checks.
