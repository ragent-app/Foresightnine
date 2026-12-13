// MOBILE_CHROME=1 SURFACE_WIDTHS=320,390 node qa/quiet-workspace.cjs
const assert = require("node:assert/strict");

async function surfaces(page, root, width, snap) {
  const button = name => page.getByRole("button", { name, exact:true });
  const cdp = await page.context().newCDPSession(page);
  const height = page.viewportSize().height;
  await cdp.send("Emulation.setUserAgentOverride", {
    userAgent:"Mozilla/5.0 (Linux; Android 15) AppleWebKit/537.36 Chrome/140.0.0.0 Mobile Safari/537.36"
  });
  // A missing inset in a standalone window, then a reported inset in Chrome.
  const standalone = width === 320;
  await page.addInitScript(h => Object.defineProperty(screen, "height", { value:h }), height + (standalone ? 28 : 96));
  const inset = bottom => cdp.send("Emulation.setSafeAreaInsetsOverride", { insets:{bottom,bottomMax:bottom} });
  if (!standalone) await inset(48);
  await page.goto(root + "/research");
  const nav = page.locator(".bottom-nav");
  await nav.waitFor();
  const bottom = async locator => {
    const rect = await locator.boundingBox();
    return height - rect.y - rect.height;
  };
  const settle = locator => locator.evaluate(async el => {
    getComputedStyle(el).transform;
    await Promise.allSettled(el.getAnimations().map(a => a.finished));
  });
  const sun = page.locator(".home .sun");
  const title = page.locator(".welcome-text");
  await title.waitFor();
  await settle(title);
  await page.locator(".welcome-text[data-revealed]").waitFor();
  assert.equal(await sun.evaluate(el => el.getAnimations({subtree:true}).length), 6);
  assert.equal(await bottom(nav), 60);
  await snap("android-home");
  if (standalone) {
    const initial = await title.evaluate(el => el.dataset.revealed);
    await page.locator(".composer-home textarea").tap();
    await page.setViewportSize({width,height:340});
    await nav.waitFor({state:"hidden"});
    const home = await page.locator(".composer-home").boundingBox();
    assert.ok(Math.abs(home.y + home.height - 330) <= 1, "no double keyboard inset");
    await page.setViewportSize({width,height});
    await nav.waitFor();
    await page.locator(".composer-home textarea").blur();
    assert.equal(await title.evaluate(el => el.dataset.revealed), initial);
    assert.equal(await title.evaluate(el => el.getAnimations().length), 0);
    assert.equal(await bottom(nav), 60);
  } else {
    await inset(0);
    await page.waitForFunction(() => getComputedStyle(document.querySelector(".bottom-nav")).marginBottom === "12px");
    await inset(48);
  }
  const side = page.locator(".side");
  const slide = async (trigger, opening) => {
    await trigger.tap();
    const frame = await side.evaluate(el => {
      const move = el.getAnimations().find(a => a.transitionProperty === "transform");
      if (!move) return null;
      const duration = move.effect.getTiming().duration;
      move.pause();
      move.currentTime = duration / 6;
      const { x, width } = el.getBoundingClientRect();
      return { duration, x, width };
    });
    assert.ok(frame && frame.x < 0 && frame.x > -frame.width, JSON.stringify(frame));
    assert.equal(frame.duration, opening ? 460 : 380);
    await snap(opening ? "drawer-in" : "drawer-out");
    await side.evaluate(el => el.getAnimations().forEach(a => a.play()));
    await settle(side);
    assert.equal(await side.isVisible(), opening);
    assert.equal(await side.evaluate(el => el.inert), !opening);
  };
  await slide(button("展开侧栏"), true);
  await slide(button("收起侧栏"), false);
  await page.emulateMedia({ reducedMotion:"reduce" });
  await button("展开侧栏").tap();
  await side.waitFor();
  assert.equal(await side.evaluate(el => el.getAnimations().length), 0);
  await page.keyboard.press("Escape");
  await side.waitFor({state:"hidden"});
  for (const el of [title,sun]) assert.equal(await el.evaluate(n => n.getAnimations({subtree:true}).length),0);
  await page.emulateMedia({ reducedMotion:"no-preference" });

  await page.route("**/v2/research/topics/topic_northwind_growth", async route => {
    const { seed } = await import("./mock-api/fixtures.mjs");
    const model = seed(new Date()).topics.find(t => t.topic_id === "topic_northwind_growth");
    model.title = "最新财经新闻动态";
    await route.fulfill({ json:model });
  });
  await page.goto(root + "/research/topic_northwind_growth");
  const dock = page.locator(".composer-dock");
  await dock.waitFor();
  await page.locator(".topic-title button").waitFor();
  await page.evaluate(() => document.fonts.ready);
  const left = await button("返回").boundingBox();
  const heading = await page.locator(".topic-title button").boundingBox();
  assert.ok(await page.locator(".topic-title button").evaluate(el => el.scrollWidth <= el.clientWidth), "eight-character title fits");
  const group = page.locator(".toolbar .bar-cluster:last-child");
  const capsule = await group.boundingBox();
  const gap = heading.x-left.x-left.width;
  assert.ok(gap >= 8 && Math.abs(gap-(capsule.x-heading.x-heading.width)) < 1);
  const menu = button("更多操作");
  const record = button("研究记录");
  const a = await record.boundingBox(), b = await menu.boundingBox();
  assert.equal(a.x, capsule.x);
  assert.equal(a.x+a.width,b.x);
  assert.equal(b.x+b.width,capsule.x+capsule.width);
  assert.equal(a.height,b.height);
  assert.equal(b.height,capsule.height);
  assert.equal(await group.evaluate(el => getComputedStyle(el).overflow), "hidden");
  assert.equal(await bottom(dock),58);
  await snap("android-history");
  await menu.tap();
  await page.locator(".action-sheet").waitFor();
  await settle(page.locator(".action-sheet"));
  assert.ok(await bottom(page.locator(".action-sheet")) >= 55);
  await snap("android-menu");
  await button("取消").tap();
  await record.tap();
  await page.locator("[data-panel]").waitFor();
  await button("关闭").first().tap();
  await page.locator("[data-panel]").waitFor({state:"detached"});
  const input = dock.locator("textarea");
  const rest = await dock.boundingBox();
  await input.tap();
  await settle(dock);
  const focus = await dock.boundingBox();
  assert.ok(focus.width > rest.width && focus.y === rest.y);
  await input.fill("  ");
  assert.equal(await dock.locator(".send").count(),0);
  await input.fill("再看一下近三年的变化");
  assert.ok(await button("发送").isEnabled());
  await snap("android-edit");
  await input.fill("");
  await input.blur();
  await settle(dock);
  assert.deepEqual(await dock.boundingBox(),rest);
  await button("追问工具").tap();
  await page.getByRole("menuitem",{name:"添加资料"}).waitFor();
  await button("取消").tap();
  console.log({width, gap, rest, focus, standalone});
}
module.exports = {surfaces};
