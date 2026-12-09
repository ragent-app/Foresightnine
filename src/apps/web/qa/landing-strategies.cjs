// Controlled routing comparison: all research and event records below are synthetic.
// In an isolated shell start a memory API, then a Vite server (from src/):
//   cd apps/api && FORESIGHTNINE_LOCAL_AUTH_MODE=mock FORESIGHTNINE_STORAGE_MODE=memory \
//     FORESIGHTNINE_RADAR_BG_ENABLED=0 FORESIGHTNINE_GDELT_ENABLED=0 \
//     uv run uvicorn app.main:app --host 127.0.0.1 --port 18971
//   VITE_FORESIGHTNINE_LOCAL_AUTH=mock FORESIGHTNINE_DEV_API_TARGET=http://127.0.0.1:18971 \
//     corepack pnpm --filter @foresightnine/web dev --port 18972 --strictPort
// PLAYWRIGHT_MODULE=/absolute/path/to/playwright-core node apps/web/qa/landing-strategies.cjs
// Optional: QA_BASE_URL, QA_OUT, CHROME_PATH. QA_OUT enables matrix and two screenshots.
// Run only against isolated local test servers, never a real account or persistent database.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright-core');

const root = process.env.QA_BASE_URL || 'http://127.0.0.1:18972';
const url = new URL(root);
assert(
  ['localhost', '127.0.0.1', '[::1]'].includes(url.hostname) && url.protocol === 'http:',
  'Use an isolated loopback server',
);
const out = process.env.QA_OUT;
if (out) fs.mkdirSync(out, { recursive: true });
const topic = {
  schema_version: '1',
  topic_id: 'fixture-topic',
  owner_id: 'fixture-account',
  request: { question: '夹具研究', source_ids: [], scope: '' },
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
  versions: [
    {
      version_id: 'fixture-version',
      created_at: '2026-01-01T00:00:00Z',
      content: {
        summary: '',
        sources: [],
        source_candidates: [],
        facts: [],
        calculations: [],
        claims: [],
        charts: [],
        tables: [],
        gaps: [],
        turns: [],
      },
      review: 'draft',
      note: '',
      source_ids: [],
      created_by: 'user',
    },
  ],
};
const item = {
  inbox_item_id: 'mock-event',
  account_id: topic.owner_id,
  topic_id: topic.topic_id,
  cik: '0000019617',
  symbol: 'JPM',
  source_channel: 'earnings_delta',
  event_thread_key: 'fixture',
  headline: '夹具：排序变化',
  summary: '用于入口策略对照',
  impact_level: 'high',
  direction: 'mixed',
  affected_pillars: [],
  linked_claim_ids: [],
  snapshot_id: 'mock-snapshot',
  review_state: 'unread',
  scorecard_diff: { ranking_changed: true },
  pending_proposal_count: 0,
  created_at: '2026-01-13T16:30:00Z',
  updated_at: '2026-01-13T16:30:00Z',
};

