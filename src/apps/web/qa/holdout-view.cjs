// Offline browser inspection of an existing holdout JSON. No model, data or user actions.
// NODE_PATH=... node qa/holdout-view.cjs /path/to/fixed.json [/path/to/result.json]
const fs = require('node:fs');
const path = require('node:path');
const net = require('node:net');
const { spawn } = require('node:child_process');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright-core');
const root = path.resolve(__dirname, '..');
if (!process.argv[2]) throw new Error('Provide a holdout JSON path with the report excerpts rendered');
const input = path.resolve(process.argv[2]);
const output = process.argv[3] ? path.resolve(process.argv[3]) : null;
const readerDir = process.env.QA_READER_DIR;
const readerTexts = { a: [], b: [] };
const data = JSON.parse(fs.readFileSync(input, 'utf8'));
if (!Array.isArray(data.cases) || !data.cases.length) throw new Error('Holdout cases are required');
async function availablePort() {
  return new Promise((resolve, reject) => { const s = net.createServer(); s.on('error', reject); s.listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => resolve(p)); }); });
}
(async () => {
  const port = await availablePort();
  const base = `http://127.0.0.1:${port}`;
  const vite = spawn(path.join(root, 'node_modules/.bin/vite'), ['--host', '127.0.0.1', '--port', String(port), '--strictPort'], {cwd: root, stdio: 'ignore'});
  let browser;
  try {
    let ready = false;
    for (let i = 0; i < 100; i++) { try { if ((await fetch(base + '/qa/holdout-view.html')).ok) {ready = true; break;} } catch {} await new Promise(r => setTimeout(r, 100)); }
    if (!ready) throw new Error('Vite did not become ready');
    browser = await chromium.launch({headless: true, executablePath: process.env.CHROME_PATH || '/usr/bin/google-chrome', args: ['--no-sandbox']});
    const results = [];
    for (const item of data.cases) {
      const row = {case: item.case, assertions: {}, gaps: [], browser_errors: []};
      for (const width of readerDir ? [1440] : [1440, 390]) {
        const page = await browser.newPage({viewport: {width, height: 900}});
        page.on('pageerror', error => row.browser_errors.push(error.message));
        await page.addInitScript(value => { window.__HOLDOUT_CASE__ = value; }, item);
        await page.route('**/*', async route => {
          const url = new URL(route.request().url());
          if (url.origin !== base) return route.abort();
          if (/^\/(v1|v2)\//.test(url.pathname)) return route.fulfill({status: 200, contentType: 'application/json', body: 'null'});
          return route.continue();
        });
        await page.goto(base + '/qa/holdout-view.html', {waitUntil: 'networkidle'});
        const report = page.getByTestId('full-report');
        const topic = page.getByTestId('topic-update');
        await topic.waitFor();
        const snap = item.update_response.snapshot;
        const groups = snap.ranking_groups?.length ? snap.ranking_groups : snap.ranking_order.map(s => [s]);
        const ranking = groups.map(group => group.join(' = ')).join(' > ');
        const reportText = await report.innerText(), topicText = await topic.innerText();
        row.assertions[`${width}_report_ranking`] = !ranking || reportText.includes(ranking);
        row.assertions[`${width}_topic_ranking`] = !ranking || topicText.includes(ranking);
        row.assertions[`${width}_report_visible`] = await report.isVisible();
        row.assertions[`${width}_topic_visible`] = await topic.isVisible();
        row.assertions[`${width}_report_no_horizontal_overflow`] = await report.evaluate(el => el.scrollWidth <= el.clientWidth + 1);
        row.assertions[`${width}_topic_no_horizontal_overflow`] = await topic.evaluate(el => el.scrollWidth <= el.clientWidth + 1);
        row.assertions[`${width}_no_horizontal_overflow`] = await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1);
        const relevant = new Set(snap.candidates.flatMap(c => c.fact_bundle.source_ids));
        const sources = item.sources.filter(s => relevant.has(s.source_id));
        row.assertions[`${width}_report_source_ids`] = sources.length > 0 && sources.every(s => reportText.includes(s.source_id));
        const reportLinks = await report.locator('a[href]').evaluateAll(links => links.map(link => ({text: link.textContent || '', href: link.getAttribute('href') || ''})));
        row.assertions[`${width}_report_source_excerpt`] = sources.length > 0 && sources.every(source => reportText.includes(source.text));
        row[`report_links_${width}`] = sources.map(source => ({source_id: source.source_id,
          present: reportLinks.some(link => link.text.includes(source.source_id) || link.href.includes(source.source_id))}));
        let verified = 0;
        const opened = [];
        for (const source of sources) {
          const button = topic.getByRole('button', {name: source.title, exact: false}).first();
          if (!(await button.count())) continue;
          await button.click();
          if (await page.getByTestId('source-text').count()) {
            const text = await page.getByTestId('source-text').innerText();
            if (text.includes(source.text)) verified++;
            opened.push(source.title + '\n' + text);
          }
          const close = page.getByRole('button', {name: '关闭原文'});
          if (await close.count()) await close.click();
        }
        row.assertions[`${width}_topic_source_open`] = sources.length > 0 && verified === sources.length;
        if (readerDir) {
          const heading = '材料 ' + (results.length + 1) + '\n';
          readerTexts.a.push(heading + reportText);
          readerTexts.b.push(heading + topicText + '\n' + opened.join('\n'));
        }
        for (const action of ['保留原判断', '接受判断更新', '暂缓决定']) {
          const control = topic.getByRole('button', {name: action, exact: true}).first();
          const hasPending = snap.pending_proposals.some(p => p.status === 'pending');
          row.assertions[`${width}_action_${action}`] = hasPending
            ? (await control.count()) > 0 && await control.isVisible() && await control.isEnabled()
            : (await control.count()) === 0;
        }
        await page.close();
      }
      for (const [name, value] of Object.entries(row.assertions)) if (!value) row.gaps.push(name);
      results.push(row);
    }
    const result = {input, fixture: data.fixture, limitations: ['Synthetic offline observations only; no participants, independent full recomputation, live data or investment outcome.', 'Full report is the recorded Markdown export from the same snapshot, rendered with the application MarkdownContent component.', 'The theme component is rendered with its real code; fixture sources are opened by a local evidence callback.', 'For scenarios without a pending proposal, decision buttons must be absent; actual proposal actions are covered by separate component and API tests.'], results};
    const rendered = JSON.stringify(result, null, 2) + '\n';
    if (readerDir && results.every(row => !row.gaps.length && !row.browser_errors.length)) {
      fs.mkdirSync(readerDir, {recursive: true});
      for (const [arm, texts] of Object.entries(readerTexts)) {
        fs.writeFileSync(path.join(readerDir, arm + '.txt'), texts.join('\n\n') + '\n', {flag: 'wx'});
      }
    }
    if (output) fs.writeFileSync(output, rendered, {flag: 'wx'});
    process.stdout.write(rendered);
    if (results.some(row => row.gaps.length || row.browser_errors.length)) process.exitCode = 1;
  } finally { if (browser) await browser.close(); vite.kill(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
