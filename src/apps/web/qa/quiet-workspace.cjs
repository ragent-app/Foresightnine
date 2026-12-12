// Run after vite build. WEB_DIST, QA_OUT, PLAYWRIGHT_MODULE and CHROME_PATH are optional.
// Only fixed mock data and loopback HTTP are used. No app request reaches an external server.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright-core");
const dist = path.resolve(process.env.WEB_DIST || path.join(__dirname, "../dist"));
const output = process.env.QA_OUT;
const sizes = [[320, 640], [390, 844], [900, 710], [1440, 900]];

async function metrics(page) {
  return page.evaluate(() => {
    const controls = [...document.querySelectorAll("button, a[href], input, textarea, select, summary")];
    const visible = controls.filter(node => {
      const { x, y, width, height } = node.getBoundingClientRect();
      return width > 0 && height > 0 && node.contains(document.elementFromPoint(x + width / 2, y + height / 2));
    });
    return { height: document.querySelector(".composer").offsetHeight, count: visible.length };
  });
}

async function check(browser, root, session, width, height) {
  const mobile = width < 600;
  const page = await browser.newPage({
    viewport: { width, height }, isMobile: mobile, hasTouch: mobile,
    locale: "zh-CN", timezoneId: "Asia/Shanghai", colorScheme: width === 900 ? "dark" : "light",
  });
  const errors = [];
  const launches = [];
  let comparisons = 0;
  const button = name => page.getByRole("button", { name, exact: true });
  const question = page.getByLabel("研究问题", { exact: true });
  const snap = async name => {
    assert.equal(await page.evaluate(() => document.body.scrollWidth), width);
    if (output && ["reader","proof"].includes(name)) await page.waitForTimeout(350);
    if (output) await page.screenshot({ path: path.join(output, name + width + ".png") });
  };
  page.on("pageerror", error => errors.push(error.message));
  await page.addInitScript(data => sessionStorage.setItem("foresightnine.web.session.v2", JSON.stringify(data)), session);
  await page.route("**/*", async route => {
    const request = route.request();
    const url = new URL(request.url());
    const key = url.pathname;
    const json = data => route.fulfill({ json: data });
    if (url.origin === root && request.resourceType() === "document") return route.fulfill({ path: path.join(dist, "index.html") });
    if (url.origin === root && (key.startsWith("/assets/") || key === "/f9.svg")) return route.fulfill({ path: path.join(dist, key) });
    if (key.endsWith("/continuous/launch")) {
      launches.push(request.postDataJSON());
      return route.fulfill({ status: 422, json: {} });
    }
    if (key.endsWith("/peers/suggest")) return json({symbol:"NVDA", recommended_peers:[], curated_groups:[], user_groups:[]});
    if (key.endsWith("/peers/compare")) {
      comparisons++;
      return json({
        comparison_id: "fixture", primary_symbol: "NVDA", elapsed_ms: 123, cache_hits: 0, cache_misses: 5,
        primary_coordinate_summary: "测试数据", comparability_warnings: [],
        companies: ["NVDA", "AMD", "AVGO", "INTC", "TSM"].map((symbol, i) => ({
          symbol, quality_light: "yellow", currency: "USD", accounting_standard: "US-GAAP", period_basis: "TTM",
          ranks: {}, vs_median: {}, ttm_revenue_yoy_pct: [-8.2, 3.7, 11.1, 0, null][i], market_cap_usd: String((i+1)*1e9),
        })), peer_medians: {ttm_revenue_yoy_pct: "1.85"}, peer_metric_sample_counts: {ttm_revenue_yoy_pct: 4},
      });
    }
    if (key.endsWith("/portfolio") || key.endsWith("/exposure")) return json(null);
    if (request.method() !== "GET") return route.abort();
    if (key.endsWith("/turn-statuses") || key.endsWith("/runs")) return json([]);
    if (key.endsWith("/radar/health")) return json({ enabled_subscriptions: 1, healthy_count: 1, unread_inbox_count: 8, error_count: 0 });
    if (key.endsWith("/continuous/snapshots")) return json({ latest_snapshot: null, snapshots: [] });
    if (key.endsWith("/call-audit/report")) return json(null);
    if (!key.startsWith("/v2/research/")) return route.abort();
    const response = await route.fetch({ url: root + key + url.search, maxRedirects: 0 });
    return route.fulfill({ response });
  });

  await page.goto(root + "/research");
  await page.getByRole("link", { name: /更新 8 条待复核/ }).waitFor();
  if (mobile) await page.locator(".resume").waitFor();
  await page.evaluate(() => document.fonts.ready);
  const home = await metrics(page);
  assert.ok(home.height >= 88 && home.height <= 108);
  const writingWidth = await question.evaluate(node => node.clientWidth - parseFloat(getComputedStyle(node).paddingLeft) * 2);
  assert.ok(writingWidth >= (await page.locator(".composer").boundingBox()).width - 44);
  const toolbar = await button("添加资料").boundingBox();
  const field = await question.boundingBox();
  assert.ok(field.y + field.height <= toolbar.y);
  if (width === 390) {
    assert.ok(home.count <= 10);
    const gap = await page.evaluate(() => document.querySelector(".composer").getBoundingClientRect().top -
      document.querySelector(".prompts").getBoundingClientRect().bottom);
    assert.ok(gap >= 16 && gap <= 24);
    console.log("Prompt gap", gap);
  }
  await snap("home");

  const layout = () => page.evaluate(() => {
    const nodes = document.querySelectorAll(".home h1, .prompts, .composer, .composer textarea, .bar > *, .bottom-nav");
    return [...nodes].map(node => node.getBoundingClientRect().toJSON());
  });
  const nav = page.locator(".bottom-nav");
  const checkKeyboard = async visibleHeight => {
    await nav.waitFor({state:"hidden"});
    const editor = await page.locator(".composer-home").boundingBox();
    const gap = visibleHeight - editor.y - editor.height;
    assert.ok(gap >= 6 && gap <= 14, "composer should sit just above the keyboard");
    const send = await button("开始研究").boundingBox();
    assert.ok(send.y >= 0 && send.y + send.height <= visibleHeight);
  };
  const initial = await layout();
  if (mobile) await question.tap();
  else await question.click();
  await snap("focused");
  assert.deepEqual(await layout(), initial, "focusing the question should not move the page or controls");
  assert.ok(await page.locator("button, button svg, a[href], textarea").evaluateAll(nodes =>
    nodes.every(node => getComputedStyle(node).webkitTapHighlightColor === "rgba(0, 0, 0, 0)")));
  if (width === 390) {
    // Android interactive-widget=resizes-content shrinks both viewports.
    await page.setViewportSize({width, height:448});
    await checkKeyboard(448);
    await snap("keyboard");
    await page.setViewportSize({width,height});
    await nav.waitFor();
    assert.equal(await question.evaluate(n => document.activeElement === n), true);
    // Other browsers shrink only the visual viewport.
    await page.evaluate(() => {
      Object.defineProperty(visualViewport, "height", {configurable:true, value:448});
      visualViewport.dispatchEvent(new Event("resize"));
    });
    await checkKeyboard(448);
    await page.evaluate(() => {
      delete visualViewport.height;
      visualViewport.dispatchEvent(new Event("resize"));
    });
    await nav.waitFor();
    assert.deepEqual(await layout(), initial);
  }
  await question.fill("营收");
  await question.dispatchEvent("keydown", {key:"Enter", isComposing:true});
  await question.dispatchEvent("keydown", {key:"Enter", repeat:true});
  assert.deepEqual(await layout(), initial, "a short draft should stay in place");
  await question.press(mobile ? "Enter" : "Shift+Enter");
  await page.keyboard.insertText("利润");
  assert.equal(await question.inputValue(), "营收\n利润");
  assert.ok(await question.evaluate(node => node.scrollHeight === node.clientHeight));
  assert.equal((await metrics(page)).height, home.height + 24);
  if (mobile) {
    assert.equal((await button("添加资料").boundingBox()).y, toolbar.y);
    await page.setViewportSize({ width, height: height - 300 });
    await snap("compact");
    await question.fill("MSFT 和 AAPL 未来 2 年哪家更值得投资？" + "请详细比较两家公司的收入。".repeat(10));
    await snap("multiline");
    await checkKeyboard(height - 300);
    assert.ok(await question.evaluate(node => node.scrollHeight > node.clientHeight));
    await page.setViewportSize({ width, height });
    await nav.waitFor();
  }
  await question.fill("");
  await page.keyboard.press("Tab");
  assert.ok(await button("添加资料").evaluate(node => node.matches(":focus-visible")));
  await page.keyboard.press("Tab");
  assert.ok(await button("研究方式").evaluate(node =>
    node.matches(":focus-visible") && getComputedStyle(node).outlineStyle === "solid"));
  assert.deepEqual(await layout(), initial, "leaving the question should preserve the page");
  await button("研究方式").click();
  if (!mobile) {
    const anchor = await button("研究方式").boundingBox();
    const menu = await page.getByRole("menu").boundingBox();
    assert.ok(anchor && menu && Math.abs(menu.x - anchor.x) < 20, "menu should stay by the composer");
  }
  await page.getByRole("menuitem", { name: "多股研究" }).click();
  await page.getByLabel("输入 1–6 个美股代码").fill("MSFT, AAPL");
  await button("应用").click();
  await button("开始研究").click();
  await page.locator(".composer [role=alert]").waitFor();
  assert.equal(launches.length, 1);
  assert.deepEqual(launches[0].symbols, ["MSFT", "AAPL"]);
  await question.fill("MSFT 和 AAPL 未来 2 年哪家更值得投资？");
  const dual = await metrics(page);
  if (mobile) assert.ok(dual.height <= (width === 320 ? 190 : 160));
  await snap("dual");
  await page.locator(".range-summary").click();
  await page.getByLabel("持有期（月）").fill("12");
  await button("应用").click();
  await page.getByText(/公司或期限与问题不一致/).waitFor();
  await button("恢复识别结果").click();
  await button("应用").click();
  assert.equal(launches.length, 1);

  if (width === 390) {
    // Restore a draft with several attachments without uploading anything.
    await page.evaluate(() => {
      const key = "foresightnine.web.research-draft.v1";
      const saved = JSON.parse(sessionStorage.getItem(key));
      saved.draft.staged = ["微软本年度完整报告与经营现金流量说明附件.pdf", "苹果年度报告.pdf", "收入对比表.csv"].map((title, i) => ({
        title, source_id: "mock-" + i,
      }));
      sessionStorage.setItem(key, JSON.stringify(saved));
    });
    await page.reload();
    const tokens = page.locator(".composer .tokens");
    await tokens.waitFor();
    await snap("attachments");
    assert.ok(await tokens.evaluate(node => node.scrollWidth > node.clientWidth));
    assert.equal((await question.boundingBox()).width, field.width);
    const title = page.locator(".token-title").first();
    await title.click();
    assert.equal(await title.getAttribute("aria-expanded"), "true");
    await title.click();
    await button("移除资料 收入对比表.csv").click();
    assert.equal(await page.locator(".composer .token").count(), 2);
    assert.ok(await page.evaluate(() => document.activeElement.closest(".token") !== null));
  }

  if (width === 320) {
    await question.fill("MSFT 和 AAPL 未来 2 年哪家更值得投资？" + "请比较收入。".repeat(60));
    for (const h of [263, 290, 320, 340, 375, 400, 544]) {
      await page.setViewportSize({ width, height: h });
      if (h <= 400) await checkKeyboard(h);
      else {
        await nav.waitFor();
        const send = await button("开始研究").boundingBox();
        assert.ok(send.y >= 0 && send.y + send.height <= (await nav.boundingBox()).y);
      }
      await button("研究方式").click();
      await page.waitForTimeout(220);
      const items = page.getByRole("menuitem");
      assert.ok((await items.first().boundingBox()).y >= 0);
      await items.first().press("End");
      const last = await items.last().boundingBox();
      assert.ok(last.y + last.height <= (await button("取消").boundingBox()).y + 1);
      await page.keyboard.press("Escape");
    }
    // A short landscape window alone keeps its centered navigation.
    await page.setViewportSize({width:568,height:320});
    await nav.waitFor();
    assert.ok(await nav.locator("a").evaluateAll(links => links.every(link => {
      const box = link.getBoundingClientRect();
      const range = document.createRange();
      range.selectNodeContents(link);
      const content = range.getBoundingClientRect();
      return Math.abs(content.x + content.width/2 - box.x - box.width/2) < 2;
    })));
    await page.setViewportSize({width,height});
    await nav.waitFor();
  }
  const value = await question.inputValue();
  await page.getByRole("link", {name:/更新 8 条待复核/}).click();
  await button("新研究").click();
  await button("取消").click();
  assert.ok(page.url().endsWith("/inbox"));
  await page.waitForFunction(() => document.activeElement.getAttribute("aria-label") === "新研究");
  await page.getByRole("link", {name:"研究",exact:true}).click();
  assert.equal(await question.inputValue(), value);
  await button("新研究").click();
  await button("清空草稿").click();
  await page.waitForFunction(() => document.activeElement.tagName === "TEXTAREA");
  assert.equal(await question.inputValue(), "");
  await question.fill("仅用于验证跨页面的新建操作");
  await page.getByRole("link", {name:/更新 8 条待复核/}).click();
  await button("新研究").click();
  await button("清空草稿").click();
  await question.waitFor();
  assert.equal(await question.inputValue(), "");
  await page.goto(root + "/research/topic_northwind_growth");
  const proof = button("查看计算与原文").last();
  await proof.waitFor();
  const followUp = page.getByLabel("追问", { exact: true });
  const dock = await followUp.boundingBox();
  if (mobile) await followUp.tap();
  else await followUp.click();
  assert.deepEqual(await followUp.boundingBox(), dock, "follow-up should keep its position");
  await followUp.fill("请对比过去五年的扣非净利润，说明主要风险。".repeat(12));
  await snap("followup");
  const report = await page.locator("[data-page=TopicPage]").boundingBox();
  const followUpBox = await followUp.boundingBox();
  assert.ok(report.y + report.height <= followUpBox.y);
  await followUp.fill("");
  await proof.evaluate(n => n.scrollIntoView({block:"center"}));
  await page.waitForTimeout(250);
  const anchor = (await proof.boundingBox()).y;
  await proof.click();
  await page.locator(".calc-input mark").first().waitFor();
  await snap("proof");
  await page.keyboard.press("Escape");
  await page.waitForFunction(() => document.activeElement.textContent.trim() === "查看计算与原文");
  await proof.click();
  await button("定位到原文").first().click();
  await page.locator(".reader-text mark.on").waitFor();
  await snap("reader");
  await button("返回计算").click();
  await button("定位到原文").first().click();
  await page.locator(".reader-text mark.on").waitFor();
  await page.keyboard.press("Escape");
  await page.waitForFunction(() => document.activeElement.textContent.trim() === "查看计算与原文");
  await page.waitForTimeout(300);
  const shift = Math.abs((await proof.boundingBox()).y - anchor);
  console.log("Anchor shift", width, shift);
  assert.ok(shift <= 8);
  if (width === 1440) {
    await proof.click();
    for (const w of [1366,1280,1279,1213,1212,1211,1024,953,952,951,900,899,768]) {
      await page.setViewportSize({width:w,height:768});
      await page.waitForTimeout(300);
      const inspector = page.locator("[data-panel=inspector]");
      assert.equal(await inspector.count(), w >= 952 ? 1 : 0);
      if (w >= 952) {
        const col = await page.locator(".col").first().boundingBox();
        const panel = await inspector.boundingBox();
        assert.ok(col.x + col.width <= panel.x && col.width >= 599, "reading room at " + w);
        assert.equal(await page.locator(".side").isVisible(), w >= 1212);
      }
    }
    await page.keyboard.press("Escape");
    await page.setViewportSize({width,height});
    await page.waitForFunction(() => document.activeElement.textContent.trim() === "查看计算与原文");
    assert.equal(await page.evaluate(() => localStorage.getItem("foresightnine.web.sidebar.v1")), null);
  }
  if (mobile) {
    await button("放大查看").last().click();
    const graph = page.locator(".chart-modal .cg-scroll");
    await graph.waitFor();
    const close = await button("关闭放大视图").boundingBox();
    const csv = await page.locator(".chart-modal-actions .chart-tool-btn").last().boundingBox();
    assert.ok(close.y + close.height <= csv.y || csv.x + csv.width <= close.x);
    assert.ok(await graph.evaluate(n => n.scrollWidth <= n.clientWidth + 1));
    await page.getByLabel("定位节点").selectOption({index:1});
    await button("放大关系图").click();
    assert.ok(await graph.evaluate(n => n.scrollWidth > n.clientWidth));
    await button("适配").click();
    await snap("graph");
    await button("关闭放大视图").click();
    await button("数据表").last().click();
    await page.locator(".graph-list tr[data-active=true]").first().waitFor();

    await page.goto(root + "/compare");
    await button("开始同业对比").click();
    const choice = page.getByLabel("选择对照");
    await choice.selectOption("INTC");
    const row = page.locator(".peer-pair dl > div").filter({hasText:"TTM 营收同比"});
    assert.match(await row.innerText(), /0.00%/);
    await choice.selectOption("TSM");
    assert.match(await row.innerText(), /—/);
    await choice.selectOption("");
    assert.match(await row.innerText(), /1.85%/);
    await button("完整矩阵").click();
    const matrix = page.locator(".peer-table-wrap");
    await matrix.evaluate(n => { n.scrollIntoView({block:"start"}); n.scrollLeft = n.scrollWidth; });
    await page.waitForTimeout(300);
    const metric = await matrix.locator("th").first().boundingBox();
    const last = await matrix.locator("th").last().boundingBox();
    assert.ok(Math.abs(last.x - metric.x - metric.width) < 1);
    assert.ok(last.x + last.width <= width);
    assert.equal(comparisons, 1);
    await snap("matrix");
    await page.goto(root + "/portfolio");
    await button("添加标的").click();
    await page.getByLabel("第 1 行标的").fill("AMD");
    const state = page.getByLabel("第 1 行持有状态");
    await state.selectOption("held");
    const weight = page.getByLabel("第 1 行权重");
    await weight.fill("0");
    await weight.blur();
    await snap("holding");
    assert.equal(await page.locator(".weight-field span").innerText(), "%");
    await state.selectOption("watchlist");
    await page.getByText(/保存后将移除 0%/).waitFor();
    await state.selectOption("held");
    assert.equal(await weight.inputValue(), "0");
    await button("移除").click();
    await button("撤销移除 AMD").click();
    await button("新研究").click();
    await page.getByRole("alertdialog").getByRole("button",{name:"取消"}).click();
    assert.equal(await weight.inputValue(), "0");
  }
  await page.close();
  assert.deepEqual(errors, []);
  console.log({ width, home, dual });
}

(async () => {
  fs.accessSync(path.join(dist, "index.html"));
  if (output) fs.mkdirSync(output, { recursive: true });
  const { createServer } = await import("./mock-api/server.mjs");
  const server = createServer();
  const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || "/usr/bin/google-chrome" });
  try {
    await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
    const root = "http://127.0.0.1:" + server.address().port;
    const response = await fetch(root + "/v1/auth/local/login", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email: "reader@example.test", password: require("node:crypto").randomUUID() }),
    });
    assert.equal(response.status, 200);
    const session = await response.json();
    for (const [width, height] of sizes) await check(browser, root, session, width, height);
  } finally {
    await browser.close();
    server.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
