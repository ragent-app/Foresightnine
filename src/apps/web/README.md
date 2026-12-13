# Web application

React + Vite + strict TypeScript client for ForesightNine. The research workspace, comparison page and change inbox help investors examine companies and follow new evidence. See the [product direction](../../docs/product/fusion-finance-ai-macro-plan-2026-11-11.md) for the intended connection to investor profiles, portfolio decisions and return reviews.

## Research workspace UI

The revised A design keeps the topic name in the toolbar across all turns. Until the topic has a name, the toolbar shows 研究对话. Each original question and follow-up stays in its own right-aligned bubble, including while the first run is active. Tap, hover or focus the bubble to reveal its actions. Expand long topic names in the toolbar or choose 更多操作 → 重命名 to edit the name.

Input, navigation and reports use the system font stack. The app adapts the Apple iOS and macOS 27 design kits to the web. Run `node qa/import-apple-styles.mjs /path/to/exports` with local Sketch token exports named `iOS27-tokens.json` and `macOS27-tokens.json` to regenerate `src/styles/platform.css`. Append `--check` to compare the checked-in CSS with those exports. See the [component references and measurement guide](../../docs/product/web-ui-kit-2026-12-13.md). Building the app doesn't require Sketch or an Apple account.

Navigation, the landing notice and scrolling content occupy separate layout slots. Use the shared Segmented and NavigationRow controls when adding destinations or views. Report titles come from the report itself. An answer without a heading starts directly with its content. The desktop layout reserves space for side-by-side source verification.

After building the web client, run `node qa/quiet-workspace.cjs` with Chrome and Playwright Core available. The script uses local fixtures and checks touch and keyboard interaction, message layout, report reading and source navigation. Set `WEB_DIST` for a custom build directory, `QA_OUT` for screenshots and computed style results, `APPLE_KIT_DIR` to cross-check the home screen against the original Sketch exports in both appearances, and `PLAYWRIGHT_MODULE` or `CHROME_PATH` for custom browser tooling paths.
