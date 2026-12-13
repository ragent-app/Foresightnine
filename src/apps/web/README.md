# Web application

React + Vite + strict TypeScript client for ForesightNine. The research workspace, comparison page and change inbox help investors examine companies and follow new evidence. See the [product direction](../../docs/product/fusion-finance-ai-macro-plan-2026-11-11.md) for the intended connection to investor profiles, portfolio decisions and return reviews.

## Research workspace UI

The revised A design keeps the topic name in the toolbar across all turns. Until the topic has a name, the toolbar shows 研究对话. Each original question and follow-up stays in its own right-aligned bubble, including while the first run is active. Tap, hover or focus the bubble to reveal its actions. Expand long topic names in the toolbar or choose 更多操作 → 重命名 to edit the name.

The home heading and report headings use a locally served, Unicode-range split Noto Serif SC font. Report titles come from the report itself. An answer without a heading starts directly with its content. The desktop layout reserves space for side-by-side source verification.

After building the web client, run `node qa/quiet-workspace.cjs` with Chrome and Playwright Core available. The script uses local fixtures and checks touch and keyboard interaction, message layout, report reading and source navigation. Set `WEB_DIST` for a custom build directory, `QA_OUT` for screenshots, and `PLAYWRIGHT_MODULE` or `CHROME_PATH` for custom browser tooling paths.
