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
  const platform = require("./platform-check.cjs").platformCheck(width, output);
  const mobile = width < 600;
  const page = await browser.newPage({
    viewport: { width, height }, isMobile: mobile, hasTouch: mobile,
    locale: "zh-CN", timezoneId: "Asia/Shanghai", colorScheme: width === 900 ? "dark" : "light",
  });
  page.setDefaultTimeout(8000);
  const errors = [];
  const launches = [];
  let comparisons = 0;
  const button = name => page.getByRole("button", { name, exact: true });
  const question = page.getByLabel("研究问题", { exact: true });
  const snap = async name => {
    await platform.check(page,name);
    assert.equal(await page.evaluate(() => document.body.scrollWidth), width);
    if (output && ["reader","proof","proofOverview"].includes(name)) await page.waitForTimeout(350);
    if (output) await page.screenshot({ path: path.join(output, name + width + ".png") });
  };
  page.on("pageerror", error => errors.push(error.message));
  await page.addInitScript(data => {
    if (location.pathname !== "/login") sessionStorage.setItem("foresightnine.web.session.v2", JSON.stringify(data));
  }, session);
  await page.route("**/*", async route => {
    const request = route.request();
    const url = new URL(request.url());
    const key = url.pathname;
    const json = data => route.fulfill({ json: data });
    if (url.origin === root && request.resourceType() === "document") return route.fulfill({ path: path.join(dist, "index.html") });
    if (url.origin === root && (key.startsWith("/assets/") || key === "/f9.svg")) return route.fulfill({ path: path.join(dist, key) });
    if (key.endsWith("/auth/providers")) return json({ providers: [{ provider: "google", enabled: true }] });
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
    if (key === "/v1/account") return json({
      account:session.account, plan:"free", entitlement_status:"active",
      quota_limit:200000, quota_consumed:50000, quota_reserved:0, quota_remaining:150000,
      quota_resets_at:"2027-01-01T00:00:00Z", research_model:"test-001",
    });
    if (key === "/v1/admin/status") return json({enabled:true,eligible:true,passphrase_required:false});
    if (key === "/v1/admin/keys") return json({keys:[{name:"example",label:"价格数据",provider_id:"market_data",category:"历史行情",source:"unset"}]});
    if (key === "/v1/admin/audit") return json({entries:[]});
    if (key.endsWith("/model-config")) return json({
      schema_version:"v1", mode:"personal", configured:true, protocol:"openai_chat_completions",
      base_url:"https://api.example.com/v1", model:"test-001", key_hint:"••••test",
    });
    if (key.endsWith("/model-config/models")) return json({
      models:Array.from({length:94}, (_, i) => ({id:"test-"+String(i+1).padStart(3,"0"), efforts:["low","high"], effort_source:"model_api"})),
    });
    if (key.endsWith("/market-data-config")) return json({
      schema_version:"v1", updated_at:null, fallback_order:["market_data"],
      providers:[{provider_id:"market_data", display_name:"示例行情源", enabled:false, requires_key:false,
        personal_key_configured:false, platform_available:true, key_hint:null}],
    });
    if (key.endsWith("/portfolio") || key.endsWith("/exposure")) return json(null);
    if (request.method() !== "GET") return route.abort();
    if (key.endsWith("/turn-statuses") || key.endsWith("/runs")) return json([]);
    if (key.endsWith("/radar/subscriptions")) return json([
      {subscription_id:"fixture", symbol:"TEST", enabled:true, health_status:"healthy"},
    ]);
    if (key.endsWith("/inbox")) return json({
      items: Array.from({length:14}, (_, i) => ({
        inbox_item_id: "fixture-" + i, topic_id: "topic_northwind_growth", headline: "测试更新 " + (i+1),
        summary: i < 8 ? "检查披露中的新增信息及其对原有判断的影响。" : "各公司独立变化 " + i,
        symbol: i < 8 ? "TEST" : "CO" + i, source_channel: "v1_events",
        impact_level: i < 8 ? "high" : "medium", review_state: i < 8 ? "unread" : "read", affected_pillars: [], linked_claim_ids: [],
        created_at: "2026-12-01T00:00:00Z",
      })), unread_count: 8, total_count: 14, pending_decision_count: 0,
    });
    if (key.endsWith("/radar/health")) return json({ enabled_subscriptions: 1, healthy_count: 1, unread_inbox_count: 8, pending_decision_count: 0, error_count: 0 });
    if (key.endsWith("/continuous/snapshots")) return json({ latest_snapshot: null, snapshots: [] });
    if (key.endsWith("/call-audit/report")) return json(null);
    if (!key.startsWith("/v2/research/")) return route.abort();
    // The loopback server may close an idle keep-alive socket between screenshots.
    const response = await route.fetch({ url: root + key + url.search, maxRedirects: 0, maxRetries: 2 });
    return route.fulfill({ response });
  });

  if (process.env.SURFACE_WIDTHS) {
    await require(process.env.MOBILE_CHROME ? "./mobile-chrome.cjs" : "./surfaces.cjs").surfaces(page,root,width,snap,output);
    await page.close();
    assert.deepEqual(errors, []);
    return;
  }
  await page.goto(root + "/login");
  const sample = page.locator(".sample-trigger");
  await sample.waitFor();
  await page.evaluate(() => document.fonts.ready);
  await snap("signin");
  await sample.scrollIntoViewIfNeeded();
  const startY = (await sample.boundingBox()).y;
  await sample.click();
  await page.locator(".sample-report summary").click();
  assert.ok(Math.abs((await sample.boundingBox()).y - startY) <= 1);
  await snap("sample");
  if (mobile) await page.goBack();
  else await page.keyboard.press("Escape");
  await page.waitForFunction(() => document.activeElement?.matches(".sample-trigger"));
  assert.ok(Math.abs((await sample.boundingBox()).y - startY) <= 1);

  // Enter through the contextual redirect with a missing update response.
  // Both the visible warning and a wrapped offline message must reserve space.
  const failUpdates = route => route.fulfill({status:503, json:{detail:"unavailable"}});
  await page.route("**/v2/research/radar/subscriptions", failUpdates);
  await page.goto(root + "/");
  const warning = page.locator(".landing-notice");
  await warning.waitFor();
  await question.waitFor();
  const chrome = page.locator(".toolbar");
  const bounds = await warning.boundingBox();
  if (await chrome.isVisible()) {
    const bar = await chrome.boundingBox();
    assert.ok(bar.y + bar.height <= bounds.y, "status below navigation");
  }
  assert.ok(bounds.y + bounds.height <= (await page.locator(".home h1").boundingBox()).y, "status above opening question");
  await snap("landing");
  await button("关闭更新提示").click();
  await warning.waitFor({state:"detached"});
  await page.unroute("**/v2/research/radar/subscriptions", failUpdates);
  await page.reload();
  await question.waitFor();
  assert.equal(await warning.count(), 0, "dismissed notices must stay dismissed on reload");
  const revealHistory = async () => {
    if (width !== 900) return;
    // During slide-out the sidebar is still painted, but already inert.
    if (await page.locator(".desktop-sidebar-toggle").getAttribute("aria-expanded") === "false") {
      await button("展开侧栏").click();
    }
    await button("收起侧栏").waitFor();
    await page.locator("#workspace-sidebar").evaluate(async node => {
      await Promise.allSettled(node.getAnimations().map(a => a.finished));
    });
  };
  await revealHistory();
  await page.getByRole("link", { name: /^更新 8 条/ }).waitFor();
  if (mobile) await page.locator(".resume").waitFor();
  await page.evaluate(() => document.fonts.ready);
  if (width === 1440) {
    await button("搜索研究").click();
    const search = page.getByRole("searchbox", { name: "搜索研究" });
    await search.fill("unmatched-keyword");
    await button("清除搜索").click();
    assert.equal(await search.inputValue(), "");
    await search.press("Escape");
    await button("搜索研究").waitFor();
  }
  if (width === 900) await button("收起侧栏").click();
  const home = await metrics(page);
  assert.ok(home.height >= 88 && home.height <= 108);
  const writingWidth = await question.evaluate(node => node.clientWidth - parseFloat(getComputedStyle(node).paddingLeft) * 2);
  assert.ok(writingWidth >= (await page.locator(".composer").boundingBox()).width - 44);
  const toolbar = await button("添加资料").boundingBox();
  const field = await question.boundingBox();
  assert.ok(field.y + field.height <= toolbar.y);
  if (width === 390) {
    // Settings is in the account menu, outside these four destinations.
    // Keep the original budget of seven non-navigation controls.
    const tabs = page.locator(".bottom-nav a");
    assert.deepEqual(await tabs.locator(".destination-label").allTextContents(), ["研究", "更新", "对比", "资产"]);
    assert.ok(home.count - await tabs.count() <= 7);
    for (const tab of await tabs.all()) {
      const box = await tab.boundingBox();
      assert.ok(box.width >= 44 && box.height >= 44);
    }
    const gap = await page.evaluate(() => document.querySelector(".composer").getBoundingClientRect().top -
      document.querySelector(".prompts").getBoundingClientRect().bottom);
    const welcomeGap = await page.evaluate(() => document.querySelector(".prompts").getBoundingClientRect().top -
      document.querySelector(".home h1").getBoundingClientRect().bottom);
    assert.ok(gap > 80 && Math.abs(welcomeGap) <= 12, "resume belongs with the heading");
    console.log("Prompt gap", gap);
  }
  await revealHistory();
  await snap("home");
  if (width === 900) await button("收起侧栏").click();
  if (width === 390) {
    const readAnchor = () => page.locator(".composer").evaluate(node => {
      const { bottom } = node.getBoundingClientRect();
      return [Math.round(window.innerHeight - bottom), node.offsetHeight, getComputedStyle(node.querySelector("textarea")).fontSize];
    });
    await page.setViewportSize({width:440, height:799});
    const first = await readAnchor();
    await page.setViewportSize({width:440, height:800});
    assert.deepEqual(await readAnchor(), first, "mobile composer anchor crossing 800px");
    await page.setViewportSize({width, height});
  }

  const layout = () => page.evaluate(() => {
    const nodes = document.querySelectorAll(".home h1, .prompts, .composer, .composer textarea, .bar > :not(.send), .bottom-nav");
    return [...nodes].map(node => node.getBoundingClientRect().toJSON());
  });
  const nav = page.locator(".bottom-nav");
  if (mobile) {
    // Compare computed values directly. A translucent fill loses precision
    // when premultiplied into a one-pixel canvas and read back.
    assert.deepEqual(await nav.evaluate(el => [
      getComputedStyle(el.querySelector(".tab-lens")).backgroundColor,
      getComputedStyle(el.querySelector("a[aria-current]")).color,
    ]), ["rgba(120, 120, 128, 0.16)", "rgb(26, 26, 26)"]);
  }
  const checkKeyboard = async visibleHeight => {
    await nav.waitFor({state:"hidden"});
    const editor = await page.locator(".composer-home").boundingBox();
    const gap = visibleHeight - editor.y - editor.height;
    assert.ok(gap >= 6 && gap <= 14, "composer should sit just above the keyboard");
    const tool = await button("研究方式").boundingBox();
    assert.ok(tool.y >= 0 && tool.y + tool.height <= visibleHeight);
  };
  assert.equal(await button("开始研究").count(), 0);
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
  await page.locator(".home h1").waitFor({state:"visible"});
  assert.ok(await button("开始研究").isEnabled());
  await question.press(mobile ? "Enter" : "Shift+Enter");
  await page.keyboard.insertText("利润");
  assert.equal(await question.inputValue(), "营收\n利润");
  assert.ok(await question.evaluate(node => node.scrollHeight === node.clientHeight));
  const lineHeight = await question.evaluate(n => parseFloat(getComputedStyle(n).lineHeight));
  assert.equal(lineHeight, 22);
  assert.equal((await metrics(page)).height, home.height + lineHeight);
  if (mobile) {
    assert.ok(Math.abs((await button("添加资料").boundingBox()).y - toolbar.y) <= 1 / 64, "toolbar must stay fixed to within one layout unit");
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
  await page.getByRole("menu").waitFor();
  await page.waitForTimeout(240);
  assert.ok(await page.getByRole("menuitem").evaluateAll(items => items.every(item =>
    getComputedStyle(item).outlineStyle === "none")), "pointer-opened menus have no focus ring");
  await snap("mode");
  if (width === 390 || width === 1440) {
    const cdp = await page.context().newCDPSession(page);
    await cdp.send("Emulation.setEmulatedMedia", {features:[{name:"prefers-reduced-transparency",value:"reduce"}]});
    await page.waitForFunction(() => matchMedia("(prefers-reduced-transparency: reduce)").matches);
    assert.ok(await page.locator(".material").evaluateAll(nodes => nodes.every(node => {
      const s = getComputedStyle(node);
      return s.backdropFilter === "none" && s.backgroundImage === "none" &&
        s.backgroundColor.startsWith("rgb(") && s.boxShadow === "none";
    })), "menus and buttons must honor reduced transparency");
    await cdp.send("Emulation.setEmulatedMedia", {features:[]});
    await cdp.detach();
  }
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
    await button("展开已选资料（3）").click();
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
    assert.ok(await question.evaluate(node => document.activeElement === node), "range dismissal must not steal input focus");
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
      // The floating unread badge is offset from the centered icon and label.
      return [".nav-glyph", ".destination-label"].every(selector => {
        const content = link.querySelector(selector).getBoundingClientRect();
        return Math.abs(content.x + content.width/2 - box.x - box.width/2) < 2;
      });
    })));
    await page.setViewportSize({width,height});
    await nav.waitFor();
  }
  const value = await question.inputValue();
  await revealHistory();
  await page.getByRole("link", {name:/^更新 8 条/}).click();
  await page.locator(".inbox-page").waitFor();
  // Top-level tools no longer have a second global composer shortcut on phones.
  // Changing tabs must preserve the draft. Clearing it is an explicit research action.
  const openClear = async () => {
    await button("研究方式").click();
    await page.getByRole("menuitem", {name:"清空草稿"}).click();
  };
  const returnHome = () => page.getByRole("link", {name:"研究",exact:true}).click();
  if (mobile) {
    await returnHome();
    await openClear();
    await page.getByRole("alertdialog").getByRole("button",{name:"取消"}).click();
    assert.ok(page.url().endsWith("/research"));
    await page.waitForFunction(() => document.activeElement.getAttribute("aria-label") === "研究方式");
  } else {
    await revealHistory();
    await button("新研究").click();
    await button("取消").click();
    assert.ok(page.url().endsWith("/inbox"));
    await page.waitForFunction(label => document.activeElement.getAttribute("aria-label") === label, width === 900 ? "展开侧栏" : "新研究");
    await revealHistory();
    await returnHome();
  }
  assert.equal(await question.inputValue(), value);
  await button("研究方式").click();
  await page.getByRole("menuitem", {name:"清空草稿"}).click();
  await button("清空草稿").click();
  await page.waitForFunction(() => document.activeElement.tagName === "TEXTAREA");
  assert.equal(await question.inputValue(), "");
  await question.fill("仅用于验证跨页面的新建操作");
  await revealHistory();
  await page.getByRole("link", {name:/^更新 8 条/}).click();
  await page.locator(".inbox-page").waitFor();
  if (mobile) {
    await returnHome();
    assert.equal(await question.inputValue(), "仅用于验证跨页面的新建操作");
    await openClear();
  } else {
    await revealHistory();
    await button("新研究").click();
  }
  await button("清空草稿").click();
  await question.waitFor();
  assert.equal(await question.inputValue(), "");
  await page.goto(root + "/research/topic_northwind_growth");
  const proof = page.locator(".check-numbers button").last();
  await page.locator(".proof-alert").last().waitFor();
  await proof.waitFor();
  const followUp = page.getByLabel("追问", { exact: true });
  await page.evaluate(() => document.fonts.ready);
  await snap("report");
  const lastAnswer = page.locator(".turn").last();
  // A report is readable in full on entry, without opening any disclosure.
  await lastAnswer.locator(".md-table-scroll").first().waitFor();
  const periodChart = lastAnswer.locator(".chart-card[data-periods]").first();
  await periodChart.locator("canvas").first().waitFor();
  assert.equal(await periodChart.locator(".chart-subtitle").count(), 0);
  assert.match(await periodChart.locator(".chart-foot").innerText(), /截至 2026-08-05/);
  await periodChart.evaluate(el => el.scrollIntoView({block:"center"}));
  await snap("periods");
  const documentLink = periodChart.locator(".chart-foot button.document-link");
  assert.equal(await documentLink.count(),1);
  assert.equal(await documentLink.locator("svg,.source-mark").count(),1);
  assert.doesNotMatch(await periodChart.locator(".chart-foot").innerText(), /来源/);
  await documentLink.click();
  await page.locator(".reader-text").waitFor();
  await page.keyboard.press("Escape");
  await page.locator("[data-panel]").waitFor({state:"detached"});
  await periodChart.getByRole("button", { name:"数据表",exact:true }).click();
  await periodChart.locator("table").first().waitFor();
  assert.match(await periodChart.innerText(), /31[.]07%/);
  await periodChart.getByRole("button", { name:"图表",exact:true }).click();
  await periodChart.locator("canvas").first().waitFor();
  await lastAnswer.locator(".ask").evaluate(el => el.scrollIntoView({block:"center"}));
  await lastAnswer.locator(".claims.elevated").waitFor();
  assert.equal(await lastAnswer.getByRole("button", { name: "完整报告" }).count(), 0);
  const opening = lastAnswer.locator(".answer-lead");
  assert.ok(await lastAnswer.evaluate(el => {
    const framed = node => {
      const css = getComputedStyle(node);
      return parseFloat(css.borderRadius) >= 16 && css.backgroundColor !== "rgba(0, 0, 0, 0)";
    };
    const overview = el.querySelector(".answer-overview");
    return framed(overview) && !overview.contains(el.querySelector(".ask"))
      && [...el.querySelectorAll(".md-table-scroll,.chart-card,.claims.elevated")].every(node => {
        for (let part = node; part && part !== el; part = part.parentElement) {
          if (framed(part)) return true;
        }
        return false;
      });
  }), "answer, tables, charts and findings have rounded surfaces independent of the question");
  const working = lastAnswer.locator(".lead-workings");
  assert.equal(await working.locator(".md-ratio").first().isVisible(),false);
  await working.locator("summary").click();
  const reading = await opening.evaluate(node => {
    const [answer, detail] = node.querySelectorAll("p");
    const size = element => parseFloat(getComputedStyle(element).fontSize);
    const table = node.closest(".answer").querySelector(".md-table-scroll");
    const arithmetic = Array.from(node.closest(".answer-overview").querySelectorAll(".md-ratio"));
    return {
      answer: size(answer), body: size(detail),
      line: parseFloat(getComputedStyle(detail).lineHeight),
      space: detail.getBoundingClientRect().top - answer.getBoundingClientRect().bottom,
      cell: size(table.querySelector("td")),
      intact: arithmetic.length === 2 && arithmetic.every(part =>
        part.getBoundingClientRect().height <= parseFloat(getComputedStyle(part).lineHeight) + 1),
    };
  });
  console.log("Reading", width, reading);
  assert.ok(reading.answer > reading.body);
  assert.deepEqual([reading.answer, reading.body, reading.line, reading.cell],
    width < 900 ? [22,20,25,17] : [26,22,26,17], "platform report typography");
  assert.ok(reading.cell >= 17 && reading.space >= 24);
  assert.ok(reading.intact, "short parenthesized ratios fit on one line");
  await working.locator("summary").click();
  const lastQuestion = page.locator(".turn .ask").last();
  assert.ok(await lastQuestion.evaluate(node => node.scrollHeight <= node.clientHeight + 1), "show the entire question");
  assert.equal(await opening.locator("h2,h3,h4").count(), 0, "a standalone conclusion replaces the redundant report label");
  assert.equal(await opening.locator(".lead-reading > strong > span").innerText(),"31.07%");
  assert.equal(await opening.locator(":scope > .md-prose > :first-child").innerText(), "营业利润率没有随收入一起提高。");
  if (mobile) await lastQuestion.tap();
  else await lastQuestion.hover();
  await button("编辑问题").click();
  await page.locator(".ask-edit textarea").waitFor();
  await button("取消").click();
  await lastQuestion.waitFor();
  await page.locator(".topic-title button").first().click();
  await page.waitForFunction(() => document.activeElement.matches(".title-edit"));
  await page.keyboard.press("Escape");
  await lastQuestion.waitFor();
  if (mobile) {
    const table = page.locator(".answer .md-table-scroll").last();
    assert.ok(await table.evaluate(node => node.scrollWidth <= node.clientWidth + 1), "the example comparison should fit");
  }
  if (width === 390) {
    // Fiscal periods and the displayed units must stay together on either
    // side of typical Android layout widths, regardless of font metrics.
    const table = page.locator(".answer .md-table-scroll").last();
    for (let w = 359; w <= 371; w++) {
      await page.setViewportSize({ width: w, height });
      await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
      assert.ok(await table.evaluate(node => node.scrollWidth <= node.clientWidth + 1), "financial comparison at " + w);
    }
    await page.setViewportSize({width, height});
    await page.emulateMedia({forcedColors: "active", reducedMotion: "reduce"});
    await snap("forced");
    assert.equal(await followUp.evaluate(n => getComputedStyle(n).borderTopWidth), "0px");
    await page.emulateMedia({forcedColors: "none", reducedMotion: "no-preference"});
    await page.evaluate(() => { document.documentElement.style.fontSize = "200%"; });
    await snap("zoom");
    await page.evaluate(() => document.documentElement.style.removeProperty("font-size"));
  }
  const composer = page.locator(".composer-dock");
  const settleWidth = () => composer.evaluate(async node => {
    getComputedStyle(node).width;
    await Promise.allSettled(node.getAnimations().map(a => a.finished));
  });
  await settleWidth();
  const dock = await composer.boundingBox();
  assert.equal(dock.height, 48);
  assert.equal(await button("发送").count(), 0);
  assert.ok((await page.locator(".dock").boundingBox()).height <= 84, "idle dock too tall");
  if (mobile) await followUp.tap();
  else await followUp.click();
  await settleWidth();
  const expanded = await composer.boundingBox();
  assert.ok(expanded.width > dock.width && expanded.y === dock.y, "expand in place on focus");
  await followUp.fill("请对比过去五年的扣非净利润，说明主要风险。".repeat(12));
  await snap("followup");
  // The scrollport now extends behind the glass. The last line must still clear
  // the expanded composer, and the first line must clear the floating toolbar.
  const report = page.locator("[data-page=TopicPage]");
  await report.evaluate(node => { node.scrollTop = node.scrollHeight; });
  await page.waitForFunction(() => !document.querySelector(".app").hasAttribute("data-under-bottom"));
  const edges = await report.evaluate(node => {
    const rect = node.getBoundingClientRect();
    const dock = document.querySelector(".dock").getBoundingClientRect();
    const top = document.querySelector(".toolbar").getBoundingClientRect();
    return {
      last:node.querySelector(".col").getBoundingClientRect().bottom, dock:dock.top,
      behind:rect.y <= top.top && rect.bottom >= dock.bottom - 1,
      clearance:parseFloat(getComputedStyle(node).scrollPaddingBottom),
      dockHeight:dock.height,
    };
  });
  assert.ok(edges.behind && edges.last <= edges.dock + 1, JSON.stringify(edges));
  assert.ok(Math.abs(edges.clearance - edges.dockHeight) <= 1, "scroll clearance must follow composer height");
  await report.evaluate(node => { node.scrollTop = 0; });
  assert.ok((await report.locator(".col").first().boundingBox()).y >= (await page.locator(".toolbar").boundingBox()).height - 1);
  await followUp.fill("");
  await proof.evaluate(n => n.scrollIntoView({block:"center"}));
  await page.waitForTimeout(250);
  const original = await proof.boundingBox();
  const anchor = original.y;
  const measure = () => page.locator(".answer-lead").last().boundingBox();
  const beforeOpen = await measure();
  await proof.click();
  await page.locator(".calc-input button.calc-fact").first().waitFor();
  assert.equal(await page.locator(".calc-proof").first().locator(".document-link").count(),1);
  await snap("proofOverview");
  assert.equal(await page.locator(".calc-proof").count(), 3);
  await page.locator(".calc-method summary").first().click();
  await page.locator(".calc-proof .expression").first().waitFor();
  await snap("proof");
  const afterOpen = await measure();
  const docked = await page.locator("[data-panel=inspector]").count();
  // Docking takes 360px out of the main column. Its center moves by 180px,
  // while the compact editor remains centered within the reading column.
  await settleWidth();
  const dockAfter = await composer.boundingBox();
  const shiftX = docked ? -180 : 0;
  const center = rect => rect.x + rect.width/2;
  const shrink = docked ? 180 : 0;
  for (const [before,after] of [[beforeOpen,afterOpen],[dock,dockAfter]]) {
    assert.ok(Math.abs(center(after)-center(before)-shiftX) <= 2);
    const target = before === dock ? Math.min(460, (await page.locator(".dock-inner").boundingBox()).width * .76) : before.width - shrink;
    assert.ok(Math.abs(after.width-target) <= 2);
  }
  assert.ok(Math.abs(dockAfter.y-dock.y) <= 2);
  assert.ok(Math.abs((await proof.boundingBox()).y-anchor) <= 2, "keep the source in place when lines reflow");
  const discrepancy = page.locator(".calc-proof").first().locator(".proof-issue");
  await discrepancy.waitFor();
  assert.deepEqual(await discrepancy.locator(".proof-values b").allInnerTexts().then(values => values.map(v => v.trim())),
    ["-0.38 pp", "-0.38%"], "keep report and recorded units separate");
  await page.keyboard.press("Escape");
  await page.waitForFunction(() => document.activeElement.matches(".check-numbers button"));
  await proof.click();
  await page.locator(".calc-input button.calc-fact").first().click();
  await page.locator(".reader-text mark.on").waitFor();
  assert.equal(await page.locator("mark.cited").count(), 0);
  await snap("reader");
  assert.ok(await page.locator(".reader-text mark.on").evaluate(el => {
    const box = el.getBoundingClientRect(), reader = el.closest(".source-reader").getBoundingClientRect();
    return box.top >= reader.top && box.bottom <= reader.bottom;
  }), "the current quote should be visible without scrolling");
  const info = page.locator(".reader-info");
  const revealInfo = button("资料详情");
  assert.ok(await info.isHidden());
  assert.doesNotMatch(await page.locator("[data-panel]").innerText(), /语义未核验|不可导出|使用限制/);
  await revealInfo.click();
  assert.match(await info.innerText(), /不可导出/);
  assert.match(await info.innerText(), /高亮标出引用位置/);
  assert.match(await info.innerText(), /当前引文\s+字符 \d+–\d+/);
  const fingerprint = info.locator(".reader-fingerprint");
  assert.ok(await fingerprint.locator("code").isHidden());
  await fingerprint.locator("summary").click();
  assert.match(await fingerprint.innerText(), /SHA-256 [a-f0-9]{64}/i);
  await fingerprint.locator("summary").click();
  await snap("readerDetails");
  await revealInfo.click();
  const current = await page.locator("mark.on").innerText();
  await button("下一处").click();
  assert.notEqual(await page.locator("mark.on").innerText(), current);
  await button("上一处").click();
  assert.equal(await page.locator("mark.on").innerText(), current);
  await button("显示全部引用").click();
  assert.ok(await page.locator("mark.cited").count() > 0);
  await button("隐藏其他引用").click();
  if (width === 1440) {
    await button("展开阅读").click();
    await page.locator('[data-panel=overlay]').waitFor();
    await button("并排阅读").click();
    await page.locator('[data-panel=inspector]').waitFor();
  }
  await button("返回计算").click();
  await page.locator(".calc-input button.calc-fact").first().waitFor();
  assert.equal(await page.locator(".calc-proof").count(), 3);
  const lastSource = page.locator(".calc-input button.calc-fact").last();
  // Measure at the click, after browser alignment and before React replaces the panel.
  await lastSource.evaluate(node => node.addEventListener("click", () => {
    window.sourcePositionAtClick = node.closest(".body").scrollTop;
  }, {once:true}));
  await lastSource.click();
  const sourcePosition = await page.evaluate(() => window.sourcePositionAtClick);
  assert.ok(sourcePosition > 0, "the last source should require scrolling");
  await page.locator(".reader-text mark.on").waitFor();
  await page.keyboard.press("Escape");
  await lastSource.waitFor();
  const restored = await page.locator("[data-panel] .body").evaluate(node => node.scrollTop);
  console.log("Calculation scroll", width, sourcePosition, restored);
  assert.ok(Math.abs(restored - sourcePosition) <= 2, "return to the selected fact");
  await page.waitForFunction(() => document.activeElement.closest("[data-panel]")?.querySelector("h2")?.textContent === "计算与原文");
  await page.keyboard.press("Escape");
  await page.waitForFunction(() => document.activeElement.matches(".check-numbers button"));
  await page.waitForTimeout(300);
  const shift = Math.abs((await proof.boundingBox()).y - anchor);
  console.log("Anchor shift", width, shift);
  assert.ok(shift <= 2 && Math.abs((await proof.boundingBox()).x - original.x) <= 2);
  await button("更多操作").click();
  await page.getByRole("menuitem", {name:"导出",exact:true}).click();
  await button("导出版本信息和统计（JSON）").waitFor();
  assert.match(await page.locator("[data-panel]").innerText(), /部分资料不允许导出/);
  assert.equal(await button("导出完整记录（JSON）").count(),0);
  await page.keyboard.press("Escape");
  await page.locator("[data-panel]").waitFor({state:"detached"});
  if (width === 1440) {
    await proof.click();
    for (const w of [1920,1680,1440,1392,1366,1328,1327,1280,1212,1211,1152,1151,1024,996,952,951,900,899,768]) {
      await page.setViewportSize({width:w,height:768});
      await page.waitForTimeout(300);
      const inspector = page.locator("[data-panel=inspector]");
      const expectInspector = w >= 1288 || (w >= 1040 && w < 1152);
      assert.equal(await inspector.count(), expectInspector ? 1 : 0);
      assert.equal(await page.locator("[data-panel=overlay]").count(), expectInspector ? 0 : 1);
      if (expectInspector) {
        const col = await page.locator(".col").first().boundingBox();
        const panel = await inspector.boundingBox();
        assert.ok(col.x + col.width <= panel.x && col.width >= 599, "reading room at " + w);
        await page.locator(".side").waitFor({state: w >= 1152 ? "visible" : "hidden"});
      }
    }
    await page.keyboard.press("Escape");
    await page.setViewportSize({width,height});
    await page.waitForFunction(() => document.activeElement.matches(".check-numbers button"));
    assert.equal(await page.evaluate(() => localStorage.getItem("foresightnine.web.sidebar.v1")), null);
  }
  if (mobile) {
    await button("图表操作").last().click();
    const download = page.waitForEvent("download");
    await page.getByRole("menuitem", {name: "导出 SVG"}).click();
    const svg = await download;
    assert.match(svg.suggestedFilename(), /[.]svg$/);
    assert.match(fs.readFileSync(await svg.path(), "utf8"), /<svg.*<text/s);
    await button("图表操作").last().click();
    await page.getByRole("menuitem", {name:"放大查看"}).click();
    const graph = page.locator(".chart-modal .cg-scroll");
    const path = page.locator(".chart-modal .path-reader");
    await path.waitFor();
    assert.ok(await path.locator("strong").first().evaluate(n => parseFloat(getComputedStyle(n).fontSize) >= 14));
    await path.locator(".path-step > button").first().click();
    await path.locator(".path-step[data-current=true]").waitFor();
    await snap("path");
    await page.locator(".chart-modal").getByRole("button", {name:"完整关系图"}).click();
    await graph.waitFor();
    const close = await button("关闭放大视图").boundingBox();
    const csv = await button("导出图表").boundingBox();
    assert.ok(close.x + close.width < csv.x && Math.abs(close.y - csv.y) < 1);
    assert.ok(await graph.locator(".cg-node-label").first().evaluate(n =>
      parseFloat(getComputedStyle(n).fontSize) * n.getScreenCTM().a >= 14));
    await snap("graph-detail");
    await page.getByLabel("定位节点").selectOption({index:1});
    await button("放大关系图").click();
    assert.ok(await graph.evaluate(n => n.scrollWidth > n.clientWidth));
    await button("适配").click();
    assert.ok(await graph.evaluate(n => n.scrollWidth <= n.clientWidth + 1));
    await snap("graph");
    await button("导出图表").click();
    const csvDownload = page.waitForEvent("download");
    await page.getByRole("menuitem",{name:"导出 CSV"}).click();
    assert.match((await csvDownload).suggestedFilename(), /[.]csv$/);
    await button("关闭放大视图").click();
    await button("数据表").last().click();
    await page.locator(".graph-list tr[data-active=true]").first().waitFor();

    await page.goto(root + "/compare");
    await button("开始同业对比").click();
    const choice = page.getByLabel("选择对照");
    await choice.waitFor();
    await snap("compare");
    assert.ok(await page.getByText("AMD 是 NVDA 的 2 倍").isVisible());
    assert.ok(await page.getByText("AMD 高出 11.9 个百分点").isVisible());
    const pairBars = page.locator(".pair-metric").last().locator(".metric-bar");
    const [a, b] = await pairBars.evaluateAll(bars => bars.map(bar => {
      const rect = bar.querySelectorAll("rect")[1].getBoundingClientRect();
      return {left:rect.left, right:rect.right, zero:bar.querySelector("line").getBoundingClientRect().x};
    }));
    assert.ok(Math.abs(a.zero-b.zero) < 1 && Math.abs(a.right-a.zero) < 1 && Math.abs(b.left-b.zero) < 1);
    if (width === 390) assert.ok((await page.locator(".peer-pair dd").first().boundingBox()).y <= 320);
    assert.equal(await page.locator(".pair-basis").count(),1);
    const company = await page.locator(".pair-head strong").boundingBox();
    assert.ok(Math.abs(company.y - (await choice.boundingBox()).y) < 1);
    const missing = page.locator(".pair-missing").first();
    assert.equal(await missing.evaluate(el => el.open),false);
    await missing.locator("summary").tap();
    assert.match(await missing.innerText(), /企业价值/);
    await missing.locator("summary").tap();
    assert.equal(await page.locator(".peer-pair dd").allTextContents().then(values => values.some(value => value.endsWith("—"))),false);
    await choice.selectOption("INTC");
    const row = page.locator(".peer-pair dl > div").filter({hasText:"TTM 营收同比"});
    assert.match(await row.innerText(), /0.00%/);
    assert.ok(await row.getByText("INTC 高出 8.2 个百分点").isVisible());
    await choice.selectOption("TSM");
    assert.match(await row.innerText(), /—/);
    assert.equal(await row.locator(".metric-bar").count(),0);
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
    await button("添加公司").click();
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
    await button("第 1 行更多操作").click();
    await page.getByRole("menuitem", {name:"移除 AMD"}).click();
    await button("撤销移除 AMD").click();
    await page.locator(".bottom-nav").getByRole("link",{name:"研究"}).click();
    await page.getByRole("alertdialog").waitFor();
    await snap("confirm");
    await page.getByRole("alertdialog").getByRole("button",{name:"取消"}).click();
    assert.equal(await weight.inputValue(), "0");
  }
  if (width === 1440) {
    await page.goto(root + "/compare");
    await button("开始同业对比").click();
    await page.locator(".peer-table").first().waitFor();
    await snap("desktopCompare");
    await page.getByLabel("选择对照").selectOption("AVGO");
    await page.getByText("AVGO 高出 19.3 个百分点").waitFor();
    await page.getByLabel("选择对照").selectOption("AMD");
    assert.equal(await page.getByText(/均无行情/).count(),1);
    const values = page.locator(".peer-table tbody tr:not(.peer-group-row)");
    assert.equal(await values.count(),2);
    assert.match(await values.last().innerText(),/0\.00%/);
    await button("显示全部指标").click();
    assert.equal(await values.count(),20);
    await button("仅看有数据的指标").click();
    assert.equal(await values.count(),2);
    await page.goto(root + "/portfolio");
    await button("添加公司").click();
    await page.getByLabel("第 1 行标的").fill("AMD");
    await page.getByLabel("第 1 行持有状态").selectOption("held");
    await snap("holding");
    await button("新研究").click();
    const prompt = page.getByRole("alertdialog");
    await prompt.waitFor();
    await snap("confirm");
    await prompt.getByRole("button",{name:"取消"}).click();
  }
  if (width === 390 || width === 1440) {
    await page.goto(root + "/inbox");
    const row = page.locator(mobile ? ".event-detail" : "button.event-row").nth(5);
    await row.waitFor();
    await snap("updates");
    await (mobile ? row.locator("summary") : row).click();
    if (!mobile) assert.equal(await page.locator("#inbox-reader h2").innerText(), "测试更新 6");
    const updates = page.locator(".tool-scroll");
    // Measure the actual departure position, with the clicked link in view even on a long list.
    const evidenceLink = (mobile ? row : page.locator("#inbox-reader")).locator(".inbox-link-btn");
    if (mobile) await evidenceLink.evaluate(n => n.scrollIntoView({block:"center", behavior:"instant"}));
    else await updates.evaluate(n => { n.scrollTop = n.scrollHeight; });
    const before = await updates.evaluate(n => n.scrollTop);
    assert.ok(before > 0);
    await evidenceLink.click();
    await button("返回").click();
    if (mobile) {
      await page.locator(".event-detail[open]").waitFor();
      assert.ok(await row.evaluate(n => n.open));
    } else {
      await page.locator("button.event-row[aria-current]").waitFor();
      assert.equal(await row.getAttribute("aria-current"),"true");
      assert.equal(await page.locator("#inbox-reader h2").innerText(), "测试更新 6");
    }
    const after = await updates.evaluate(n => n.scrollTop);
    console.log("Updates scroll", before, after);
    assert.ok(Math.abs(after - before) <= 2);
  }
  if (width === 1440 || width === 390) {
    await page.setViewportSize({width: 698, height: 640});
    await page.goto(root + "/research");
    await question.fill("比较营收");
    await question.evaluate(node => node.setSelectionRange(1, 3));
    for (const h of [640, 768, 900]) {
      for (const pair of [[699,700], [899,900], [1151,1152], [900,899]]) {
        let last;
        for (const w of pair) {
          await page.setViewportSize({width: w, height: h});
          await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
          const box = await page.locator(".composer").boundingBox();
          if (last) {
            assert.ok(Math.abs(box.y - last.y) <= 4, "composer height jump at " + w + "x" + h + ": " + last.y + " to " + box.y);
            assert.ok(Math.abs(box.x - last.x) <= 2, "composer side shift at " + w);
          }
          last = box;
          assert.deepEqual(await question.evaluate(n => [document.activeElement === n, n.value, n.selectionStart, n.selectionEnd]),
            [true, "比较营收", 1, 3]);
        }
      }
    }
    assert.equal(await page.evaluate(() => localStorage.getItem("foresightnine.web.sidebar.v1")), null);
  }
  await page.setViewportSize({width, height});
  await checkRunningTurn(page, root, width, button, snap);
  if (width === 390 || width === 1440) {
    await page.goto(root + "/settings");
    await page.locator(".tools-index").waitFor();
    await snap("settings");
    await page.goto(root + "/settings?tab=data");
    await page.locator(".provider .switch").first().waitFor();
    await snap("sources");
    if (mobile) {
      const provider = page.locator(".provider").first();
      const title = await provider.locator(".grow").first().boundingBox();
      const control = await provider.locator(".switch").boundingBox();
      assert.ok(Math.abs(title.y + title.height/2 - control.y - control.height/2) <= 1, "switch beside provider");
    }
    await checkModelPicker(page, root, snap, mobile);
    await checkAppearance(page, root, snap);
  }
  await require("./research-review.cjs").surfaces(page, root, width, snap);
  if (width === 1440) await require("./desktop-navigation.cjs").desktopNavigation(page, root, snap);
  platform.finish();
  await page.close();
  assert.deepEqual(errors, []);
  console.log({ width, home, dual });
}