(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROME_PATH || '/usr/bin/google-chrome',
    headless: true,
    args: ['--no-sandbox'],
  });
  const results = [];
  const pageErrors = [];
  let profile = {};
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    page.on('pageerror', (error) => pageErrors.push(error.message));
    await page.goto(root);
    await page.getByText('开发环境本地账户').click();
    await page.getByLabel('邮箱').fill(`route-${Date.now()}@example.test`);
    await page.getByLabel('密码').fill('local-test-password-only!');
    await page.getByRole('button', { name: '注册' }).click();
    await page.waitForURL('**/research');
    await page.route('**/v2/research/**', async (route) => {
      const path = new URL(route.request().url()).pathname;
      if (route.request().method() !== 'GET') return route.continue();
      if (path === '/v2/research/topics' && profile.fail)
        return route.fulfill({ status: 503, contentType: 'application/json', body: '{}' });
      let value;
      if (path === '/v2/research/topics') value = profile.existing ? [topic] : [];
      else if (path === '/v2/research/radar/subscriptions') value = [];
      else if (path === '/v2/research/inbox') {
        const items = profile.event ? [{ ...item, ...profile.event }] : [];
        value = {
          items,
          unread_count: items.filter((entry) => entry.review_state === 'unread').length,
          total_count: items.length,
        };
      } else return route.continue();
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(value) });
    });
    const cases = [
      ['new_research', { existing: false }, 'research'],
      ['important_update', { existing: true, event: {} }, 'updates'],
      ['ordinary_return', { existing: true }, 'research'],
      [
        'read_pending',
        {
          existing: true,
          event: {
            review_state: 'read',
            scorecard_diff: { ranking_changed: false },
            pending_proposal_count: 1,
          },
        },
        'updates',
      ],
      ['handled', { existing: true, event: { review_state: 'read', pending_proposal_count: 0 } }, 'research'],
    ];
    const landing = {
      research: { research: '/research', updates: '/inbox', contextual: '/research' },
      updates: { research: '/research', updates: '/inbox', contextual: '/inbox' },
    };
    for (const [name, state, destination] of cases) {
      for (const strategy of ['research', 'updates', 'contextual']) {
        profile = state;
        await page.evaluate(() =>
          Object.keys(localStorage)
            .filter((key) => key.startsWith('foresightnine.web.last-section.v1:'))
            .forEach((key) => localStorage.removeItem(key)),
        );
        await page.goto(`${root}/?landing=${strategy}`);
        await page.waitForURL(/\/(research|inbox)$/);
        const initial = new URL(page.url()).pathname;
        assert.equal(initial, landing[destination][strategy], `${name}/${strategy} landing`);
        const target = destination === 'research' ? '/research' : '/inbox';
        const switches = Number(initial !== target);
        if (switches)
          await page
            .getByRole('link', { name: destination === 'research' ? '研究' : '更新', exact: true })
            .click();
        await page.waitForURL(`**${target}`);
        await (
          destination === 'research'
            ? page.getByRole('heading', { name: '你想研究什么？' })
            : page.getByRole('heading', { name: '变化收件箱 & SEC 雷达' })
        ).waitFor();
        results.push({ name, strategy, initial, target, switches });
        if (out && name === 'important_update' && strategy === 'contextual')
          await page.screenshot({ path: `${out}/important-update.png` });
      }
    }
    profile = { existing: true };
    await page.goto(root + '/research');
    await page.getByRole('link', { name: '更新', exact: true }).click();
    await page.waitForURL('**/inbox');
    await page.goto(root + '/?landing=contextual');
    await page.waitForURL(/\/(research|inbox)$/);
    assert.equal(new URL(page.url()).pathname, '/inbox', 'last selected section');
    results.push({ name: 'ordinary_return_last_updates', actual: '/inbox' });

    profile = { existing: true, fail: true };
    await page.goto(root + '/?landing=contextual');
    await page.waitForURL('**/inbox');
    await page.getByText(/更新状态暂不完整/).waitFor();
    results.push({ name: 'failed_state_fallback', actual: '/inbox', warningVisible: true });

    profile = { existing: true, event: {} };
    const deep = `/research/${topic.topic_id}?snapshot=historical-fixture`;
    await page.goto(root + deep);
    await page.getByRole('heading', { name: '找不到这个研究' }).waitFor();
    assert.equal(
      new URL(page.url()).pathname + new URL(page.url()).search,
      deep,
      'deep link must not be displaced',
    );
    assert.deepEqual(pageErrors, [], 'uncaught browser errors');
    results.push({ name: 'missing_historical_deep_link', actual: deep, notFoundVisible: true });
    if (out) await page.screenshot({ path: `${out}/historical-404.png` });
  } finally {
    if (out) fs.writeFileSync(`${out}/matrix.json`, JSON.stringify({ results, pageErrors }, null, 2));
    await browser.close();
  }
  console.log(JSON.stringify({ results, pageErrors }, null, 2));
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
