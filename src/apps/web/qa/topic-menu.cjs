// Run against the fixed research history from quiet-workspace. No account mutations.
const assert = require("node:assert/strict");

module.exports = async function checkTopicMenu(page, width, snap) {
  const mobile = width < 600;
  const drawer = width < 1152;
  const sidebar = page.locator("#workspace-sidebar");
  const row = sidebar.locator(".row-wrap a.row").first();
  const more = sidebar.locator(".row-more").first();
  const menu = page.getByRole("menu");
  const activate = locator => mobile ? locator.tap() : locator.click();
  if (drawer) await activate(page.getByRole("button", {name:"展开侧栏", exact:true}));
  await row.waitFor();
  await sidebar.evaluate(el => Promise.all(el.getAnimations().map(a => a.finished)));
  const ready = async () => {
    await menu.waitFor();
    await menu.evaluate(el => Promise.allSettled((el.closest(".action-sheet") ?? el).getAnimations().map(a => a.finished)));
  };
  const start = page.url();
  const title = await row.getAttribute("title");
  const box = await row.boundingBox();
  const x = box.x + 42, y = box.y + box.height / 2;
  if (mobile) {
    const client = await page.context().newCDPSession(page);
    const touch = (type, dy = 0) => client.send("Input.dispatchTouchEvent", {
      type, touchPoints: type === "touchEnd" || type === "touchCancel" ? [] : [{x, y:y + dy}],
    });
    await touch("touchStart");
    await touch("touchMove", -32);
    await page.waitForTimeout(520);
    assert.equal(await menu.count(), 0);
    await touch("touchCancel");
    await touch("touchStart");
    await menu.waitFor();
    await touch("touchEnd");
    await client.detach();
    assert.equal(await page.locator(".action-sheet .context-title").innerText(), title);
    assert.ok((await more.boundingBox()).width >= 44);
  } else {
    await page.mouse.click(x, y, {button:"right"});
    await menu.waitFor();
  }
  await ready();
  assert.equal(page.url(), start);
  assert.equal(await menu.count(), 1);
  const bounds = await menu.boundingBox();
  if (!mobile) {
    assert.ok(Math.abs(bounds.x - x) < 2, JSON.stringify(bounds));
    assert.ok(Math.min(Math.abs(bounds.y - y), Math.abs(bounds.y + bounds.height - y)) < 8);
  }
  assert.ok(bounds.x >= 0 && bounds.x + bounds.width <= width);
  assert.equal(await menu.getByRole("menuitem").count(), 6);
  await snap("topic-menu");
  await activate(menu.getByRole("menuitem", {name:"重命名"}));
  const edit = sidebar.getByRole("textbox", {name:"研究名称"});
  await edit.waitFor();
  assert.equal(await edit.inputValue(), title);
  assert.ok(await edit.evaluate(el => el === document.activeElement));
  assert.equal(await edit.evaluate(el => getComputedStyle(el).boxShadow), "none");
  await edit.press("Escape");
  await edit.waitFor({state:"hidden"});
  await activate(more);
  await ready();
  if (mobile) {
    await page.getByRole("button", {name:"取消",exact:true}).tap();
  } else {
    await page.locator('[role="menu"]:focus-within').waitFor();
    await page.keyboard.press("Escape");
    await menu.waitFor({state:"hidden"});
    // Wait for Radix to restore focus before starting a second keyboard gesture.
    await sidebar.locator(".row-more:focus").waitFor();
    assert.equal(await more.evaluate(el => getComputedStyle(el).outlineStyle), "none");
    await row.press("Shift+F10");
    await menu.waitFor();
    await page.locator('[role="menu"]:focus-within').waitFor();
    await page.keyboard.press("Escape");
  }
  await menu.waitFor({state:"hidden"});
  await sidebar.locator(".row-more:focus").waitFor();
  assert.equal(await more.evaluate(el => getComputedStyle(el).outlineStyle), "none");
  if (!mobile) {
    assert.ok(await more.evaluate(el => el.matches(":focus-visible") &&
      getComputedStyle(el).backgroundColor !== "rgba(0, 0, 0, 0)"));
    await snap("topic-focus");
  }
  assert.equal(page.url(), start);
  assert.ok(await sidebar.isVisible());
  await activate(more);
  await ready();
  await activate(menu.getByRole("menuitem", {name:"删除…",exact:true}));
  const confirm = page.getByRole("alertdialog");
  await confirm.waitFor();
  if (drawer) assert.ok(await confirm.evaluate(el =>
    Number(getComputedStyle(el.previousElementSibling).zIndex) > Number(getComputedStyle(document.querySelector(".side")).zIndex)));
  await activate(confirm.getByRole("button", {name:"取消"}));
  await confirm.waitFor({state:"hidden"});
  assert.equal(await row.getAttribute("title"), title);
  const path = await row.getAttribute("href");
  await activate(row);
  await page.waitForURL("**" + path);
  if (drawer) await sidebar.waitFor({state:"hidden"});
  await page.goBack();
  await page.waitForURL(start);
  await page.locator(".composer").first().waitFor();
  console.log(width, "topic menu, rename, cancel and route passed");
};
