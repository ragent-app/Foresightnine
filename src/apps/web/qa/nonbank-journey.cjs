// Isolated non-bank production-UI journey. No endpoint responses are mocked.
// Requires a memory-mode local API, local mock auth, background radar disabled,
// and the experiment's frozen cutoff clock and (if licensed) quote cache.
// Transport injects the two documented historical cutoffs because check-now has
// no cutoff control. It does not inject facts, rankings, or computed outputs.
// Explicitly set QA_ENABLE_RUN=1, QA_T0, QA_T1, and QA_OUTPUT (local private dir).
// Optional QA_SYMBOLS (default MSFT,AAPL), QA_BASE_URL, PLAYWRIGHT_MODULE,
// CHROME_PATH, QA_TIMEOUT_MS. Do not copy licensed outputs into the repository.
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright-core');
const root = process.env.QA_BASE_URL || 'http://127.0.0.1:18972';
const url = new URL(root);
assert(url.protocol === 'http:' && ['127.0.0.1', 'localhost', '[::1]'].includes(url.hostname), 'Only isolated loopback servers are allowed');
assert.equal(process.env.QA_ENABLE_RUN, '1', 'Explicit QA_ENABLE_RUN=1 required');
const { QA_T0: t0, QA_T1: t1, QA_OUTPUT: output } = process.env;
assert(t0 && t1 && output && Date.parse(t0) < Date.parse(t1), 'Supply ordered QA_T0, QA_T1 and private QA_OUTPUT');
assert(!path.resolve(output).startsWith(path.resolve(__dirname, '../../../..') + path.sep), 'Output must stay outside the repository');
const symbols = (process.env.QA_SYMBOLS || 'MSFT,AAPL').split(',').map(s => s.trim().toUpperCase()).filter(Boolean);
assert(symbols.length >= 2 && symbols.length <= 6, 'Supply 2–6 symbols');
const timeout = Number(process.env.QA_TIMEOUT_MS || '300000');
fs.mkdirSync(output, { recursive: true, mode: 0o700 });
(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || '/usr/bin/google-chrome', headless: true, args: ['--no-sandbox'] });
  const captures = [], issues = [], responses = [], pending = [], checks = [], evidence = [];
  const check = (name, ok) => { checks.push({ name, ok: Boolean(ok) }); };
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    page.on('pageerror', e => issues.push(`pageerror: ${e.message}`));
    page.on('console', m => { if (m.type() === 'error') issues.push(`console: ${m.text()}`); });
    page.on('response', response => {
      const pathname = new URL(response.url()).pathname;
      if (response.status() >= 400) issues.push(`HTTP ${response.status()} ${pathname}`);
      if (/\/continuous\/(launch|check-now)$/.test(pathname) || (pathname === '/v2/research/inbox' && response.request().method() === 'GET')) {
        pending.push(response.json().then(data => responses.push({ path: pathname, status: response.status(), data })).catch(e => issues.push(`response parse: ${e.message}`)));
      }
    });
    for (const [suffix, cutoff] of [['launch', t0], ['check-now', t1]]) {
      await page.route(`**/continuous/${suffix}`, route => {
        const body = route.request().postDataJSON() || {};
        return route.continue({ postData: JSON.stringify({ ...body, as_of: cutoff }) });
      });
    }
    const capture = async name => {
      const body = await page.locator('body').innerText();
      fs.writeFileSync(path.join(output, `${name}.txt`), body, { mode: 0o600 });
      await page.screenshot({ path: path.join(output, `${name}.png`), fullPage: true });
      captures.push({ name, url: page.url(), title: await page.title() });
    };
    const expandEvidence = async stage => {
      for (const symbol of symbols) {
        const card = page.getByTestId(`candidate-card-${symbol}`);
        const detail = card.getByText('查看依据', { exact: true });
        if (await detail.count()) await detail.click();
        const links = await card.getByRole('link').evaluateAll(nodes => nodes.map(node => ({ text: node.textContent, href: node.getAttribute('href') })));
        evidence.push({ stage, symbol, hasDetail: (await detail.count()) > 0, links });
      }
    };
    await page.goto(root + '/login');
    await page.getByText('开发环境本地账户').click();
    await page.getByLabel('邮箱').fill(`nonbank-${Date.now()}@example.test`);
    await page.getByLabel('密码').fill('local-test-password-only!');
    await page.getByRole('button', { name: '注册' }).click();
    await page.waitForURL('**/research');
    await page.getByLabel('研究问题', { exact: true }).focus();
    await page.getByRole('button', { name: '研究方式' }).click();
    await page.getByRole('menuitem', { name: '多股研究' }).click();
    await page.getByLabel('输入 1–6 个美股代码').fill(symbols.join(', '));
    assert.equal(await page.getByLabel('持续追踪这些公司的披露与价格变化').isChecked(), false);
    await page.getByRole('button', { name: '应用' }).click();
    await page.getByRole('button', { name: '开始研究' }).click();
    await page.getByRole('button', { name: '开启持续跟踪', exact: true }).waitFor({ timeout });
    for (const symbol of symbols) await page.getByTestId(`candidate-card-${symbol}`).waitFor();
    await expandEvidence('T0');
    await capture('t0');
    await Promise.all(pending);
    const initial = responses.find(x => x.path.endsWith('/launch'));
    assert(initial && initial.status < 400 && initial.data.snapshot, 'launch snapshot missing');
    await page.getByRole('button', { name: '开启持续跟踪', exact: true }).click();
    await page.getByRole('button', { name: '已开启持续跟踪' }).waitFor();
    // Subscribe before clicking so a quick response cannot be missed.
    await Promise.all([
      page.waitForResponse(r => /\/continuous\/check-now$/.test(new URL(r.url()).pathname), { timeout }),
      page.getByRole('button', { name: '立即检查更新' }).click(),
    ]);
    await Promise.all(pending);
    const update = responses.find(x => x.path.endsWith('/check-now'));
    assert(update && update.status < 400, 'check-now did not complete successfully');
    if (update.data.check_status === 'checked_changed') await page.getByTestId('snapshot-diff-banner').waitFor({ timeout });
    else await page.getByRole('button', { name: '立即检查更新' }).waitFor({ timeout });
    await expandEvidence('T1');
    await capture('t1');
    const t0Snapshot = initial.data.snapshot;
    const t1Snapshot = update.data.snapshot;
    check('update changed', update.data.check_status === 'checked_changed');
    check('distinct snapshots', t1Snapshot && t0Snapshot.snapshot_id !== t1Snapshot.snapshot_id);
    check('parent snapshot chain', t1Snapshot && t1Snapshot.parent_snapshot_id === t0Snapshot.snapshot_id);
    for (const [stage, snapshot] of [['T0', t0Snapshot], ['T1', t1Snapshot]]) {
      for (const symbol of symbols) {
        const candidate = snapshot?.candidates?.find(c => c.symbol === symbol);
        const names = candidate?.scenarios?.map(s => s.scenario_name).sort().join(',');
        check(`${stage} ${symbol} three scenarios`, names === 'base,downside,upside');
        const quote = candidate?.reference_price;
        check(`${stage} ${symbol} quote exchange, split and license`, quote?.exchange === 'NASDAQ' && quote?.split_basis === 'split_adjusted_unadjusted_div' && quote?.exportable === false);
      }
    }
    await page.goto(root + '/inbox');
    await page.getByRole('heading', { name: '更新' }).waitFor();
    check('update inbox item exists', Boolean(update.data.inbox_item_id));
    await capture('inbox');
    await Promise.all(pending);
    const inboxItems = responses.filter(r => r.path === '/v2/research/inbox').flatMap(r => r.data.items || []);
    const event = inboxItems.find(item => item.inbox_item_id === update.data.inbox_item_id);
    check('inbox item associates T1 and topic', event?.snapshot_id === t1Snapshot?.snapshot_id && event?.topic_id === initial.data.topic.topic_id);
    if (update.data.inbox_item_id && t1Snapshot?.snapshot_id) {
      const expected = `/research/${encodeURIComponent(initial.data.topic.topic_id)}?snapshot=${encodeURIComponent(t1Snapshot.snapshot_id)}`;
      const link = page.locator('a.inbox-link-btn').filter({ hasText: '查看对应对比快照' }).and(page.locator(`a[href="${expected}"]`));
      await link.locator('xpath=ancestor::details/summary').click();
      await link.waitFor({ timeout });
      check('inbox links to T1', (await link.getAttribute('href')) === expected);
      await link.click();
      await page.getByLabel('切换快照版本').waitFor();
      check('opened T1 URL', new URL(page.url()).searchParams.get('snapshot') === t1Snapshot.snapshot_id);
      await page.getByLabel('切换快照版本').selectOption(t0Snapshot.snapshot_id);
      await page.getByTestId('pinned-snapshot-banner').waitFor();
      check('returned to T0 URL', new URL(page.url()).searchParams.get('snapshot') === t0Snapshot.snapshot_id);
      await expandEvidence('history');
      await capture('history');
    }
    assert(checks.every(result => result.ok), `QA conditions failed: ${checks.filter(result => !result.ok).map(result => result.name).join(', ')}`);
  } catch (error) {
    issues.push(`failure: ${error.stack || error}`);
    process.exitCode = 1;
  } finally {
    await Promise.allSettled(pending);
    fs.writeFileSync(path.join(output, 'responses.json'), JSON.stringify(responses, null, 2), { mode: 0o600 });
    fs.writeFileSync(path.join(output, 'run.json'), JSON.stringify({ symbols, t0, t1, captures, issues, checks, evidence, trigger: 'user-initiated check-now; as_of injected at transport', fixture: 'none: actual API responses' }, null, 2), { mode: 0o600 });
    await browser.close();
    console.log(JSON.stringify({ captures: captures.map(x => x.name), statuses: responses.map(x => ({ path: x.path, status: x.status, check_status: x.data.check_status })), issueCount: issues.length, checks }));
  }
})().catch(error => { console.error(error.message); process.exitCode = 1; });
