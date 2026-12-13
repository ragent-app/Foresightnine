const assert = require("node:assert/strict");

// Use the normal saved-topic endpoint so route selection, focus and the composer
// all run exactly as they do for a real, interrupted research turn.
async function surfaces(page, root, width, snap) {
  const topic = "/research/topic_northwind_growth";
  const favicon = await page.evaluate(() => {
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 32;
    const ctx = canvas.getContext("2d");
    ctx.fillStyle = "#253f75";
    ctx.fillRect(0,0,32,32);
    ctx.fillStyle = "white";
    ctx.font = "bold 24px sans-serif";
    ctx.fillText("N",7,24);
    return canvas.toDataURL().split(",")[1];
  });
  await page.route("**/v2/research/favicons/news.example.test", route => route.fulfill({
    contentType:"image/png",body:Buffer.from(favicon,"base64")
  }));
  await page.route("**/v2/research/favicons/filing.example.test", route => route.fulfill({status:404}));
  await page.route("**/v2/research/topics/topic_northwind_growth", async route => {
    const { seed, S1_ID } = await import("./mock-api/fixtures.mjs");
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
      reconciliation:{version:1,rows:[{row_id:"r1",title:{zh:"收盘价"},status:"differs", badge:"differs_material",
        independent_source_count:2,reference:{value:"118.6",source_class:"news"},difference:{abs:"0.8",between:["test","test2"],unit:null},cells:[
          {fact_id:"test",is_reference:true,display_value:"118.60 USD",source_class:"news",host:"news.example.test",
            published_at:"2026-12-11T00:00:00+00:00",quotation_excerpt:"示例报道给出的收盘价为 118.60 美元。"},
          {fact_id:"test2",source_id:S1_ID,display_value:"119.40 USD",source_class:"filing",host:"filing.example.test",as_of:"2026-12-10"}]}]},
      coverage_map:{version:1, run:{status:"incomplete"}, research_clock:{utc_date:"2026-12-13"}, documents:[],
        rows:["行情价格","财务报表","新闻与网页"].map((zh,i)=>({
          category:["market_prices","filings","news_web"][i], label:{zh}, status:"obtained",status_label:{zh:"已取得"},
          data_as_of:["2026-12-12","2026-09-30","2026-12-13"][i], days_behind_clock:[1,74,0][i], is_stale:false, sources_obtained:1,not_established:[],
        }))},
      counter_evidence:{attempts:[{scope:"external",hypothesis:"通胀数据是否发生变化"},{scope:"external",hypothesis:"最新利率决议"}]},
    });
    Object.assign(content, {turns:[turn],claims:[],facts:[],calculations:[],charts:[]});
    await route.fulfill({json:model});
  });
  await timeoutReview(page, root + topic, width, snap);
  await page.goto(root + topic);
  await page.locator(".ev-coverage summary").waitFor();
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
  assert.equal(await turn.locator(".parts").count(),0);
  assert.ok(await outcome.getByText("模型服务出错，回答生成中断。").isVisible());
  const coverage = turn.locator(".ev-coverage summary");
  const list = turn.locator(".ev-asof");
  assert.ok(await list.isHidden());
  assert.ok(await turn.locator(".ev-count").isHidden());
  await press(checks);
  assert.equal(await checks.getAttribute("aria-expanded"),"false");
  await press(checks);
  await press(turn.getByText("暂未发现反证"));
  assert.ok(await turn.getByText("最新利率决议").isVisible());
  await press(turn.getByText("暂未发现反证"));
  await press(turn.getByLabel("核对说明"));
  assert.ok(await turn.getByText(/只对照已记录/).isVisible());
  assert.ok(await turn.getByText(/2 个独立来源 · 差异较大/).isVisible());
  await press(turn.getByLabel("核对说明"));
  assert.ok(await turn.getByText(/2 个独立来源 · 差异较大/).isHidden());
  await press(coverage);
  assert.ok(await list.isVisible());
  assert.ok(await turn.getByText("早 74 天").isVisible());
  assert.ok(await turn.getByText("研究日 2026-12-13").isVisible());
  const dates = await turn.locator(".ev-asof time").evaluateAll(els => els.map(el => el.getBoundingClientRect().right));
  assert.equal(dates.length,3);
  if (width < 600) assert.ok(Math.abs(dates[0]-dates[1])<1);
  else assert.ok(dates[0] < dates[1] && dates[1] < dates[2]);
  await page.waitForTimeout(220);
  assert.ok(await list.evaluate(el => el.getBoundingClientRect().bottom <= document.querySelector(".dock").getBoundingClientRect().top), "date list should clear the composer");
  await snap("coverage-dates");
  await press(coverage);
  assert.ok(await list.isHidden());
  const source = turn.locator(".ev-source").first();
  await source.scrollIntoViewIfNeeded();
  await source.locator("img.site-icon").waitFor();
  await turn.locator(".ev-source").nth(1).locator(".site-initial").waitFor();
  const origin = turn.locator(".ev-origin");
  assert.equal(await origin.count(),0);
  assert.equal(await source.locator("time").innerText(),"2026-12-11");
  assert.ok(!/example.test|T00:00/.test(await source.innerText()));
  const centerChecks = async () => {
    await checks.evaluate(el => el.closest(".review-section").scrollIntoView({block:"start",behavior:"instant"}));
    await page.waitForTimeout(250);
  };
  await centerChecks();
  await page.waitForTimeout(250);
  const values = turn.locator(".ev-comparison b");
  const layout = await values.evaluateAll(els => els.map(el => {
    const rect = el.getBoundingClientRect();
    const unit = el.querySelector("span").getBoundingClientRect();
    return {x:rect.right,y:rect.y,oneLine:unit.bottom<=rect.bottom+1 && unit.right<=rect.right+1 && rect.height<=parseFloat(getComputedStyle(el).lineHeight)+1};
  }));
  assert.ok(layout.every(el => el.oneLine),JSON.stringify(layout));
  assert.equal(layout.length,2,"the reference price is only shown once");
  if(width>=900) assert.equal(layout[0].y,layout[1].y,"compare values on a shared baseline");
  else assert.equal(layout[0].x,layout[1].x,"align source amounts on mobile");
  assert.equal(await turn.locator(".ev-metric .ev-title").innerText(),"收盘价相差 0.80 美元");
  assert.ok(await source.getByText(/发布于/).isVisible());
  for (const selector of [".ev-when",".ev-identity"]) {
    assert.ok(await turn.locator(selector).evaluateAll(els => els.every(el =>
      el.getBoundingClientRect().height <= Math.max(24, parseFloat(getComputedStyle(el).lineHeight)) + 1
    )),selector + " should fit a single line");
  }
  assert.ok(await turn.locator(".ev-source").last().getByText(/截至/).isVisible());
  assert.ok((await source.boundingBox()).y < (await coverage.boundingBox()).y);
  assert.ok(await turn.locator(".ev-table").evaluate(el => el.scrollWidth <= el.clientWidth + 1));
  const overview = await turn.locator(".ev-views").evaluate(el => ({
    height: el.offsetHeight,
    textLength: el.innerText.replace(/\s/g,"").length,
    links: [...el.querySelectorAll(".ev-checks > details > summary")].map(node => ({
      top:node.getBoundingClientRect().top, height:node.getBoundingClientRect().height,
    })),
  }));
  assert.equal(overview.links.length,2);
  assert.equal(overview.links[0].top,overview.links[1].top);
  assert.ok(overview.links.every(link => link.height >= 44 && link.height <= 52));
  console.log("Default comparison",width,overview);
  await snap("expanded-checks");
  await press(source);
  assert.ok(await origin.getByText("news.example.test").isVisible());
  assert.ok(await origin.getByText(/示例报道给出的收盘价/).isVisible());
  assert.equal(await origin.locator("a").count(),0,"a hostname alone is not the source URL");
  assert.ok(await origin.getByText("00:00:00 UTC").isVisible());
  await centerChecks();
  await snap("source-detail");
  const filing = turn.locator(".ev-source").nth(1);
  await press(filing);
  assert.equal(await source.getAttribute("aria-expanded"),"false");
  assert.equal(await origin.count(),1);
  assert.equal(await origin.locator("blockquote").count(),0);
  await press(origin.getByRole("button",{name:"查看原文"}));
  await page.locator(".reader-text").waitFor();
  await press(page.locator(".panel").getByRole("button",{name:"关闭",exact:true}));
  await page.locator(".panel").waitFor({state:"hidden"});
  await press(filing);
  await press(turn.getByRole("button",{name:"本轮记录"}));
  const panel = page.locator(".panel");
  await panel.getByRole("tab",{name:"过程"}).waitFor();
  if (width < 600) {
    const close = await panel.locator("header .close").boundingBox();
    const title = await panel.locator("header h2").boundingBox();
    assert.ok(close.width >= 44 && close.height >= 44 && close.x < title.x);
    assert.ok(Math.abs(title.x + title.width / 2 - width / 2) < 1);
  }
  await page.waitForTimeout(320);
  for (const tab of ["结论","数字","资料","过程"]) {
    const button = panel.getByRole("tab",{name:tab,exact:true});
    await press(button);
    assert.equal(await button.getAttribute("aria-selected"),"true");
    if (tab==="资料") await snap("sources-log");
  }
  await panel.locator(".pt-list").waitFor();
  await page.waitForTimeout(280);
  const usage = panel.locator(".turn-usage");
  assert.equal(await usage.locator(".usage-facts").isVisible(), false);
  assert.doesNotMatch(await panel.locator(".pt-list").innerText(),/输出 Token|条序列/);
  await snap("steps-overview");
  await press(usage.locator("summary"));
  await usage.locator(".usage-facts").waitFor();
  await page.waitForTimeout(250);
  assert.match(await usage.innerText(),/输出 Token/);
  await snap("process");
  await press(usage.locator("summary"));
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