async function checkModelPicker(page, root, snap, mobile) {
  await page.goto(root + "/settings?tab=model");
  const press = loc => mobile ? loc.tap() : loc.click();
  await press(page.getByRole("button",{name:"编辑",exact:true}));
  await page.getByRole("button",{name:"展开模型列表"}).waitFor();
  const model = page.getByLabel("模型名称",{exact:true});
  await model.fill("");
  await press(model);
  const list = page.getByRole("listbox");
  await list.waitFor({timeout:2500});
  assert.equal(await list.getByRole("option").count(),94);
  assert.ok(await list.getByText("94 个模型").isVisible());
  await snap("models");
  if (mobile) {
    const size = page.viewportSize();
    await page.setViewportSize({width:size.width,height:380});
    await page.waitForTimeout(250);
    const bounds = await model.boundingBox();
    const choices = await list.boundingBox();
    const body = await page.locator(".panel .body").boundingBox();
    assert.ok(bounds.y >= 0 && choices.y + 44 <= Math.min(380, body.y + body.height), "an option must fit above the keyboard");
    await snap("modelKeyboard");
    await page.setViewportSize(size);
  }
  await press(list.getByRole("option",{name:"test-094"}));
  assert.equal(await model.inputValue(),"test-094");
  await press(page.getByRole("button",{name:"展开模型列表"}));
  await list.waitFor();
  assert.equal(await list.getByRole("option").count(),94);
  assert.ok(await list.getByText("94 个模型").isVisible());
  await page.keyboard.press("Escape");
  assert.equal(await list.count(),0);
  await model.fill("07");
  assert.equal(await list.getByRole("option").count(),11);
  await model.press("ArrowDown");
  await model.press("Enter");
  assert.equal(await model.inputValue(),"test-007");
  await press(page.getByRole("button",{name:"展开推理强度列表"}));
  await press(list.getByRole("option",{name:"high"}));
  assert.equal(await page.getByLabel("推理强度（effort）").inputValue(),"high");
  await model.fill("custom-manual-id");
  assert.equal(await model.inputValue(),"custom-manual-id");
  await page.getByRole("button",{name:"取消",exact:true}).click();
  await page.getByRole("button",{name:"放弃修改",exact:true}).click();
}

