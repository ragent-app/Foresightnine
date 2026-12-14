// Secondary screens must be exercised with the same built client and fixtures as the workspace.
const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");

// Use real browser touch dispatch. Emulated mouse drags alone miss the
// compatibility click Chromium issues back at the original contact point.
async function checkTouchTabs(page, nav, settle) {
  const client = await page.context().newCDPSession(page);
  const first = await nav.locator("a").first().boundingBox();
  const finger = (type, i, dy = 0) => client.send("Input.dispatchTouchEvent", {
    type, touchPoints:i == null ? [] : [{
      x:first.x + first.width * (.5 + i), y:first.y + first.height / 2 + dy,
    }],
  });
  // CDP can acknowledge touchMove before Chromium delivers the pointer event.
  const preview = index => page.waitForFunction(expected => {
    const lens = document.querySelector(".bottom-nav .tab-lens").getBoundingClientRect();
    return Math.abs(lens.x + lens.width / 2 - expected) < 1;
  }, first.x + first.width * (.5 + index), {timeout:1000});
  const history = () => page.evaluate(() => window.history.length);
  const before = await history();
  // Start on either side of the selected icon. The lens must travel by the
  // finger's delta even before drag recognition and when reversing direction.
  for (const grab of [-24, 24]) {
    await finger("touchStart",grab / first.width);
    for (const dx of [2, 5, 7, 9, 16, 10, 4]) {
      await finger("touchMove",(grab + dx) / first.width);
      await preview(dx / first.width);
    }
    await finger("touchCancel");
    await settleRoute("/research");
    assert.equal(await history(), before);
  }
  // Pass both sides of the same centre, then pause off-centre above the bar.
  // Only releasing the finger should align the lens and change the route.
  await finger("touchStart",0);
  for (const offset of [.4, .84, 1.16, 1.84]) {
    await finger("touchMove",offset,-20 * offset);
    await preview(offset);
  }
  await page.waitForTimeout(350);
  await preview(1.84);
  assert.equal(new URL(page.url()).pathname, "/research");
  await finger("touchEnd");
  await settleRoute("/compare");
  assert.equal(await history(), before + 1);
  // Slight motion on a tap can generate both pointerup and a native click.
  await finger("touchStart",1);
  await finger("touchMove",1.14);
  await finger("touchEnd");
  await settleRoute("/inbox");
  assert.equal(await history(), before + 2);
  // Cross a boundary with a short stroke: the original link and the
  // release target differ even though the OS can still classify it as a tap.
  await finger("touchStart",1.43);
  await finger("touchMove",1.58);
  await finger("touchEnd");
  await settleRoute("/compare");
  assert.equal(await history(), before + 3);
  await finger("touchStart",2);
  await finger("touchMove",.12);
  await preview(.12);
  await finger("touchCancel");
  await settleRoute("/compare");
  assert.equal(await history(), before + 3);
  await finger("touchStart",2);
  await finger("touchMove",0,-115);
  await finger("touchEnd");
  await settleRoute("/compare");
  await nav.locator('a[href="/research"]').press("Enter");
  await settleRoute("/research");
  // The glass extends into the padding outside the link rectangles.
  await finger("touchStart",3,first.height / 2 + 2);
  await finger("touchEnd");
  await settleRoute("/portfolio");
  await page.locator(".position-list button").tap();
  await nav.locator('a[href="/research"]').tap();
  await page.getByText("放弃未保存的修改？", { exact:true }).waitFor();
  await settleRoute("/portfolio");
  await page.keyboard.press("Escape");
  await page.locator(".hold-toolbar button").first().tap();
  await nav.locator('a[href="/research"]').tap();
  await settleRoute("/research");
  await client.detach();

  async function settleRoute(path) {
    await page.waitForURL("**" + path);
    await nav.locator(`a[aria-current][href="${path}"]`).waitFor();
    await settle();
    assert.equal(await nav.locator("a[aria-current]").getAttribute("href"), path);
  }
}

