// Read-only browser QA. The input contains licensed price data: do not persist
// snapshots, page text, screenshots, traces, or generated reports. Only emit
// checks and source URLs. No export endpoint is called.
// Start an isolated memory-mode local API on 18971 and Vite with
// FORESIGHTNINE_DEV_API_TARGET=http://127.0.0.1:18971 and
// VITE_FORESIGHTNINE_LOCAL_AUTH=mock on 18972. Default: automated, headless.
// With a display, set QA_INTERACTIVE=reports or QA_INTERACTIVE=topic to retain
// only that group's window until the facilitator presses Enter. QA_RESPONSES,
// QA_BASE_URL, PLAYWRIGHT_MODULE and CHROME_PATH override local defaults.
// Example: QA_RESPONSES=/tmp/fn-final-journey/responses.json PLAYWRIGHT_MODULE=/path/to/playwright-core node src/apps/web/qa/frozen-reading.cjs
const fs = require('fs');
const assert = require('assert/strict');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright-core');
const root = process.env.QA_BASE_URL || 'http://127.0.0.1:18972';
const target = new URL(root);
if (target.protocol !== 'http:' || !['127.0.0.1', 'localhost', '[::1]'].includes(target.hostname))
  throw new Error('QA_BASE_URL must be local HTTP');
const interactive = process.env.QA_INTERACTIVE || '';
if (!['', 'reports', 'topic'].includes(interactive))
  throw new Error('QA_INTERACTIVE must be reports or topic');
const input = process.env.QA_RESPONSES;
if (!input) throw new Error('Set QA_RESPONSES to the frozen response file');
const frozen = JSON.parse(fs.readFileSync(input, 'utf8'));
const launch = frozen.find((x) => x.path.endsWith('/continuous/launch')).data;
const update = frozen.find((x) => x.path.endsWith('/continuous/check-now')).data;
const topic = launch.topic,
  [t0, t1] = [launch.snapshot, update.snapshot];
assert.equal(t1.parent_snapshot_id, t0.snapshot_id);
const id = topic.topic_id;
const history = {
  topic_id: id,
  tracking_status: 'tracked',
  latest_snapshot_id: t1.snapshot_id,
  latest_check_status: t1.update_diff.check_status,
  last_successful_check_at: t1.update_diff.last_successful_check_at,
  snapshots: [t0, t1],
  latest_snapshot: t1,
};
const checks = [],
  errors = [],
  failedPaths = [],
  report = (name, ok, detail) => {
    checks.push({ name, ok, detail });
    if (!ok) process.exitCode = 1;
  };
