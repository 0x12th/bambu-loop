// Real Studio slices and a single live browser tab. Pass two absolute Bambu 3MF paths.
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const os = require("node:os");
const path = require("node:path");
const { spawn } = require("node:child_process");
const { createHash } = require("node:crypto");
const { chromium } = require("playwright");

const root = path.resolve(__dirname, "../..");
const redact = text => String(text).replace(/http:\/\/127\.0\.0\.1:\d+\/[^\s"'<>)]*/g, "[private viewer]");

function mcp(project, runtime) {
  const child = spawn("./run.sh", [project], {
    cwd: root, detached: true,
    env: { ...process.env, BAMBU_LOOP_RUNTIME_DIR: runtime }, stdio: ["pipe", "pipe", "pipe"],
  });
  let sequence = 0, buffer = "", stderr = "";
  const pending = new Map();
  child.stderr.on("data", data => { stderr = (stderr + data).slice(-2000); });
  const fail = error => {
    for (const { reject, timer } of pending.values()) { clearTimeout(timer); reject(error); }
    pending.clear();
  };
  child.on("error", fail);
  child.on("exit", code => fail(new Error(`MCP exited (${code}). ${redact(stderr)}`)));
  child.stdout.on("data", data => {
    buffer += data;
    let newline;
    while ((newline = buffer.indexOf("\n")) >= 0) {
      const line = buffer.slice(0, newline); buffer = buffer.slice(newline + 1);
      if (!line.trim()) continue;
      let result;
      try { result = JSON.parse(line); } catch { fail(new Error("Invalid MCP JSON")); continue; }
      const request = pending.get(result.id);
      if (!request) continue;
      clearTimeout(request.timer); pending.delete(result.id);
      if (result.error) request.reject(new Error(result.error.message));
      else request.resolve(result.result);
    }
  });
  const send = message => child.stdin.write(JSON.stringify({ jsonrpc: "2.0", ...message }) + "\n");
  const request = (method, params) => new Promise((resolve, reject) => {
    const id = ++sequence;
    const timer = setTimeout(() => { pending.delete(id); reject(new Error(`MCP timed out in ${method}`)); }, 220000);
    pending.set(id, { resolve, reject, timer }); send({ id, method, params });
  });
  return {
    async start() {
      await request("initialize", { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "project-viewer-test", version: "1" } });
      send({ method: "notifications/initialized" });
      const tools = await request("tools/list", {});
      assert.ok(tools.tools.some(tool => tool.name === "open_viewer"));
    },
    async tool(name, args = {}) {
      const result = await request("tools/call", { name, arguments: args });
      assert.ok(!result.isError, `MCP tool ${name} failed`);
      return result.structuredContent || JSON.parse(result.content.find(item => item.type === "text").text);
    },
    async rawTool(name, args) { return request("tools/call", { name, arguments: args }); },
    async close() {
      fail(new Error("Test complete"));
      if (child.exitCode === null) {
        try { process.kill(-child.pid, "SIGTERM"); } catch {}
        await new Promise(resolve => {
          const timer = setTimeout(() => { try { process.kill(-child.pid, "SIGKILL"); } catch {} resolve(); }, 2000);
          child.once("exit", () => { clearTimeout(timer); resolve(); });
        });
      }
    },
  };
}

async function main() {
  const inputs = process.argv.slice(2);
  assert.equal(inputs.length, 2, "Pass two absolute Bambu Studio 3MF paths");
  assert.ok(inputs.every(input => path.isAbsolute(input) && /\.3mf$/i.test(input)));
  const temporary = await fs.mkdtemp(path.join(os.tmpdir(), "bambu-project-ui-"));
  const project = path.join(temporary, "project"), runtime = path.join(temporary, "runtime");
  await fs.mkdir(project); await fs.mkdir(runtime);
  const files = [path.join(project, "original.3mf"), path.join(project, "changed.3mf")];
  const originals = await Promise.all(inputs.map(input => fs.readFile(input)));
  await Promise.all(files.map((file, index) => fs.writeFile(file, originals[index])));
  const client = mcp(project, runtime);
  let browser;
  try {
    await client.start();
    const opened = await client.tool("open_viewer");
    assert.ok(opened.viewer_url && opened.mode === "project");
    const base = new URL(opened.viewer_url), errors = [];
    assert.equal(base.hostname, "127.0.0.1");
    assert.equal((await client.tool("open_viewer")).viewer_url, base.href);
    browser = await chromium.launch({ channel: "chrome", args: ["--enable-unsafe-swiftshader", "--use-angle=swiftshader", "--disable-background-networking"] });
    const page = await browser.newPage({ viewport: { width: 420, height: 800 }, locale: "ru-RU", colorScheme: "light" });
    page.setDefaultTimeout(15000);
    let loads = 0;
    page.on("domcontentloaded", () => loads++);
    page.on("pageerror", error => errors.push(redact(error.message)));
    page.on("response", response => { if (!response.ok()) errors.push(`HTTP ${response.status()}`); });
    await page.route("**/*", route => {
      const url = new URL(route.request().url());
      if (url.origin === base.origin && url.pathname.startsWith(base.pathname) && route.request().method() === "GET") return route.continue();
      errors.push("Unexpected browser request"); return route.abort();
    });
    const snap = async name => {
      if (!process.env.PROJECT_SHOTS) return;
      await fs.mkdir(process.env.PROJECT_SHOTS, { recursive: true });
      await page.screenshot({ path: path.join(process.env.PROJECT_SHOTS, `${name}.png`), fullPage: true });
    };
    const canvasHash = async selector => {
      await page.mouse.move(0, 0);
      await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
      return createHash("sha256").update(await page.locator(selector).screenshot()).digest("hex");
    };
    const waitName = name => page.waitForFunction(value => document.getElementById("projectName").textContent === value, name);
    const state = () => page.evaluate(() => fetch("api/state").then(response => response.json()));
    const fits = () => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth && document.querySelector("main").scrollWidth <= innerWidth);
    await page.goto(base.href);
    await page.locator("#empty").waitFor();
    assert.equal(await page.locator("html").getAttribute("lang"), "ru");
    assert.equal(await page.locator("#layers").textContent(), "Слои");
    const inspected = await client.tool("inspect_project", { path: files[0] });
    assert.equal(inspected.viewer_url, base.href);
    await waitName("original.3mf");
    await page.locator("#viewTabs").waitFor();
    assert.ok(await page.locator("#baseline").isDisabled());
    assert.ok(await page.locator("#layers").isDisabled());
    await page.click("#resetView");
    const modelHash = await canvasHash("#modelCanvas");
    await page.locator("#modelCanvas").press("ArrowLeft");
    assert.notEqual(await canvasHash("#modelCanvas"), modelHash, "Model rotates");
    await page.click("#resetView");
    assert.equal(await canvasHash("#modelCanvas"), modelHash, "Model reset restores its frame");
    await snap("model");

    async function slice(file) {
      const [result] = await Promise.all([
        client.tool("slice_exact_3mf", { path: file }),
        // A fast slice can complete between the viewer's polling ticks.
        page.waitForFunction(() => document.getElementById("status").classList.contains("busy") || document.getElementById("status").textContent.startsWith("Нарезка готова")),
      ]);
      assert.ok(result.unchanged && result.plates.length);
      assert.equal(result.viewer_url, base.href);
      const plate = result.plates[0], count = Number(plate.layers);
      assert.ok(count > 0);
      await page.waitForFunction(max => !document.getElementById("pathsCanvas").hidden && Number(document.getElementById("layer").max) === max, count);
      return { result, plate, count };
    }
    const before = await slice(files[0]);
    const layer = Math.max(1, Math.floor(before.count / 2));
    const preview = await client.rawTool("preview_exact_layer", { gcode_path: before.plate.gcode, layer });
    assert.ok(!preview.isError && preview.content.some(item => item.type === "image"));
    await page.waitForFunction(value => Number(document.getElementById("layer").value) === value, layer);
    await page.click("#resetView");
    const pathsHash = await canvasHash("#pathsCanvas");
    await page.locator("#pathsCanvas").press("ArrowLeft");
    assert.notEqual(await canvasHash("#pathsCanvas"), pathsHash, "Layer paths pan");
    await page.click("#resetView");
    assert.equal(await canvasHash("#pathsCanvas"), pathsHash, "Layer reset restores its frame");
    await snap("original-slice");

    await client.tool("inspect_project", { path: files[1] });
    await waitName("changed.3mf");
    await page.waitForFunction(() => !document.getElementById("baseline").disabled);
    const after = await slice(files[1]);
    const inspectedState = await state();
    assert.equal(inspectedState.baseline.sha256, inspected.sha256);
    assert.notEqual(inspectedState.current.sha256, inspectedState.baseline.sha256);
    const selected = Math.max(1, Math.floor(after.count * .7));
    await page.locator("#layer").evaluate((element, value) => { element.value = value; element.dispatchEvent(new Event("input", { bubbles: true })); }, selected);
    const currentPlate = inspectedState.current.plates.find(item => item.paths);
    const basePlate = inspectedState.baseline.plates.find(item => item.plate === currentPlate.plate);
    const nearest = basePlate.heights.reduce((best, value, index) => Math.abs(value - currentPlate.heights[selected - 1]) < Math.abs(basePlate.heights[best] - currentPlate.heights[selected - 1]) ? index : best, 0) + 1;
    await page.click("#baseline");
    await waitName("original.3mf");
    await page.waitForFunction(value => Number(document.getElementById("layer").value) === value, nearest);
    assert.equal(await page.locator("#layer").getAttribute("max"), String(before.count));
    assert.equal(await page.locator("#baseline").getAttribute("aria-pressed"), "true");
    await page.click("#current");
    await waitName("changed.3mf");
    await page.waitForFunction(value => Number(document.getElementById("layer").max) === value, after.count);
    assert.equal(await page.locator("#current").getAttribute("aria-pressed"), "true");
    assert.equal(Number(await page.locator("#layer").getAttribute("max")), after.count);
    await page.waitForFunction(value => Number(document.getElementById("layer").value) === value, selected);
    await snap("comparison-light");

    // MCP preview calls should only move focus, including back to the original slice.
    for (const [run, name, ordinal] of [[before, "original.3mf", layer], [after, "changed.3mf", selected]]) {
      const shown = await client.rawTool("preview_exact_layer", { gcode_path: run.plate.gcode, layer: ordinal });
      assert.ok(!shown.isError);
      await waitName(name);
      await page.waitForFunction(value => Number(document.getElementById("layer").value) === value, ordinal);
      const refreshed = await state();
      assert.deepEqual(refreshed.current, inspectedState.current);
      assert.deepEqual(refreshed.baseline, inspectedState.baseline);
    }

    for (const colorScheme of ["dark", "light"]) {
      await page.emulateMedia({ colorScheme });
      await page.setViewportSize({ width: 320, height: 640 });
      await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
      assert.ok(await fits(), `320px ${colorScheme} layout fits`);
      assert.ok(await page.locator("#pathsCanvas").isVisible());
      assert.ok(await page.locator("#error").isHidden());
      await snap(`comparison-320-${colorScheme}`);
    }
    // A user can stay on the original between operations. The next tool result
    // should make its current project visible without another click.
    await page.click("#baseline");
    await waitName("original.3mf");
    await client.tool("inspect_project", { path: files[1] });
    await waitName("changed.3mf");
    assert.equal(await page.locator("#current").getAttribute("aria-pressed"), "true");
    await fs.writeFile(files[1], originals[0]);
    await page.waitForFunction(() => document.getElementById("status").classList.contains("error") && !document.getElementById("error").hidden);
    assert.equal((await state()).status, "stale");
    assert.ok(await page.locator("#viewTabs").isHidden());
    await snap("stale");
    const reset = await client.tool("open_viewer", { reset: true });
    assert.equal(reset.viewer_url, base.href);
    await page.locator("#empty").waitFor();
    assert.equal((await state()).status, "waiting");
    assert.ok(await page.locator("#controls").isHidden());
    assert.ok(await page.locator("#error").isHidden());
    assert.equal(loads, 1, "All updates reuse the same browser document");
    assert.deepEqual(errors, []);
    assert.equal((await fs.readFile(files[0])).compare(originals[0]), 0, "Original copied source stays unchanged");
    await Promise.all(inputs.map(async (input, index) => assert.equal((await fs.readFile(input)).compare(originals[index]), 0)));
    console.log("PASS — one live tab, model, real slices, layer focus, comparison, stale/reset, Russian, themes and 320px");
  } finally {
    if (browser) await browser.close();
    await client.close();
    await fs.rm(temporary, { recursive: true, force: true });
  }
}

main().catch(error => { console.error(redact(error.stack || error)); process.exitCode = 1; });
