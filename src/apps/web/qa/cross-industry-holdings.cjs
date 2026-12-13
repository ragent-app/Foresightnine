// Use the existing cross-industry replay account and its two price branches.
// Run against a local Web proxy for the same in-memory API. No research is created here.
// QA_OUTPUT_DIR contains auth.json and session.json from cross-industry-launch.py.
// QA_WEB_URL, CHROME_PATH and PLAYWRIGHT_MODULE are optional. Outputs stay local.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright-core');

const root = new URL(process.env.QA_WEB_URL || 'http://127.0.0.1:19073');
assert(root.protocol === 'http:' && root.hostname === '127.0.0.1');
const out = fs.realpathSync(process.env.QA_OUTPUT_DIR);
const repo = path.resolve(__dirname, '../../../..');
assert(out !== repo && !out.startsWith(repo + path.sep));
const read = name => JSON.parse(fs.readFileSync(path.join(out, name), 'utf8'));
const auth = read('auth.json');
const session = read('session.json');
const topic = '/research/' + session.topic_id;
const reason = '我持有微软的前提是，按当前价格计算的基准回报足以补偿下行情景风险。';
const tierLabels = { prefer: '优先考虑', conditional: '有条件考虑', low_appeal: '吸引力较低', needs_verification: '待核实' };

async function main() {
  const browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_PATH || '/usr/bin/google-chrome', args: ['--no-sandbox'] });
  try {
    const page = await browser.newPage({ viewport: { width: 1360, height: 940 } });
    await page.addInitScript(({ origin, session }) => {
      if (location.origin === origin) sessionStorage.setItem('foresightnine.web.session.v2', JSON.stringify(session));
    }, { origin: root.origin, session: auth });
    const issues = [];
    page.on('pageerror', e => issues.push(e.name));
    page.on('console', e => { if (e.type() === 'error') issues.push('console error'); });
    page.on('response', r => { if (r.status() >= 400) issues.push(r.status() + ' ' + new URL(r.url()).pathname); });
    const responseFor = (suffix, method = 'GET') => page.waitForResponse(r =>
      new URL(r.url()).pathname.endsWith(suffix) && r.request().method() === method);
    const get = async pathname => {
      const response = await page.request.get(root.origin + pathname, {headers: {Authorization: 'Bearer ' + auth.access_token}});
      assert(response.ok(), 'Local API request failed: ' + pathname);
      return response.json();
    };
    const snapshotsPath = '/v2/research/topics/' + session.topic_id + '/continuous/snapshots';
    const original = await get(snapshotsPath);
    const real = original.latest_snapshot;
    assert(real && !real.is_simulated && real.snapshot_id === session.snapshot_id);
    const simulation = original.snapshots.find(s => s.is_simulated && s.parent_snapshot_id === session.snapshot_id);
    assert(simulation, 'Expected an isolated price simulation');
    const initialPortfolio = await get('/v2/research/portfolio?mode=real');
    assert.equal(initialPortfolio?.positions?.length ?? 0, 0, 'Use a fresh, isolated portfolio');
    const snapshotsBefore = original.snapshots.map(s => s.snapshot_id).sort();
    const observations = [];
    const select = page.getByLabel('切换快照版本');
    const microsoft = page.getByTestId('candidate-card-MSFT');
    const review = page.getByTestId('holding-review-MSFT');
    async function observe(state) {
      const portfolioLoaded = responseFor('/research/portfolio');
      await page.goto(root.origin + topic);
      await portfolioLoaded;
      await select.waitFor();
      assert.equal(await select.inputValue(), real.snapshot_id);
      assert((await page.title()).length > 0);
      assert.equal(await page.locator('vite-error-overlay').count(), 0);
      for (const candidate of real.candidates) {
        const card = page.getByTestId('candidate-card-' + candidate.symbol);
        await card.waitFor();
        assert((await card.innerText()).includes(tierLabels[candidate.recommendation_tier]));
        assert((await card.innerText()).includes('#' + (real.ranking_order.indexOf(candidate.symbol) + 1)));
      }
      if (state === 'unheld') {
        assert.equal(await review.count(), 0);
        assert(!(await microsoft.innerText()).includes('已持仓'));
      } else {
        await review.waitFor();
        const message = await review.innerText();
        assert((await microsoft.innerText()).includes('比例待补充'));
        assert(message.includes('价格') && message.includes('持仓比例未知'));
        assert(!/组合(?:损益|收益|影响)[：:]?\s*[+-]?\d/.test(message));
        assert.equal((await microsoft.innerText()).includes(reason), state === 'confirmed_reason');
        assert.equal(await page.getByTestId('holding-review-JPM').count(), 0);
        if (state === 'confirmed_reason') assert(message.includes('由你决定'));
      }
      const history = await get(snapshotsPath);
      assert.deepEqual(history.latest_snapshot, real, 'Public research changed while annotating holdings');
      assert.deepEqual(history.snapshots.map(s => s.snapshot_id).sort(), snapshotsBefore);
      observations.push({state, snapshot_id: real.snapshot_id, ranking: real.ranking_order,
        tiers: real.candidates.map(c => [c.symbol, c.recommendation_tier]), review_shown: state !== 'unheld'});
    }
    async function savePosition(withReason) {
      const loaded = responseFor('/research/portfolio');
      await page.goto(root.origin + '/portfolio');
      await loaded;
      const symbol = page.getByLabel('第 1 行标的');
      await symbol.waitFor();
      if (withReason) {
        await page.getByLabel('第 1 行持有理由').fill(reason);
      } else {
        await symbol.fill('MSFT');
        await page.getByLabel('第 1 行持有状态').selectOption('held');
      }
      assert.equal(await page.getByLabel('第 1 行权重').inputValue(), '');
      // Keep this portfolio contrast from independently creating radar subscriptions.
      await page.getByRole('checkbox', {name: /雷达/}).uncheck();
      const saved = responseFor('/research/portfolio', 'PUT');
      await page.getByRole('button', {name: '保存组合版本'}).click();
      const response = await saved;
      assert(response.ok());
      const snapshot = await response.json();
      assert.equal(snapshot.positions.length, 1);
      const p = snapshot.positions[0];
      assert.equal(p.symbol, 'MSFT');
      assert.equal(p.is_watchlist, false);
      assert(p.weight_pct == null);
      assert.equal(p.holding_thesis || '', withReason ? reason : '');
      await page.getByText(/剩余比例不代表现金/).waitFor();
    }
    await observe('unheld');
    await savePosition(false);
    await observe('held_unknown_weight');
    await savePosition(true);
    await observe('confirmed_reason');
    // A price simulation cannot attach today's personal thesis to the scenario.
    await select.selectOption(simulation.snapshot_id);
    await page.getByTestId('pinned-snapshot-banner').waitFor();
    assert(!(await microsoft.innerText()).includes(reason));
    const after = await get('/v2/research/portfolio?mode=real');
    assert.equal(after.positions[0].holding_thesis, reason);
    assert.equal(after.positions[0].weight_pct ?? null, null);
    assert.deepEqual(issues, []);
    fs.writeFileSync(path.join(out, 'web-holdings-receipt.json'), JSON.stringify({
      observations, simulationThesisHidden: true, confirmedReasonUnchanged: true, issues
    }, null, 2) + '\n', {mode: 0o600});
    console.log('Three portfolio states passed on the real baseline; the simulation did not expose the personal thesis.');
  } finally { await browser.close(); }
}
main().catch(e => { console.error(e.message); process.exitCode = 1; });
