const assert = require("node:assert/strict");

// Use the normal saved-topic endpoint so route selection, focus and the composer
// all run exactly as they do for a real, interrupted research turn.
async function surfaces(page, root, width, snap) {
  const topic = "/research/topic_northwind_growth";
  await page.route("**/v2/research/topics/topic_northwind_growth", async route => {
    const { seed } = await import("./mock-api/fixtures.mjs");
    const model = seed(new Date()).topics.find(t => t.topic_id === "topic_northwind_growth");
    model.request.as_of = "2026-12-13T04:00:00Z";
    model.title = "最新财经新闻动态";
    model.request.question = "最新财经新闻动态";
    const content = model.versions.at(-1).content;
    const turn = content.turns.at(-1);
    Object.assign(turn, {
      question:"继续研究", status:"partial", reason:"provider_error", lifecycle_status:"completed",
      report:null, draft_report:null, claim_ids:[], fact_ids:[], calculation_ids:[], chart_ids:[],
      question_parts:[{id:"result", question:"继续研究", status:"unresolved",
        reason:"A grounded answer requires independent semantic review.", references:[]}],
      gaps:[{code:"provider_error", message:"Provider stream returned an error."}],
      reconciliation:{version:1,rows:[{row_id:"r1",title:{zh:"收盘价"},status:"consistent",
        independent_source_count:2,reference:{value:"118.60 USD"},cells:[
          {fact_id:"test",display_value:"118.60 USD",source_class:"other",host:"example.test"}]}]},
      coverage_map:{version:1, run:{status:"incomplete"}, research_clock:{utc_date:"2026-12-13"}, documents:[],
        rows:["行情价格","新闻与网页"].map((zh,i)=>({
          category:i ? "news_web" : "market_prices", label:{zh}, status:"obtained",status_label:{zh:"已取得"},
          data_as_of:"2026-12-" + (11+i), days_behind_clock:2-i, is_stale:false, sources_obtained:1,not_established:[],
        }))},
      counter_evidence:{attempts:[{scope:"external",hypothesis:"通胀数据是否发生变化"},{scope:"external",hypothesis:"最新利率决议"}]},
    });
    Object.assign(content, {turns:[turn],claims:[],facts:[],calculations:[],charts:[]});
    await route.fulfill({json:model});
  });
  await page.goto(root + topic);
  await page.locator(".ev-asof").waitFor();
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(500);
  assert.equal(new URL(page.url()).pathname,topic);
  assert.ok(await page.title());
  assert.equal(await page.locator("vite-error-overlay").count(),0);
  await snap("interrupted");
  const turn = page.locator(".turn").last();
  const outcome = turn.getByRole("region", {name:"本轮结果"});
  const action = outcome.getByRole("button", {name:"重新编辑问题"});
  const checks = turn.getByRole("button", {name:"核查",exact:true});
  const press = async node => {
    await node.evaluate(el => el.scrollIntoView({block:"center",behavior:"instant"}));
    await (width < 600 ? node.tap() : node.click());
  };
  assert.ok(await outcome.getByText("研究未完成").isVisible());
  assert.equal(await turn.getByText("部分完成").count(),0);
  assert.ok((await action.boundingBox()).y < (await checks.boundingBox()).y);
  assert.equal(await turn.locator(".parts").evaluate(el => getComputedStyle(el).backgroundColor),"rgba(0, 0, 0, 0)");
  const dates = await turn.locator(".ev-asof time").evaluateAll(els => els.map(el => el.getBoundingClientRect().right));
  assert.equal(dates.length,2);
  assert.ok(Math.abs(dates[0]-dates[1])<1);
  await press(checks);
  assert.equal(await checks.getAttribute("aria-expanded"),"false");
  await press(checks);
  await press(turn.getByText("查看搜索了什么"));
  assert.ok(await turn.getByText("最新利率决议").isVisible());
  await press(turn.getByText("口径核对与取证覆盖"));
  await turn.locator(".ev-table").waitFor();
  assert.ok(await turn.getByText("取证覆盖与缺口").isVisible());
  await turn.locator(".ev-table").evaluate(el => el.scrollIntoView({block:"center",behavior:"instant"}));
  await page.waitForTimeout(250);
  const reference = turn.locator(".ev-reference b");
  assert.ok(await reference.evaluate(el => {
    const value = document.createRange();
    value.selectNodeContents(el);
    return value.getClientRects().length === 1 && el.scrollWidth <= el.clientWidth;
  }), "price and currency must fit on a single line");
  assert.ok(await turn.locator(".ev-table").evaluate(el => el.scrollWidth <= el.clientWidth + 1));
  await snap("expanded-checks");
  await press(turn.getByRole("button",{name:"本轮记录"}));
  const panel = page.locator(".panel");
  await panel.getByRole("tab",{name:"过程"}).waitFor();
  await page.waitForTimeout(320);
  for (const tab of ["结论","数字","资料","过程"]) {
    const button = panel.getByRole("tab",{name:tab,exact:true});
    await press(button);
    assert.equal(await button.getAttribute("aria-selected"),"true");
    if (tab==="资料") await snap("sources-log");
  }
  await panel.locator(".pt-list").waitFor();
  await page.waitForTimeout(280);
  await snap("process");
  const rows = panel.locator(".pt-row");
  const steps = await rows.count();
  if (width < 600) {
    const earlier = panel.getByRole("button",{name:/展开前/});
    assert.ok((await earlier.boundingBox()).height >= 44);
    await press(earlier);
    assert.ok(await rows.count() > steps);
  } else assert.ok(steps > 4);
  await press(panel.getByRole("button",{name:"关闭",exact:true}));
  await panel.waitFor({state:"hidden"});
  const input = page.getByLabel("追问",{exact:true});
  await input.fill("我的草稿");
  await press(action);
  await page.waitForFunction(() => document.activeElement?.tagName === "TEXTAREA");
  assert.equal(await input.inputValue(),"我的草稿\n继续研究");
  console.log(width,"partial result, coverage, record tabs and draft focus passed");
}
module.exports={surfaces};
