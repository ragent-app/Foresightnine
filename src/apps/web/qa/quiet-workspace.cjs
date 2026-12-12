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
  const button = name => page.getByRole("button", { name, exact: true });
  const question = page.getByLabel("研究问题", { exact: true });
  const snap = async name => {
    assert.equal(await page.evaluate(() => document.body.scrollWidth), width);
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
  if (width === 390) assert.ok(home.count <= 10);
  await snap("home");

  const layout = () => page.evaluate(() => {
    const nodes = document.querySelectorAll(".home h1, .prompts, .composer, .composer textarea, .bar > *, .bottom-nav");
    return [...nodes].map(node => node.getBoundingClientRect().toJSON());
  });
  const initial = await layout();
  if (mobile) await question.tap();
  else await question.click();
  await snap("focused");
  assert.deepEqual(await layout(), initial, "focusing the question should not move the page or controls");
  assert.ok(await page.locator("button, button svg, a[href], textarea").evaluateAll(nodes =>
    nodes.every(node => getComputedStyle(node).webkitTapHighlightColor === "rgba(0, 0, 0, 0)")));
  await question.fill("营收");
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
    const send = await button("开始研究").boundingBox();
    const nav = await page.locator(".bottom-nav").boundingBox();
    assert.ok(send && nav && send.y + send.height <= nav.y);
    assert.ok(await question.evaluate(node => node.scrollHeight > node.clientHeight));
    await page.setViewportSize({ width, height });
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
      saved.draft.staged = ["微软年度报告.pdf", "苹果年度报告.pdf", "收入对比表.csv"].map((title, i) => ({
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
    await button("移除资料 收入对比表.csv").click();
    assert.equal(await page.locator(".composer .token").count(), 2);
  }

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
  await proof.click();
  await page.locator(".calc-input mark").first().waitFor();
  await snap("proof");
  await page.keyboard.press("Escape");
  await page.waitForFunction(() => document.activeElement.textContent.trim() === "查看计算与原文");
  await proof.click();
  await button("定位到原文").first().click();
  await page.locator(".reader-text mark.on").waitFor();
  await snap("reader");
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
