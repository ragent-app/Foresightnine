const assert = require("node:assert/strict");

// Run against a saved research URL, including the case of no in-app history.
async function desktopNavigation(page, root, snap) {
  const topic = root + "/research/topic_northwind_growth";
  const toggle = page.locator(".desktop-sidebar-toggle");
  const back = page.getByRole("button", { name:"返回", exact:true });
  const resize = async width => {
    await page.setViewportSize({width, height:900});
    await page.waitForTimeout(300);
  };
  const metrics = async () => page.evaluate(() => {
    const box = sel => document.querySelector(sel).getBoundingClientRect();
    const side = box(".desktop-sidebar-toggle");
    const back = box('.toolbar [aria-label="返回"]');
    const title = box(".topic-title");
    const turn = box(".turn");
    const composer = box(".dock-inner");
    return {
      toggle:[side.x,side.y,side.width,side.height], back:[back.x,back.width,back.height],
      width:turn.width, alignment:Math.max(Math.abs(turn.x-composer.x), Math.abs(turn.width-composer.width),
        Math.abs(title.x+title.width/2-turn.x-turn.width/2)),
      overflow:document.body.scrollWidth-innerWidth,
    };
  });
  await page.goto(topic);
  await page.locator(".turn").first().waitFor();
  await page.locator(".topic-title").waitFor();
  await page.evaluate(() => document.fonts.ready);
  const widths = {};
  for (const w of [1920,1680,1470,1440,1280,1152,1151,1024,900]) {
    await resize(w);
    const m = await metrics();
    widths[w] = m.width;
    assert.equal(m.overflow,0);
    assert.ok(m.alignment < 1, JSON.stringify(m));
    assert.deepEqual(m.toggle,[12,12,36,36]);
    assert.deepEqual(m.back,[w >= 1152 ? 278 : 58,36,36]);
  }
  assert.equal(widths[1470],911);
  assert.ok(widths[1152] < widths[1280] && widths[1280] < widths[1440] && widths[1920] === 1000);
  await toggle.click();
  await page.locator(".side.open").waitFor();
  assert.equal((await metrics()).width,widths[900]);
  assert.ok(await page.locator("main").evaluate(n => n.inert));
  await page.keyboard.press("Escape");
  await page.locator(".side").waitFor({state:"hidden"});
  assert.ok(await toggle.evaluate(n => n === document.activeElement));
  // An inspector can stay docked behind the temporary history drawer.
  await resize(1100);
  const inspector = page.locator("[data-panel=inspector]");
  await page.getByRole("button",{name:"研究记录",exact:true}).click();
  await inspector.waitFor();
  await toggle.click();
  await page.waitForFunction(() => document.querySelector("[data-panel=inspector]")?.inert);
  await page.keyboard.press("Escape");
  await page.locator(".side").waitFor({state:"hidden"});
  await page.waitForFunction(() => document.querySelector("[data-panel=inspector]")?.inert === false);
  await page.keyboard.press("Escape");
  await inspector.waitFor({state:"hidden"});
  await resize(1440);
  assert.equal(await toggle.getAttribute("aria-expanded"),"true");
  await toggle.press("Enter");
  await page.locator(".side").waitFor({state:"hidden"});
  const collapsed = await metrics();
  assert.equal(collapsed.width,1000);
  assert.deepEqual(collapsed.toggle,[12,12,36,36]);
  assert.ok(collapsed.alignment < 1);
  await snap("desktopCollapsed");
  await page.reload();
  await page.locator(".turn").first().waitFor();
  assert.equal(await toggle.getAttribute("aria-expanded"),"false");
  await toggle.click();
  await page.waitForTimeout(300);
  assert.equal((await metrics()).width,widths[1440]);
  await snap("desktopSplit");

  const next = page.locator(".side .row:not([aria-current])").first();
  const nextURL = root + await next.getAttribute("href");
  await next.click();
  await page.waitForURL(nextURL);
  await back.click();
  await page.waitForURL(topic);
  await back.click();
  await page.waitForURL(root+"/research");
  await page.locator(".home").waitFor();
  await page.emulateMedia({reducedMotion:"reduce"});
  const home = page.locator(".home .composer");
  const before = await home.boundingBox();
  await toggle.click();
  assert.equal(await page.locator(".app").evaluate(el => getComputedStyle(el).transitionDuration),"0s");
  assert.equal((await home.boundingBox()).y,before.y);
  await toggle.click();
  await page.emulateMedia({reducedMotion:"no-preference"});
  console.log("Desktop navigation passed", widths);
}
module.exports = {desktopNavigation};