// Saved news-only run with recorded numbers, no answer and unrequested categories.
async function timeoutReview(page, url, width, snap) {
  const endpoint = "**/v2/research/topics/topic_northwind_growth";
  const { seed } = await import("./mock-api/fixtures.mjs");
  const model = seed(new Date()).topics.find(t => t.topic_id === "topic_northwind_growth");
  model.title = "最新财经新闻动态";
  model.request.as_of = null;
  const content = model.versions.at(-1).content;
  const turn = content.turns.at(-1);
  const question = "最近有什么财经新闻";
  const facts = Array.from({length:14}, (_,i) => ({
    ...content.facts[0], fact_id:"n"+i, turn_id:turn.turn_id, label:"示例记录 "+(i+1),
  }));
  const rows = ["market prices","financial statements","filings and official documents"].map(category => ({
    category, status:"not_attempted",status_label:{zh:"未尝试"},
    not_established:[`No ${category} were requested in this run; nothing is established for this category.`],
  }));
  rows.push({category:"news_web",label:{zh:"新闻与网页"},status:"obtained",status_label:{zh:"已取得"},
    data_as_of:"2026-12-13",sources_obtained:1,not_established:[]});
  Object.assign(turn, {
    question, status:"partial", reason:"provider_timeout", lifecycle_status:"completed",
    report:null, draft_report:null, claim_ids:[],fact_ids:facts.map(f=>f.fact_id), calculation_ids:[], chart_ids:[],table_ids:[],
    question_parts:[{id:"result",question,status:"unresolved",reason:"A grounded answer requires independent semantic review.", references:[]}],
    gaps:[{code:"provider_timeout",message:"The model request timed out before completing a response."}],
    counter_evidence:null, reconciliation:null, coverage_map:{rows, research_clock:{utc_date:"2026-12-13"}, documents:[1,2,3].map(i => ({
      source_id:"news"+i,title:"财经报道 "+i,origin:"data_provider",retrieval_method:"web_html",permissions:{display:true,export:true},
    }))},
    attributions:[{id:"gdelt",text:"Source: The GDELT Project (https://www.gdeltproject.org/)",url:"https://www.gdeltproject.org/"}],
  });
  Object.assign(content,{turns:[turn],facts,claims:[],calculations:[],charts:[],tables:[]});
  const serve = route => route.fulfill({json:model});
  await page.route(endpoint, serve);
  await page.goto(url);
  const answer = page.locator(".turn").last();
  await answer.getByText("模型超时，未生成结论").waitFor();
  const press = node => width < 600 ? node.tap() : node.click();
  const link = answer.getByRole("link",{name:"The GDELT Project"});
  assert.equal(await link.getAttribute("href"),"https://www.gdeltproject.org/");
  assert.doesNotMatch(await answer.innerText(), /14 个数字|尚未通过独立核验|未尝试|Source:|https:|类有缺口|研究部分完成/);
  const coverage = answer.locator(".ev-coverage");
  assert.equal(await coverage.evaluate(el => el.open),false);
  await page.waitForTimeout(450);
  await snap("news-timeout");
  await press(coverage.locator(":scope > summary"));
  await coverage.getByText("新闻与网页").waitFor();
  assert.equal(await coverage.locator(".ev-asof li").count(),1);
  await press(coverage.getByText("3 份原始资料"));
  await coverage.getByText("财经报道 3").waitFor();
  await snap("news-coverage");
  await press(answer.getByRole("button",{name:"查看数字"}));
  const panel = page.locator(".panel");
  await panel.getByText("数字 · 14").waitFor();
  await press(panel.getByRole("button",{name:"关闭",exact:true}));
  await panel.waitFor({state:"hidden"});
  await press(answer.getByRole("button",{name:"重新编辑问题"}));
  const composer = page.getByLabel("追问",{exact:true});
  assert.equal(await composer.inputValue(),question);
  await composer.fill("");
  await page.unroute(endpoint,serve);
  console.log(width,"timeout, attribution, requested coverage, 14 saved facts and original question passed");
}