// Stop the lens across one glyph and check the rendered image, including
// both curved edges over a striped backdrop with and without displacement.
async function checkRefraction(nav, output, width) {
  const shot = async path => (await nav.screenshot({path, scale:"css"})).toString("base64");
  const split = await shot(output ? path.join(output,"tab-split" + width + ".png") : undefined);
  const lens = nav.locator(".tab-lens");
  let glass, flat;
  try {
    await nav.evaluate(el => el.style.backgroundImage =
      "repeating-linear-gradient(90deg, #c7c7ca, #c7c7ca 3px, white 3px, white 9px)");
    glass = await shot();
    await lens.evaluate(el => el.style.backdropFilter = "blur(1px)");
    flat = await shot();
  } finally {
    await nav.evaluate(el => el.style.removeProperty("background-image"));
    await lens.evaluate(el => el.style.removeProperty("backdrop-filter"));
  }
  const counts = await nav.evaluate(async (bar, shots) => {
    const canvas = document.createElement("canvas");
    const ctx = canvas.getContext("2d");
    const [ink, bent, straight] = await Promise.all(shots.map(async src => {
      const img = new Image();
      img.src = "data:image/png;base64," + src;
      await img.decode();
      canvas.width = img.width;
      canvas.height = img.height;
      ctx.drawImage(img,0,0);
      return ctx.getImageData(0,0,img.width,img.height).data;
    }));
    const node = bar.querySelector(".tab-lens");
    const rect = node.getBoundingClientRect();
    const origin = bar.getBoundingClientRect();
    const cx = rect.left - origin.left + rect.width/2;
    const cy = rect.top - origin.top + rect.height/2;
    const rx = node.offsetHeight * Number(bar.style.getPropertyValue("--lens-width")) / 2;
    const ry = rect.height/2;
    const firstTabEnd = bar.querySelector("a").offsetWidth + 8;
    const dark = matchMedia("(prefers-color-scheme:dark)").matches;
    let inside = 0, outside = 0, leaks = 0, left = 0, right = 0;
    for (let y = 12; y < 38; y++) for (let x = 0; x < canvas.width; x++) {
      const i = (y * canvas.width + x) * 4;
      const dx = Math.max(0, Math.abs(x+.5-cx) - rect.width/2 + rx);
      const radius = Math.hypot(dx/rx, (y+.5-cy)/ry);
      if (radius > .7 && radius < 1 && Math.abs(bent[i]-straight[i]) > 4) {
        if (x < cx) left++;
        else right++;
      }
      const r = ink[i], g = ink[i+1], b = ink[i+2];
      const amber = r-b > 90 && g-b > 65;
      if (radius > 1.06 && amber) leaks++;
      if (x >= firstTabEnd) continue;
      if (radius < .98 && amber) inside++;
      if (radius > 1.02 && Math.abs(r-b) < 15 && (dark ? r > 180 : r < 75)) outside++;
    }
    return {inside,outside,leaks,left,right};
  }, [split,glass,flat]);
  assert.ok(counts.inside > 4 && counts.outside > 4 && !counts.leaks, JSON.stringify(counts));
  assert.ok(counts.left > 4 && counts.right > 4, JSON.stringify(counts));
}

