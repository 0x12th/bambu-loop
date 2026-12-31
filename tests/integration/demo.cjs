// Run against the static site after scripts/build_demo.py (see demo/README.md).
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const { createHash } = require("node:crypto");

function checkHole(data) {
  require("../../src/bambu_loop/web/geometry.js");
  const G = globalThis.LoopGeometry;
  const plate = data.parts.faceplate;
  const meshes = Object.fromEntries([plate.mesh, data.afterMesh].map(id => [id, G.readSTL(data.meshes[id])]));
  const hit = (mesh, radius) => G.pick(
    [data.pin[0] + radius, data.pin[1], 40], [0, 0, -1], {faceplate: {...plate, mesh}}, meshes);
  assert.ok(hit(plate.mesh, 0));
  assert.equal(hit(data.afterMesh, 0), null);
  assert.equal(hit(data.afterMesh, 1.49), null);
  assert.ok(hit(data.afterMesh, 1.51));
}

async function smoke() {
  const base = new URL(process.argv[2] || "http://127.0.0.1:47613/");
  const browser = await chromium.launch({
    channel: process.env.CHROME_CHANNEL || "chrome",
    args: ["--enable-unsafe-swiftshader", "--use-angle=swiftshader", "--disable-background-networking"],
  });
  const errors = [];
  try {
    for (const [width, height, locale, colorScheme] of [
      [1360, 840, "en-US", "light"], [390, 844, "ru-RU", "dark"],
      [320, 640, "en-US", "dark"], [960, 720, "ru-RU", "light"],
    ]) {
      const page = await browser.newPage({ viewport: {width, height}, locale, colorScheme });
      page.setDefaultTimeout(10000);
      page.on("pageerror", e => errors.push(e.message));
      page.on("response", r => { if (!r.ok()) errors.push(r.url() + " " + r.status()); });
      await page.route("**/*", route => {
        const {origin, pathname} = new URL(route.request().url());
        if (origin === base.origin && pathname.startsWith(base.pathname) && route.request().method() === "GET") return route.continue();
        errors.push("Unexpected request " + pathname);
        return route.abort();
      });
      const snap = async name => {
        if (process.env.DEMO_SHOTS) await page.screenshot({path: process.env.DEMO_SHOTS + "/" + width + "-" + name + ".png", fullPage: true});
      };
      const hash = async selector => {
        await page.mouse.move(0, 0);
        await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
        return createHash("sha256").update(await page.locator(selector).screenshot()).digest("hex");
      };
      const fits = () => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
      const response = page.waitForResponse(r => r.url().endsWith("/pocket.json"));
      await page.goto(base.href);
      if (width === 1360) checkHole(await (await response).json());
      await page.locator("#marker").waitFor();
      assert.equal(await page.locator("html").getAttribute("lang"), locale.slice(0, 2));
      assert.ok(await fits());
      assert.deepEqual(await page.locator("tbody tr:first-child td").allTextContents(), ["17:49", "17:59"]);
      await snap("before");
      await page.click("#marker");
      assert.equal(await page.locator("#after").getAttribute("aria-pressed"), "true");
      await page.locator("#marker").waitFor({state: "hidden"});
      await snap("after");
      const original = await hash("#canvas");
      await page.locator("#canvas").press("ArrowLeft");
      assert.notEqual(await hash("#canvas"), original);
      await page.click("#reset");
      assert.equal(await hash("#canvas"), original);
      await page.locator("#travel").press("End");
      assert.match(await page.locator("output").innerText(), /^5[.,]50/);
      assert.notEqual(await hash("#canvas"), original);
      await page.click("#slice");
      const changed = await hash("#paths");
      await snap("paths");
      // The material around the new cut is highlighted in both colour schemes.
      assert.ok(await page.locator("#paths").evaluate(canvas => {
        const {data} = canvas.getContext("2d").getImageData(0, 0, canvas.width, canvas.height);
        for (let i = 0; i < data.length; i += 4) {
          if (data[i] > 170 && data[i] - data[i + 1] > 75 && data[i + 3] > 200) return true;
        }
        return false;
      }));
      await page.click("#before");
      assert.notEqual(await hash("#paths"), changed);
      await page.click("#model");
      await page.click("summary");
      await page.click("#language");
      await page.selectOption("#theme", colorScheme === "dark" ? "light" : "dark");
      assert.ok(await fits());
      assert.notEqual(await page.locator("html").getAttribute("lang"), locale.slice(0, 2));
      await snap("switched");
      await page.close();
      console.log(width, locale, colorScheme, "OK");
    }
    const fallback = await browser.newPage({locale: "en-US"});
    fallback.on("pageerror", e => errors.push(e.message));
    await fallback.addInitScript(() => {
      const getContext = HTMLCanvasElement.prototype.getContext;
      HTMLCanvasElement.prototype.getContext = function(type, ...args) {
        return type === "webgl" ? null : getContext.call(this, type, ...args);
      };
    });
    await fallback.goto(new URL("?lang=ru", base).href);
    await fallback.locator("#noGL").waitFor();
    assert.equal(await fallback.locator("html").getAttribute("lang"), "ru");
    assert.ok(await fallback.locator("#model").isDisabled());
    await fallback.click("#after");
    assert.ok(await fallback.locator("#paths").isVisible());
    await fallback.close();

    const failure = await browser.newPage({locale: "en-US"});
    await failure.route("**/pocket.json", route => route.fulfill({status: 404}));
    await failure.goto(base.href);
    await failure.getByText("Could not load the sample. Reload to retry.").waitFor();
    await failure.click("#language");
    await failure.getByText("Не удалось загрузить пример. Обновите страницу.").waitFor();
    await failure.close();
    assert.deepEqual(errors, []);
    console.log("WebGL fallback, language override and missing data OK");
  } finally {
    await browser.close();
  }
}
smoke().catch(error => { console.error(error); process.exitCode = 1; });