async function checkAppearance(page, root, snap) {
  await page.goto(root + "/settings?tab=appearance");
  const select = label => page.getByText(label, {exact:true}).click();
  const scheme = () => page.evaluate(() => getComputedStyle(document.documentElement).colorScheme);
  await select("深色");
  await select("紧凑");
  await page.reload();
  await page.getByText("浅色", {exact:true}).waitFor();
  assert.equal(await scheme(), "dark");
  assert.equal(await page.locator("html").getAttribute("data-density"), "compact");
  await snap("darkSettings");
  await page.emulateMedia({colorScheme:"dark"});
  await select("浅色");
  assert.equal(await scheme(), "light");
  await select("舒适");
  await select("跟随系统");
  assert.equal(await scheme(), "dark");
  await page.emulateMedia({colorScheme:"light"});
  assert.equal(await scheme(), "light");
}

// Exercise an active first question separately from the completed report fixture.
async function checkRunningTurn(page, root, width, button, snap) {
  const started = new Date(Date.now() - 50000).toISOString();
  const questionText = "最近有什么财经新闻";
  const activity = "央行政策与通胀是本周财经核心话题，检索美联储及主要央行公开资料。";
  const topic = "/v2/research/topics/news";
  const operation = {operation_id:"op_news", status:"running", created_at:started, updated_at:started, source_refs:[]};
  await page.route("**/v2/research/topics/news**", async route => {
    const key = new URL(route.request().url()).pathname.slice(topic.length);
    const json = data => route.fulfill({json:data});
    if (!key) return json({topic_id:"news", title:"最新财经新闻动态", created_at:started, updated_at:started,
      request:{question:questionText,source_ids:[]}, versions:[{version_id:"news-v1",created_at:started,
        created_by:"user",review:"draft",content:{},source_ids:[]}]});
    if (key === "/runs") return json([{operation}]);
    if (key.endsWith("/events")) return route.fulfill({status:405,json:{}});
    if (key.endsWith("/progress")) return json({operation_id:operation.operation_id,operation_status:"running",
      turn:{turn_id:"turn_news",index:1,question:questionText}, logical_status:"running",current_operation_id:operation.operation_id,
      usage:{model_calls:1,search_calls:1,total_tokens:700}, instructions:[], started_at:started,updated_at:started,
      current:{kind:"tool", name:"news_search", rationale:activity}, events:[],event_count:0,version_id:null});
    if (key.endsWith("/sources")) return json([]);
    return route.fallback();
  });
  await page.goto(root + "/research/news");
  const progress = page.locator(".live-head");
  await progress.waitFor();
  await page.getByText(activity, {exact:true}).first().waitFor();
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(300);
  await snap("running");
  assert.equal(await page.locator(".large-title").count(), 0);
  assert.equal(await page.locator(".toolbar .tb-title").getAttribute("aria-hidden"), "false");
  assert.equal(await page.locator(".toolbar h1").innerText(), "最新财经新闻动态");
  assert.equal(await page.locator(".ask").innerText(), questionText);
  assert.equal(await page.locator(".live-turn-title").innerText(), "正在查找资料");
  assert.ok(await progress.locator(".live-turn-time").evaluate(node =>
    node.offsetHeight <= Math.ceil(parseFloat(getComputedStyle(node).lineHeight)) &&
    node.scrollWidth <= node.clientWidth + 1), "elapsed time fits on one line");
  const sun = progress.locator(".research-sun");
  const reflections = () => sun.evaluate(node => node.getAnimations({subtree:true}).map(animation => ({
    target: animation.effect.target.localName, delay: animation.effect.getTiming().delay,
  })));
  await page.emulateMedia({reducedMotion:"no-preference"});
  const waves = await reflections();
  assert.equal(waves.length, 6);
  assert.ok(waves.every(wave => wave.target === "rect"), "only the reflections should move");
  assert.equal(new Set(waves.map(wave => wave.delay)).size, waves.length);
  await page.emulateMedia({reducedMotion:"reduce"});
  assert.deepEqual(await reflections(), []);
  await page.emulateMedia({reducedMotion:null});
  console.log(width, "activity", await page.locator(".live-now-text").boundingBox(), "actions", await page.locator(".composer button").count());
  assert.equal(await page.locator(".v3a-wrap").count(), 0, "a general question has no call-audit prompt");
  assert.equal(await page.locator(".composer button").count(), 1);
  assert.equal(await button("发送").count(), 0);
  const stopBefore = await button("停止研究").boundingBox();
  await button("停止研究").waitFor();
  assert.ok((await progress.boundingBox()).height >= 44);
  const message = await page.locator(".turn-first .ask").boundingBox();
  // The live card defines the content edge. Its controls sit inside the card padding.
  const step = await page.locator(".answer.live-turn").boundingBox();
  const controls = await page.locator(".live-turn .run-controls").boundingBox();
  assert.ok(controls.x >= step.x && controls.x + controls.width <= step.x + step.width + 1);
  const gap = step.y - message.y - message.height;
  assert.ok(gap >= 22 && gap <= 26, "compact spacing between question and progress");
  assert.ok(Math.abs(message.x + message.width - step.x - step.width) <= 1, "right-aligned user bubble");
  assert.ok(await page.locator(".turn-first .ask").evaluate(node =>
    getComputedStyle(node).backgroundColor !== "rgba(0, 0, 0, 0)" && getComputedStyle(node).fontWeight === "400"));
  assert.ok(await page.locator(".live-now-text").evaluate(node => node.scrollHeight <= node.clientHeight + 1), "short progress must be readable");
  await progress.click();
  await page.locator("[data-panel]").waitFor();
  await snap("steps");
  await button("关闭").first().click();
  await page.locator("[data-panel]").waitFor({state:"detached"});
  const extra = page.getByRole("textbox", {name:"追问"});
  await extra.fill("重点核对时间和原文");
  await button("发送").waitFor();
  await button("停止研究").waitFor();
  assert.deepEqual(await button("停止研究").boundingBox(), stopBefore);
  assert.ok(await button("发送").isEnabled());
  await snap("instruction");
  await button("更多操作").click();
  await page.getByRole("menuitem", {name:"资料与核验"}).click();
  await button("电话会核验").click();
  await page.locator("[data-panel] .v3a-wrap").waitFor();
  assert.equal(await page.locator(".v3a-wrap button:disabled").count(),0);
  await button("关闭").first().click();
  await page.locator("[data-panel]").waitFor({state:"detached"});
  assert.equal(await extra.inputValue(), "重点核对时间和原文");
  await extra.fill("");
  assert.equal(await button("发送").count(), 0);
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
    for (const [width, height] of sizes) {
      if (process.env.MAIN_WIDTHS && !process.env.MAIN_WIDTHS.split(",").includes(String(width))) continue;
      if (process.env.SURFACE_WIDTHS && !process.env.SURFACE_WIDTHS.split(",").includes(String(width))) continue;
      await check(browser, root, session, width, height);
    }
  } finally {
    await browser.close();
    server.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