(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROME_PATH || '/usr/bin/google-chrome',
    headless: !interactive,
    args: ['--no-sandbox'],
  });
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.on('pageerror', (e) => errors.push(e.message));
  page.on('response', (r) => {
    if (r.status() >= 400) failedPaths.push(`${r.status()} ${new URL(r.url()).pathname}`);
  });
  page.on('console', (m) => {
    if (m.type() === 'error') errors.push(m.text().replace(/https?:\/\/\S+/g, '[url]'));
  });
  let exports = 0;
  await page.route('**/v2/research/**', async (route) => {
    const request = route.request(),
      path = new URL(request.url()).pathname;
    if (path.includes('/export')) {
      exports++;
      return route.abort();
    }
    if (request.method() !== 'GET') {
      errors.push(`Unexpected research request while reading: ${request.method()} ${path}`);
      return route.abort();
    }
    let value;
    if (path === '/v2/research/topics') value = [topic];
    else if (path === `/v2/research/topics/${id}`) value = topic;
    // Frozen launch does not contain run or version-source listings. These empty
    // fixture responses avoid querying another account and do not assert absence.
    else if (
      path === `/v2/research/topics/${id}/runs` ||
      (path.startsWith(`/v2/research/topics/${id}/versions/`) && path.endsWith('/sources'))
    )
      value = [];
    else if (path === `/v2/research/topics/${id}/continuous/snapshots`) value = history;
    else if (path === `/v2/research/topics/${id}/continuous/snapshots/${t0.snapshot_id}`) value = t0;
    else if (path === `/v2/research/topics/${id}/continuous/snapshots/${t1.snapshot_id}`) value = t1;
    else return route.continue();
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(value) });
  });
  try {
    await page.goto(root + '/login');
    await page.getByText('开发环境本地账户').click();
    await page.getByLabel('邮箱').fill(`reading-${Date.now()}@example.test`);
    await page.getByLabel('密码').fill('local-test-password-only!');
    await page.getByRole('button', { name: '注册' }).click();
    await page.waitForURL('**/research', { timeout: 30000 });
    await page.goto(
      `${root}/research/${encodeURIComponent(id)}?snapshot=${encodeURIComponent(t1.snapshot_id)}`,
    );
    const diff = page.getByTestId('snapshot-diff-banner');
    await diff.waitFor({ timeout: 30000 });
    const text = await diff.innerText();
    report(
      'page identity and nonblank',
      new URL(page.url()).pathname === `/research/${id}` &&
        !!(await page.title()) &&
        (await page.getByTestId('candidate-card-JPM').isVisible()),
      'actual Web topic; frozen GET responses',
    );
    report(
      'no framework overlay',
      (await page.locator('vite-error-overlay').count()) === 0,
      'Vite overlay absent',
    );
    report('JPM ROTCE change', /JPM\s*·\s*ROTCE：20\.00\s*→\s*18\s*%/.test(text), '20.00 → 18 %');
    report('ranking maintained', text.includes('排序：维持（BAC > JPM → BAC > JPM）'), 'BAC > JPM');
    report(
      'price and operating decomposition',
      text.includes('JPM 基本面贡献 -11.32pp / 股价变动 0.22pp') &&
        text.includes('BAC 基本面贡献 0.00pp / 股价变动 -4.20pp'),
      'two effects shown separately',
    );
    report(
      'no pending proposal',
      await page.getByText('当前快照没有待确认的判断修改建议。').isVisible(),
      'snapshot reports no pending proposals',
    );
    const jpm = page.getByTestId('candidate-card-JPM');
    await jpm.getByText('查看依据', { exact: true }).click();
    const raw = await jpm.getByRole('link', { name: '打开 SEC 原始披露' }).all();
    const urls = await Promise.all(raw.map((a) => a.getAttribute('href')));
    const evidence = await jpm.innerText();
    report(
      'new source evidence',
      evidence.includes('Return on tangible common equity') &&
        urls.some((u) => u.includes('a4q25erfex992supplement.htm')),
      'T1 row and 8-K EX-99.2 link visible',
    );
    // Capture only in memory; no price-bearing screenshot or trace is written.
    const screenshot = await page.screenshot();
    report('screenshot', screenshot.length > 0, 'viewport captured in memory only');
    await page.getByTestId('snapshot-lineage').getByRole('button', { name: '查看比较基准' }).click();
    await page.getByTestId('pinned-snapshot-banner').waitFor();
    const old = page.getByTestId('candidate-card-JPM');
    report(
      'parent version',
      (await old.innerText()).includes('ROTCE 20.00%') &&
        new URL(page.url()).searchParams.get('snapshot') === t0.snapshot_id,
      'parent snapshot shown and pinned',
    );
    const oldDetails = await old.getByText('查看依据', { exact: true }).count();
    const index = await old.getByRole('link', { name: 'SEC 披露目录' }).getAttribute('href');
    report(
      'old disclosure directory',
      Boolean(index && index.includes('0001628280-25-048859')),
      'T0 filing index accessible as link; no metric-level provenance',
    );
    report(
      'old evidence availability',
      true,
      oldDetails
        ? 'T0 metric evidence control is present'
        : 'T0 metric provenance absent; only filing index is available',
    );
    await page
      .getByTestId('snapshot-lineage')
      .getByRole('button', { name: '查看当前真实判断', exact: true })
      .click();
    await diff.waitFor();
    report(
      'return to latest',
      new URL(page.url()).searchParams.get('snapshot') === null,
      'latest view restored',
    );
    // A local, independently readable report fixture, not a product export.
    // The two views share the same snapshots and omit all cross-period diff fields.
    const reportPage = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await reportPage.setContent(`<!doctype html><html lang="zh"><head><meta charset="utf-8"><title>独立研究材料夹具</title><style>
    body { font: 16px/1.6 system-ui,sans-serif; color:#17243b; background:#f4f6fa; margin:0 }
    header,main { max-width:1050px; margin:auto; padding:20px 32px } header { background:white; }
    button { font:inherit; padding:8px 16px; margin-right:8px; cursor:pointer } section.card {background:white; border:1px solid #d5dce7; border-radius:10px; padding:18px; margin:18px 0}
    h1,h2,h3 {line-height:1.25} table {border-collapse:collapse;width:100%} th,td {border-bottom:1px solid #d5dce7;padding:8px;text-align:left;vertical-align:top} pre {white-space:pre-wrap;overflow-wrap:anywhere;font-size:12px} a {color:#164f9d} .muted {color:#536177}
  </style></head><body><header><strong>独立研究材料夹具</strong><p class="muted">由同一组冻结快照在本地临时呈现；不是产品原生报告。切换日期可分别阅读。</p><nav aria-label="选择报告"><button type="button" data-report="T0">T0 报告</button><button type="button" data-report="T1">T1 报告</button></nav></header><main></main></body></html>`);
    await reportPage.evaluate(
      ({ t0, t1 }) => {
        const snapshots = { T0: t0, T1: t1 },
          main = document.querySelector('main');
        const add = (tag, text, parent = main) => {
          const n = document.createElement(tag);
          n.textContent = text;
          parent.append(n);
          return n;
        };
        const link = (parent, text, url) => {
          const a = add('a', text, parent);
          a.href = url;
          a.target = '_blank';
          a.rel = 'noopener noreferrer';
          return a;
        };
        const field = (value, suffix = '') =>
          value == null || value === '' ? '待核实' : `${value}${suffix}`;
        const indexUrl = (c) =>
          `https://www.sec.gov/Archives/edgar/data/${Number(c.cik)}/${c.fact_bundle.accession.replaceAll('-', '')}/${c.fact_bundle.accession}-index.html`;
        const checkedUrl = (c, e) => {
          try {
            const u = new URL(e.url),
              prefix = `/Archives/edgar/data/${Number(c.cik)}/${c.fact_bundle.accession.replaceAll('-', '')}/`;
            return u.protocol === 'https:' &&
              ['www.sec.gov', 'sec.gov'].includes(u.hostname) &&
              !u.port &&
              !u.username &&
              !u.password &&
              !u.search &&
              !u.hash &&
              u.pathname.startsWith(prefix) &&
              /^[A-Za-z0-9_.-]+$/.test(u.pathname.slice(prefix.length))
              ? u.href
              : null;
          } catch {
            return null;
          }
        };
        function render(label) {
          const snap = snapshots[label];
          main.replaceChildren();
          document
            .querySelectorAll('[data-report]')
            .forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.report === label)));
          add('h1', `${snap.question} · ${label}`);
          add('p', `研究截至 ${snap.as_of}；期限 ${snap.horizon_months} 个月；计价 ${snap.currency}`);
          const conclusion = add('section', '');
          conclusion.className = 'card';
          add('h2', '比较结论', conclusion);
          add(
            'p',
            `排序：${snap.ranking_order.length ? snap.ranking_order.join(' > ') : '待核实'}。`,
            conclusion,
          );
          for (const c of snap.candidates)
            add('p', `${c.symbol}：${c.decisive_reasons.join('；') || '判断依据待补充'}`, conclusion);
          for (const warning of snap.comparability_warnings || [])
            add('p', `可比性限制：${warning}`, conclusion);
          for (const c of snap.candidates) {
            const f = c.fact_bundle,
              section = add('section', '');
            section.className = 'card';
            add('h2', `${c.symbol} · ${c.company_name}`, section);
            add(
              'p',
              `披露期间 ${f.period_label}（截至 ${f.period_end_date}）；${f.form_type}；披露时间 ${f.disclosed_at}`,
              section,
            );
            add('h3', '经营输入与参考价格', section);
            add(
              'p',
              `每股有形账面价值 ${field(f.tbvps_reported_usd ?? f.tbvps_xbrl_std_usd, ' USD/股')}；ROTCE ${field(f.rotce_pct, '%')}；CET1 ${field(f.cet1_pct, '%')}。`,
              section,
            );
            add(
              'p',
              `参考价 ${field(c.reference_price?.price_usd, ' USD/股')}；价格日期 ${field(c.reference_price?.price_date)}；来源 ${field(c.reference_price?.provider)}。`,
              section,
            );
            if (c.missing_inputs?.length) add('p', `缺失输入：${c.missing_inputs.join('；')}`, section);
            add('h3', '情景与估值理由', section);
            const table = add('table', '', section),
              head = add('tr', '', table);
            ['情景', '总回报', '目标价 / 股息', '估值理由与假设'].forEach((x) => add('th', x, head));
            for (const scenario of c.scenarios) {
              const row = add('tr', '', table);
              add(
                'td',
                { base: '基准', downside: '下行', upside: '上行' }[scenario.scenario_name] ||
                  scenario.scenario_name,
                row,
              );
              add('td', field(scenario.total_return_pct, '%'), row);
              add(
                'td',
                `${field(scenario.ending_price_usd, ' USD/股')} / ${field(scenario.period_cash_dividends_per_share_usd, ' USD/股')}`,
                row,
              );
              add(
                'td',
                `${scenario.multiple_rationale || '未提供'}；股息：${scenario.dividend_rationale || '未提供'}`,
                row,
              );
            }
            add('h3', '反证与风险', section);
            add('p', c.strongest_counterpoint || '未提供反证', section);
            if (f.counter_evidence?.length) add('p', f.counter_evidence.join('；'), section);
            add('h3', '来源与原文', section);
            link(section, `SEC ${f.form_type} 披露目录（${f.accession}）`, indexUrl(c));
            const evidence = Object.entries(f.metric_provenance || {});
            let valid = 0;
            for (const [key, e] of evidence) {
              const url = checkedUrl(c, e);
              if (!url) continue;
              valid++;
              const p = add(
                'p',
                `${key}：${e.row || '披露原文'}；${e.column || ''}；原值 ${field(e.raw_value)}。 `,
                section,
              );
              link(p, `打开 ${e.exhibit || 'SEC 披露'}原文`, url);
            }
            if (!valid) add('p', '此快照未提供可定位指标行的原文链接；可从上方披露目录继续查找。', section);
            const details = add('details', '', section);
            add('summary', '技术字段（本期快照）', details);
            add('pre', JSON.stringify(c, null, 2), details);
          }
          const flip = add('section', '');
          flip.className = 'card';
          add('h2', '排序改变条件与未知项', flip);
          for (const f of snap.flip_conditions || [])
            add('p', `${f.description} → ${f.effect_summary}`, flip);
          if (!snap.flip_conditions?.length) add('p', '未提供翻转条件。', flip);
          if (snap.pending_proposals?.some((p) => p.status === 'pending'))
            add('p', '本期存在待确认判断修改建议。', flip);
          else add('p', '本期没有待确认判断修改建议。', flip);
        }
        document
          .querySelectorAll('[data-report]')
          .forEach((b) => b.addEventListener('click', () => render(b.dataset.report)));
        render('T0');
      },
      { t0, t1 },
    );
    const sourceUrls = new Set();
    for (const [label, snap] of [
      ['T0', t0],
      ['T1', t1],
    ]) {
      await reportPage.getByRole('button', { name: `${label} 报告` }).click();
      const main = reportPage.locator('main'),
        body = await main.innerText();
      const links = await main.locator('a').evaluateAll((as) => as.map((a) => a.href));
      links.forEach((u) => sourceUrls.add(u));
      const expectedSections = [
        '比较结论',
        '经营输入与参考价格',
        '情景与估值理由',
        '反证与风险',
        '来源与原文',
        '排序改变条件与未知项',
      ];
      const complete =
        body.includes(snap.question) &&
        snap.candidates.every((c) => body.includes(c.symbol) && body.includes(c.fact_bundle.period_label)) &&
        expectedSections.every((x) => body.includes(x)) &&
        links.length >= snap.candidates.length &&
        !body.includes('双价归因') &&
        !body.includes('事实变化');
      report(
        `independent ${label} reading scope`,
        complete,
        'date, ranking, inputs, scenarios, rationale, counterpoints and clickable SEC sources; no diff',
      );
    }
    // Network access is recorded as observed, not silently equated with a valid link.
    const sourceReachability = [];
    for (const url of sourceUrls) {
      try {
        const r = await reportPage.request.get(url, {
          timeout: 12000,
          headers: { 'User-Agent': 'ForesightNine-QA qa@example.test' },
        });
        sourceReachability.push({ url, status: r.status() });
      } catch (e) {
        sourceReachability.push({ url, error: e.message.split('\n')[0] });
      }
    }
    report(
      'SEC source reachability',
      sourceReachability.length > 0 && sourceReachability.every((x) => x.status >= 200 && x.status < 300),
      sourceReachability,
    );
    if (interactive) {
      // Keep only the assigned group visible during a facilitated session.
      if (interactive === 'reports') await page.close();
      else await reportPage.close();
      await (interactive === 'reports' ? reportPage : page).bringToFront();
      console.log(`本地 ${interactive} 阅读窗口已打开；主持人在此终端按 Enter 结束。`);
      await new Promise((resolve) => process.stdin.once('data', resolve));
    }
    if (!reportPage.isClosed()) await reportPage.close();
    report('no export', exports === 0, 'no export endpoint invoked');
    report(
      'console health',
      errors.length === 0,
      errors.length ? errors.join('; ').slice(0, 500) : 'no browser page or console errors',
    );
  } finally {
    await browser.close();
    console.log(JSON.stringify({ input, root, checks, errors, failedPaths }, null, 2));
  }
})().catch((e) => {
  console.error(e.stack);
  process.exitCode = 1;
});