async function surfaces(page, root, width, snap, output) {
  const tap = locator => width < 600 ? locator.tap() : locator.click();
  const by = (role, name) => page.getByRole(role, {name,exact:true});
  const go = async url => {
    await page.goto(root + url);
    await page.locator("main").waitFor();
    await page.evaluate(() => document.fonts.ready);
  };
  const report = [];
  async function capture(name) {
    await page.waitForTimeout(320);
    const result = await page.evaluate(() => {
      const region = document.querySelector(".panel") || document.querySelector("main");
      const elements = [...region.querySelectorAll("button,input,textarea,select,summary,h1,h2,h3,p,label,.seg,.model-identity b,.switch span,.gtitle,.item,.meta,.note,.help,.prow,.value,.title")];
      return elements.filter(el => el.getClientRects().length && !el.matches(".sr-only,[type=hidden]")).map(el => {
        const css = getComputedStyle(el), box = el.getBoundingClientRect();
        const kind = el.matches(".field input:not([type=checkbox],[type=radio],[type=file])") ? "input"
          : el.matches(":is(.model-group .field,.protocol-row) > label") ? "rowLabel"
          : el.matches(".field > label:not(.check-row)") ? "label"
          : el.matches(".switch span") ? "track"
          : el.matches(".model-identity b") ? "identity"
          : el.matches(".gtitle") ? "section"
          : el.matches("summary") ? "summary" : "";
        return {kind, listStyle:css.listStyleType, tag:el.localName, classes:el.className, font:parseFloat(css.fontSize), weight:css.fontWeight,
          line:css.lineHeight, w:Math.round(box.width), h:Math.round(box.height), overflow:el.scrollWidth-el.clientWidth,
          radius:css.borderRadius, color:css.color, background:css.backgroundColor};
      });
    });
    const mac = width >= 900;
    let checks = 0;
    for (const el of result) {
      const expectations = {
        input:{font:mac?15:17, h:mac?36:52, radius:mac?"9px":"14px"},
        rowLabel:{font:mac?15:17, weight:"400", line:mac?"20px":"22px"},
        label:{font:mac?15:17, weight:"600", line:mac?"20px":"22px"},
        section:{font:17, weight:mac?"700":"600"},
        track:{w:64,h:28},
        identity:{font:mac?17:22, weight:"700"},
        summary:{listStyle:"none"},
      };
      for (const [property,expected] of Object.entries(expectations[el.kind] || {})) {
        assert.equal(el[property], expected, [width,name,el.kind,el.classes,property,el[property]].join(" "));
        checks++;
      }
      if (el.kind === "summary") {
        assert.ok(el.h >= 44, name + " disclosure hit target");
        checks++;
      }
    }
    for (const el of result) {
      if (!["input","textarea","select"].includes(el.tag)) {
        assert.ok(el.overflow <= 2, [width,name,el.tag,el.classes,el.overflow].join(" "));
      }
    }
    report.push({name, width, checks, elements:result});
    console.log(width, name, result.length);
    if (output) fs.writeFileSync(path.join(output,"surfaces-"+width+".json"),JSON.stringify(report,null,2));
    await snap(name);
  }
  await go("/research");
  await require("./topic-menu.cjs")(page, width, snap);
  if (width < 900) {
    const nav = page.locator(".bottom-nav");
    for (const dest of ["inbox","compare","portfolio","research"]) {
      const link = nav.locator('a[href="/' + dest + '"]');
      await tap(link);
      await page.waitForFunction(path => document.querySelector(".bottom-nav [aria-current]")?.pathname === path, "/" + dest);
      await page.waitForFunction(() => {
        const selected = document.querySelector(".bottom-nav [aria-current]").getBoundingClientRect();
        const lens = document.querySelector(".tab-lens").getBoundingClientRect();
        return Math.abs(lens.x - selected.x + 4) < .1 && Math.abs(lens.width - selected.width - 8) < .1;
      });
      const tabs = await nav.evaluate(node => {
        const context = document.createElement("canvas").getContext("2d");
        context.fillStyle = getComputedStyle(node).getPropertyValue("--amber").trim();
        context.fillRect(0,0,1,1);
        const brand = "rgb(" + Array.from(context.getImageData(0,0,1,1).data.slice(0,3)).join(", ") + ")";
        const neutral = node.querySelectorAll(":scope > .tab-symbols svg");
        const amber = node.querySelectorAll(".tab-lens .tab-symbols svg");
        return [...node.querySelectorAll("a")].map((a,i) => {
          const svg = getComputedStyle(neutral[i]);
          const label = getComputedStyle(a.querySelector(".destination-label"));
          return {selected:a.hasAttribute("aria-current"), brand, label:label.color, size:label.fontSize,
            fill:svg.fill, tinted:getComputedStyle(amber[i]).fill, stroke:svg.stroke, height:a.clientHeight};
        });
      });
      assert.equal(tabs.filter(t => t.selected).length,1);
      for (const tab of tabs) {
        assert.equal(tab.size,"10px");
        assert.equal(tab.fill,tab.label);
        assert.equal(tab.tinted,tab.brand);
        assert.equal(tab.stroke,"none");
        assert.ok(tab.height >= 44);
      }
      if (output) await nav.screenshot({path:path.join(output,"tab-" + dest + width + ".png")});
    }
    const lens = nav.locator(".tab-lens");
    const start = await lens.boundingBox();
    const middle = start.y + start.height / 2;
    const center = start.x + start.width / 2;
    const pitch = start.width - 8;
    const settle = () => page.waitForFunction(() => {
      const bar = document.querySelector(".bottom-nav");
      const active = bar?.querySelector("[aria-current]")?.getBoundingClientRect();
      const rect = bar?.querySelector(".tab-lens")?.getBoundingClientRect();
      return active && Math.abs(active.x - rect.x - 4) < .1 && Math.abs(active.width + 8 - rect.width) < .1;
    });
    if (width < 600) await checkTouchTabs(page,nav,settle);
    await page.mouse.move(center,middle);
    await page.mouse.down();
    await page.waitForFunction(() => document.querySelector(".tab-lens").getBoundingClientRect().height > 55);
    if (output) await snap("press");
    await page.mouse.move(center + pitch * .5175, middle, {steps:6});
    await page.waitForTimeout(520);
    await checkRefraction(nav, output, width);
    await page.mouse.move(center + pitch * 1.5, middle, {steps:6});
    await page.waitForFunction(x => document.querySelector(".tab-lens").getBoundingClientRect().x > x, start.x + pitch * .6);
    assert.equal(new URL(page.url()).pathname, "/research");
    if (output) await snap("drag");
    await page.mouse.move(center + pitch * 2, middle, {steps:3});
    await page.mouse.up();
    await page.waitForURL("**/compare");
    await settle();
    for (const i of [3,1,0]) await page.mouse.click(center + pitch * i,middle);
    await page.waitForURL("**/research");
    await settle();
    await page.emulateMedia({reducedMotion:"reduce"});
    await page.mouse.move(center,middle);
    await page.mouse.down();
    assert.equal((await lens.boundingBox()).height, start.height);
    await page.mouse.up();
    await page.emulateMedia({reducedMotion:"no-preference"});
    console.log(width,"tab press, drag, rapid taps and reduced motion passed");
  }
  await tap(by("button","研究方式"));
  await tap(by("menuitem","研究设置"));
  await page.locator(".panel .run-depth").waitFor();
  await capture("options");
  const editor = page.locator(".panel[data-editor]");
  assert.equal(await editor.getByRole("button",{name:"取消"}).count(),1);
  assert.equal(await editor.getByRole("button",{name:"关闭",exact:true}).count(),0);
  assert.equal(await editor.locator(".close").count(),width < 600 ? 1 : 0);
  if (width < 600) {
    assert.equal(await editor.locator("header button").count(),2);
    const cancel = editor.getByRole("button",{name:"取消"});
    assert.equal(await cancel.locator('[data-symbol="close"]').count(),1);
    const box = await cancel.boundingBox();
    assert.ok(box.x < width / 2 && box.height >= 44 && box.width >= 44);
    assert.equal(await editor.locator(".foot").count(),0);
  } else {
    const bounds = await editor.boundingBox();
    assert.ok(Math.abs(bounds.x + bounds.width/2 - width/2) <= 1);
    assert.equal(await editor.locator(".foot button").count(),2);
  }
  for (const [label,off] of [["联网搜索","关闭搜索"],["自动获取官方资料","关闭自动获取"]]) {
    const control = by("switch",label);
    await tap(control);
    assert.ok(!(await control.isChecked()));
    assert.ok((await page.locator(".run-summary").innerText()).includes(off));
    await tap(control);
    assert.ok(await control.isChecked());
  }
  await tap(page.locator(".panel summary").filter({hasText:"预算"}));
  await page.locator(".panel .body").evaluate(el => el.scrollTop = el.scrollHeight);
  await capture("budget");
  const searchLimit = page.getByLabel("搜索次数上限");
  await searchLimit.fill("0");
  assert.equal(await searchLimit.inputValue(),"0");
  await searchLimit.fill("");
  assert.equal(await searchLimit.getAttribute("placeholder"),"不设上限");
  await go("/research");
  await tap(by("button","添加资料"));
  await page.locator(".dropzone").waitFor();
  await capture("file");
  assert.equal(await page.locator(".panel").getByLabel("标题",{exact:true}).count(),0);
  await page.locator(".panel input[type=file]").setInputFiles({name:"示例年报.pdf",mimeType:"application/pdf",buffer:Buffer.from("fixture")});
  assert.match(await page.locator(".panel").getByLabel("标题",{exact:true}).inputValue(),/示例年报/);
  await tap(by("button","移除文件"));
  for (const [label,name] of [["文本","text"],["网址","url"],["SEC 数据","sec"]]) {
    await tap(by("tab",label));
    await capture(name);
    const panel = page.locator(".panel");
    assert.doesNotMatch(await panel.innerText(), /下一轮研究会读取这份资料|0 字符/);
    if (name === "text") {
      const body = page.getByLabel("正文",{exact:true});
      await body.fill("摘要");
      assert.match(await panel.innerText(), /2 字符/);
      await body.fill("");
    }
    if (name === "sec") {
      const metric = by("combobox","财务指标");
      await metric.fill("利润");
      await tap(by("option","营业利润"));
      assert.equal(await metric.inputValue(),"营业利润");
      await tap(panel.locator("summary").filter({hasText:"申报口径"}));
      assert.match(await panel.innerText(), /OperatingIncomeLoss/);
      await metric.fill("CustomMetric");
      await metric.blur();
      assert.equal(await metric.inputValue(),"CustomMetric");
    }
    if (name === "url") {
      const input = panel.getByRole("textbox",{name:"网址",exact:true});
      const rules = panel.locator("summary").filter({hasText:"网址使用条件"});
      assert.doesNotMatch(await panel.innerText(),/巨潮资讯/);
      await tap(rules);
      assert.match(await panel.innerText(),/巨潮资讯/);
      await tap(rules);
      await input.fill("https://www.hkexnews.hk/document");
      assert.match(await panel.innerText(),/披露易暂不可用/);
      await input.fill("https://www.cninfo.com.cn/document");
      assert.match(await panel.innerText(),/个人使用模式/);
      await input.fill("https://fred.stlouisfed.org/series/test");
      await input.blur();
      assert.match(await panel.innerText(),/FRED 资料暂未获准/);
    }
  }
  await go(width < 900 ? "/research" : "/portfolio");
  if (width < 1152) await tap(by("button","展开侧栏"));
  await tap(by("button","账户"));
  await by("menuitem","设置").waitFor();
  await page.waitForTimeout(230);
  await snap("accountMenu");
  await tap(by("menuitem","设置"));
  await page.locator(".tools-index").waitFor();
  assert.equal(await page.locator(".side,.bottom-nav").count(),0);
  await tap(by("link","研究模型"));
  if (width < 900) await tap(by("link","返回设置"));
  await tap(by("link","返回工作区"));
  await page.locator(width < 900 ? ".bottom-nav" : ".assets-page").waitFor();
  await go("/settings");
  await tap(by("link","账户与使用量"));
  await capture("account");
  const removal = page.locator(".account-removal");
  assert.ok(!await removal.locator("input").isVisible());
  await tap(removal.locator("summary"));
  await removal.locator("input").fill("删除");
  assert.ok(await removal.getByRole("button").isEnabled());
  await tap(removal.locator("summary"));
  await page.waitForFunction(() => document.querySelector(".account-removal input").value === "");
  if (width < 900) await tap(by("link","返回设置"));
  await tap(by("link","研究模型"));
  await by("button","编辑").waitFor();
  await capture("model");
  assert.equal(await page.locator("[data-slot] .role-choice").allTextContents().then(items=>items.join("")),"");
  assert.equal(await page.getByText("均用主模型").count(),1);
  assert.equal(await page.locator(".model-identity b").count(),1);
  assert.equal(await page.locator("[data-slot]").count(),0);
  await tap(by("button","展开"));
  assert.deepEqual(await page.locator("[data-slot] b").allTextContents(),["资料取证","研究规划","反方审查","报告撰写"]);
  await page.locator("[data-page=SettingsPage]").evaluate(n=>n.scrollTop=n.scrollHeight);
  await capture("slots");
  await tap(by("button","配置 反方审查"));
  await page.locator(".panel .field").first().waitFor();
  await capture("assignment");
  await tap(page.locator(".panel").getByRole("button",{name:"取消",exact:true}));
  await page.locator(".panel").waitFor({state:"hidden"});
  await tap(by("button","编辑"));
  await page.getByRole("button",{name:"展开模型列表"}).waitFor();
  await capture("modelEdit");
  const protocol = page.locator(".panel select").first();
  assert.ok(await protocol.evaluate(el => {
    const s = getComputedStyle(el);
    return s.borderTopWidth === "0px" && s.backgroundImage !== "none";
  }));
  if (await protocol.evaluate(el => getComputedStyle(el).appearance === "base-select")) {
    // Chrome can carry the previous keyboard focus ring into a pointer-opened picker.
    await tap(page.locator(".choice-entry input").first());
    await page.keyboard.press("Escape");
    await page.keyboard.press("Tab");
    assert.ok(await page.locator(".choice-toggle").first().evaluate(el =>
      document.activeElement === el && getComputedStyle(el).outlineStyle === "solid"));
    await tap(protocol);
    await page.waitForFunction(() => document.querySelector(".panel select").matches(":open"));
    await page.waitForTimeout(200);
    assert.ok(await protocol.locator("option").evaluateAll(options => options.every(el =>
      getComputedStyle(el).outlineStyle === "none")), "touch after Tab clears the picker ring");
    await snap("protocol");
    await tap(protocol.locator("option:checked"));
    await page.waitForFunction(() => !document.querySelector(".panel select").matches(":open"));
  }
  await tap(by("button","展开模型列表"));
  await page.locator(".choice-list").waitFor();
  await snap("choices");
  await tap(page.locator(".choice-list [role=option]").first());
  await page.locator(".choice-list").waitFor({state:"hidden"});
  await tap(page.locator(".panel summary").filter({hasText:"生成参数"}));
  await page.locator(".panel .body").evaluate(el => el.scrollTop = el.scrollHeight);
  await capture("generation");
  await go("/settings?tab=data");
  await page.locator(".provider").first().waitFor();
  await capture("data");
  assert.equal(await page.locator(".provider.off").getByRole("button",{name:"测试"}).count(),0);
  await tap(by("button","设置 FMP 密钥"));
  await capture("key");
  await go("/settings?tab=appearance");
  await capture("appearance");
  await go("/admin/keys");
  await capture("admin");
  await tap(page.locator(".key-editor summary").first());
  assert.equal(await page.locator(".key-editor").getByRole("button",{name:"清除"}).count(),0);
  await go("/inbox");
  await page.locator(".event-row").nth(1).waitFor();
  const firstRun = page.locator(".event-run").first();
  assert.equal(await firstRun.locator(".event-row .inbox-summary").count(),0);
  assert.equal(await firstRun.locator(".event-group").getByText(/TEST · 2026-12-01/).count(),1);
  assert.equal(await firstRun.locator(".event-row .inbox-card-head").count(),0);
  assert.equal(await page.locator(".event-run").last().locator(".event-row .inbox-summary").count(),6);
  for (const name of ["筛选","管理监控"]) {
    const button = by("button",name);
    const icon = button.locator("svg[data-symbol]");
    assert.equal(await icon.getAttribute("aria-hidden"),"true");
    assert.equal(await icon.getAttribute("stroke-linecap"),"round");
    assert.equal((await icon.boundingBox()).width,20);
    assert.ok((await button.boundingBox()).height >= 44);
    await tap(button);
    const panel = page.getByRole("dialog", {name:name === "筛选" ? "筛选更新" : name});
    await panel.waitFor();
    assert.equal(await page.locator(`button[aria-label="${name}"]`).first().getAttribute("aria-expanded"),"true");
    await capture(name === "筛选" ? "inboxFilter" : "monitors");
    const form = panel.locator(".task-editor");
    assert.ok(await form.evaluate(el => {
      const box = el.getBoundingClientRect();
      return el.scrollWidth <= el.clientWidth + 1 && [...el.querySelectorAll("input,button,select")].every(control => {
        const bounds = control.getBoundingClientRect();
        return bounds.left >= box.left - 1 && bounds.right <= box.right + 1;
      });
    }), name + " controls must stay inside the panel");
    if (name === "管理监控") {
      assert.ok(await by("switch","监控 TEST").isChecked());
      await tap(panel.getByRole("button",{name:"编辑",exact:true}));
      await tap(by("button","移除监控 TEST"));
      await by("menuitem","移除 TEST").waitFor();
      // The action sheet mounts before it owns keyboard dismissal.
      if (width < 600) await page.locator(".action-sheet [role=menuitem]:focus").waitFor();
      await page.keyboard.press("Escape");
      await by("menuitem","移除 TEST").waitFor({state:"hidden"});
      await tap(panel.getByRole("button",{name:"完成",exact:true}));
      assert.ok(await by("switch","监控 TEST").isChecked());
    }
    await tap(panel.getByRole("button", {name:name === "筛选" ? "取消" : "关闭", exact:true}));
    await panel.waitFor({state:"hidden"});
  }
  await tap(page.locator(".event-row").nth(1));
  if (width >= 1120) assert.equal(await page.locator("#inbox-reader h2").innerText(), "测试更新 2");
  await capture("event");
  if (width < 900) await tap(page.locator(".bottom-nav a[href='/compare']"));
  else await go("/compare");
  await capture("compareStart");
  await tap(page.locator(".peer-companies > summary"));
  await page.getByLabel("添加美股代码").waitFor();
  await capture("companies");
  if (width < 900) await tap(page.locator(".bottom-nav a[href='/portfolio']"));
  else await go("/portfolio");
  await capture("assets");
  await page.route("**/v2/research/portfolio?*",route => route.fulfill({json:{
    version:2,mode:"real",positions:["ALFA","BETA","GAMMA"].map((symbol,i)=>({
      security_id:"US:"+symbol, symbol, company_name:["第一家示例公司","第二家示例公司","第三家示例公司"][i],
      weight_pct:["45","0",null][i],is_watchlist:false,
    })),
  }}));
  await page.goto(root+"/portfolio");
  await by("button","编辑名单").waitFor();
  assert.equal(await page.locator(".position .metric-bar").count(),2);
  assert.match(await page.locator(".position-list").innerText(),/比例未知/);
  await capture("positions");
  await tap(by("button","编辑名单"));
  if (width < 1081) await tap(page.locator(".holding-toggle").first());
  await tap(page.locator(".holding-thesis summary").first());
  await page.getByLabel("第 1 行持有理由").fill("核对现金流");
  if (width < 1081) {
    await tap(page.locator(".holding-toggle").nth(1));
    assert.ok(!await page.getByLabel("第 1 行持有理由").isVisible());
    await tap(page.locator(".holding-toggle").first());
  }
  assert.equal(await page.getByLabel("第 1 行持有理由").inputValue(),"核对现金流");
  await snap("positionsEdit");
  await tap(by("button","取消"));
  await go("/missing-page");
  await capture("missing");
  assert.ok(report.every(row => row.elements.length > 0));
}
module.exports = {surfaces};
