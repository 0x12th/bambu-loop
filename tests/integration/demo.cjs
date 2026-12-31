// Run against the static site after scripts/build_demo.py (see demo/README.md).
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const { createHash } = require("node:crypto");

function checkServiceGeometry(data) {
  require("../../src/bambu_loop/web/geometry.js");
  const G = globalThis.LoopGeometry;
  const original = data.parts.faceplate;
  const fixed = data.replacements.fixed.faceplate;
  const meshes = Object.fromEntries([original.mesh, fixed.mesh].map(id => [id, G.readSTL(data.meshes[id])]));
  const hit = plate => G.pick([27, 0, 40], [0, 0, -1], {faceplate: plate}, meshes);
  assert.ok(hit(original), "The original panel extends beneath the wider grip");
  assert.equal(hit(fixed), null, "The new opening clears the grip at a 10 mm radius");
  // Sample the centre of every radial slot in both the geometry and the printed layer.
  for (let angle = 54; angle <= 126; angle += 12) {
    for (const sign of [-1, 1]) {
      const a = angle * sign * Math.PI / 180;
      const x = 17 + 15.5 * Math.cos(a), y = 15.5 * Math.sin(a);
      assert.equal(G.pick([x, y, 40], [0, 0, -1], {faceplate: fixed}, meshes), null);
      const distance = Math.min(...data.fixed.paths.map(([u, v, s, t]) => {
        const dx = s - u, dy = t - v;
        const f = G.clamp(((x - u) * dx + (y - v) * dy) / (dx * dx + dy * dy || 1), 0, 1);
        return Math.hypot(u + dx * f - x, v + dy * f - y);
      }));
      assert.ok(distance > .67 && distance < 1.1, "Layer 2 must trace the open slot");
    }
  }
  const slot = (length, width) => (length - width) * width + Math.PI * (width / 2) ** 2;
  const ventGain = 14 * slot(4.8, 1.35) - 3 * slot(15, 1.2);
  const boreGain = Math.PI * (11.6 ** 2 - 8.7 ** 2);
  assert.ok(Math.abs((data.stock.volume - data.fixed.volume) / 2.4 - boreGain - ventGain) < 1e-5);
  assert.deepEqual(data.replacements.jam.knob, data.replacements.fixed.knob);
  assert.equal(data.replacements.jam.faceplate, undefined);
  assert.equal(data.contacts.length, data.lift.length);
  assert.equal(data.contacts[0], 0);
  assert.equal(data.contacts.at(-1), 0);
  assert.equal(data.lift[data.contacts.findIndex(volume => volume > 0)][0], 1.05);
  const peak = Math.max(...data.contacts);
  assert.equal(data.lift[data.contacts.indexOf(peak)][0], 2.6);
  assert.equal(data.contactMesh.index, data.contacts.indexOf(peak));
  assert.ok(peak > 201 && peak < 202);
  const overlay = Buffer.from(data.contactMesh.triangles_f32, "base64");
  assert.ok(overlay.length > 0 && overlay.length % 36 === 0);
  assert.equal(data.stock.overlaps, 0);
  assert.equal(data.fixed.overlaps, 0);
  assert.equal(data.jam, undefined, "The obstructed variant has no published slice");
  assert.deepEqual([data.stock.seconds, data.fixed.seconds], [1070, 1142]);
  assert.notDeepEqual(data.stock.paths, data.fixed.paths);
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
      const volume = async () => parseFloat((await page.locator("#volume").innerText()).replace(",", "."));
      const response = page.waitForResponse(r => new URL(r.url()).pathname.endsWith("/pocket.json"));
      await page.goto(base.href);
      if (width === 1360) checkServiceGeometry(await (await response).json());
      await page.locator("#marker").waitFor();
      assert.equal(await page.locator("html").getAttribute("lang"), locale.slice(0, 2));
      assert.equal(await page.locator("#jam").getAttribute("aria-pressed"), "true");
      assert.equal(await page.locator("#travel").inputValue(), "52");
      assert.ok(await fits());
      assert.deepEqual(await page.locator("tbody tr:first-child td").allTextContents(), ["17:50", "19:02"]);
      assert.ok(await volume() > 201);
      assert.ok(await page.locator("#chart").isVisible());
      await snap("obstructed");

      // Read the buffer in the same animation frame as the peak overlay is drawn.
      assert.ok(await page.locator("#canvas").evaluate(canvas => {
        document.getElementById("peak").click();
        return new Promise(resolve => requestAnimationFrame(() => {
          const gl = canvas.getContext("webgl");
          const data = new Uint8Array(canvas.width * canvas.height * 4);
          gl.readPixels(0, 0, canvas.width, canvas.height, gl.RGBA, gl.UNSIGNED_BYTE, data);
          let red = 0;
          for (let i = 0; i < data.length; i += 4) {
            if (data[i] > 150 && data[i + 1] < data[i] * .23 && data[i + 2] < data[i] * .12 && data[i + 3] > 200) red++;
          }
          resolve(red > 20);
        }));
      }), "The actual overlap surface must be visibly red");
      await page.locator("#travel").press("Home");
      assert.equal(await volume(), 0);
      await page.locator("#travel").press("End");
      assert.equal(await volume(), 0);
      if (width === 1360) {
        await page.locator("#travel").press("Home");
        await page.click("#play");
        await page.waitForFunction(() => document.getElementById("travel").value === "21"
          && document.getElementById("play").getAttribute("aria-pressed") === "false");
        assert.ok(await volume() > 0);
        await snap("first-contact");
      }
      await page.click("#peak");
      assert.equal(await page.locator("#travel").inputValue(), "52");
      await page.click("#marker");
      assert.equal(await page.locator("#fixed").getAttribute("aria-pressed"), "true");
      assert.equal(await page.locator("#travel").inputValue(), "52");
      assert.equal(await volume(), 0);
      await page.locator("#marker").waitFor({state: "hidden"});
      assert.ok(await page.locator("#chart").isHidden());
      await snap("fixed");
      const original = await hash("#canvas");
      await page.locator("#canvas").press("ArrowLeft");
      assert.notEqual(await hash("#canvas"), original);
      await page.click("#reset");
      assert.equal(await hash("#canvas"), original);
      await page.locator("#travel").press("End");
      assert.match(await page.locator("output").innerText(), /^5[.,]50/);
      assert.notEqual(await hash("#canvas"), original);
      if (width === 1360) {
        for (const id of ["fixed", "stock"]) {
          await page.click("#" + id);
          await page.locator("#travel").press("Home");
          await page.click("#play");
          await page.waitForFunction(() => document.getElementById("travel").value === "110"
            && document.getElementById("play").getAttribute("aria-pressed") === "false");
          assert.equal(await volume(), 0);
        }
      }
      await page.click("#fixed");
      await page.click("#slice");
      assert.ok(await page.locator("#jam").isHidden());
      const changed = await hash("#paths");
      await snap("paths");
      await page.click("#stock");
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
    assert.equal(await fallback.locator("#fixed").getAttribute("aria-pressed"), "true");
    assert.ok(await fallback.locator("#paths").isVisible());
    await fallback.click("#stock");
    assert.ok(await fallback.locator("#paths").isVisible());
    await fallback.close();

    const failure = await browser.newPage({locale: "en-US"});
    await failure.route(url => url.pathname.endsWith("/pocket.json"), route => route.fulfill({status: 404}));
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
