"""Run a real v12b round trip on temporary copies. No source or printer writes."""

import argparse
import asyncio
import base64
import json
import shutil
import struct
import tempfile
import time
import xml.etree.ElementTree as ET
import zipfile
from contextlib import asynccontextmanager
from io import BytesIO
from pathlib import Path
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import numpy as np
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from PIL import Image

from bambu_loop.play_state import FIT, INPUTS, STAND, PlayState, digest
from bambu_loop.viewer import viewer_server

ROOT = Path(__file__).resolve().parents[2]


def post_selection(url, payload, expected_status=200, *, origin=True):
    headers = {"Content-Type": "application/json"}
    if origin:
        headers["Origin"] = url.rsplit("/", 2)[0]
    request = Request(url + "api/selection", json.dumps(payload).encode(), headers)
    try:
        with urlopen(request) as response:
            assert response.status == expected_status
            return json.load(response)
    except HTTPError as exc:
        assert exc.code == expected_status, exc.read().decode()
        return json.load(exc)


def selection_from_mesh(url, revision):
    with urlopen(url + "api/scene/" + revision) as response:
        scene = json.load(response)
    assert len(scene["frames"]) == 111
    assert len(scene["frames"][0]["parts"]) == 14  # six printed parts and eight envelopes
    mesh = scene["meshes"]["pin"]
    data = base64.b64decode(mesh["stl"])
    (count,) = struct.unpack_from("<I", data, 80)
    for index in range(count):
        tri = np.frombuffer(data, "<f4", 9, 96 + 50 * index).reshape(3, 3)
        if tri[:, 0].max() < -10.8:
            break
    else:
        raise AssertionError("Missing left end")
    payload = {
        "part_id": "pin",
        "scene": "fit",
        "revision": revision,
        "stroke_mm": None,
        "triangle": index,
        "local_mm": tri.astype(float).mean(axis=0).tolist(),
        "expected_id": None,
    }
    post_selection(url, payload, 403, origin=False)
    selected = post_selection(url, payload)["selection"]
    assert selected["mesh_sha256"] == mesh["sha256"]
    assert selected["source"].split(":")[0].endswith("v12b/design.py")
    assert selected["local_mm"][0] < -10.8 and selected["world_mm"][0] > 100
    assert "note" not in selected and not selected["stale"]
    # A click from another window cannot silently replace the current selection.
    post_selection(url, payload, 409)
    post_selection(url, {**payload, "triangle": -1, "expected_id": selected["id"]}, 400)
    replacement = post_selection(url, {**payload, "expected_id": selected["id"]})["selection"]
    assert replacement["id"] != selected["id"]
    selected = replacement
    post_selection(url, {"revision": revision, "clear": True, "expected_id": None}, 409)
    cleared = post_selection(
        url, {"revision": revision, "clear": True, "expected_id": selected["id"]}
    )
    assert cleared == {"selection": None}
    with urlopen(url + "api/state") as response:
        state = json.load(response)
    assert state["selection"] is None and state["active_selection"] is None
    assert state["pins"] == []
    selected = post_selection(url, payload)["selection"]
    return selected


def check_slice(report, expected):
    assert report["status"] == "checked", report.get("error")
    metrics = report["slice"]
    assert not report["stale"] and not metrics["stale"]
    assert metrics["objects_verified"] == 3 and not metrics["warning"]
    assert (metrics["grams"], metrics["estimated_time"], metrics["layers"]) == expected
    assert (metrics["wall_loops"], metrics["infill_percent"], metrics["layer_height_mm"]) == (
        3,
        12,
        0.16,
    )
    assert not report["collisions"]


@asynccontextmanager
async def viewer(state, browser_enabled):
    server, url = viewer_server(state)
    with server:
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            if browser_enabled:
                from playwright.async_api import async_playwright

                async with async_playwright() as pw:
                    browser = await pw.chromium.launch(
                        channel="chrome",
                        args=[
                            "--enable-unsafe-swiftshader",
                            "--use-angle=swiftshader",
                            "--disable-background-networking",
                        ],
                    )
                    page = await browser.new_page(
                        viewport={"width": 1440, "height": 1000}, locale="ru-RU"
                    )
                    errors = []
                    page.on("pageerror", lambda exc: errors.append(str(exc)))
                    await check_viewer_language(page, url)
                    await page.goto(url)
                    await page.locator("#canvas[data-revision]").wait_for()
                    yield url, page
                    assert not errors, errors
                    await browser.close()
            else:
                yield url, None
        finally:
            server.shutdown()


async def check_viewer_language(page, url):
    # Real browser languages and URL overrides exercise the same deployed HTML.
    for locale, query, lang in (
        ("en-US", "", "en"),
        ("fr-FR", "", "en"),
        ("ru-RU", "?lang=en", "en"),
        ("en-US", "?lang=ru", "ru"),
    ):
        other = await page.context.browser.new_page(
            viewport={"width": 320, "height": 740}, locale=locale
        )
        try:
            await other.goto(url + query)
            await other.locator("#canvas[data-revision]").wait_for(timeout=10000)
            ru = lang == "ru"
            assert await other.locator("html").get_attribute("lang") == lang
            assert await other.inner_text("#assemblyTab") == ("Сборка" if ru else "Assembly")
            assert await other.inner_text("#strokeValue") == ("0,00" if ru else "0.00")
            await other.click("#partsToggle")
            assert ("Крышка" if ru else "Cover") in await other.inner_text("#parts")
            await other.click("#partsToggle")
            await other.click("#resultsToggle")
            metrics = await other.inner_text("#comparison")
            assert ("4,29 г" if ru else "4.29 g") in metrics
            assert ("27 мин 20 с" if ru else "27m 20s") in metrics
            assert await other.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        finally:
            await other.close()


DETAILS = {
    "historyToggle": "pins",
    "checksToggle": "collisions",
    "resultsToggle": "comparison",
}


async def open_detail(page, toggle):
    content = DETAILS[toggle]
    if await page.locator("#" + content).is_hidden():
        await page.click("#" + toggle)
    await page.locator("#" + content).wait_for(state="visible")
    for other in DETAILS.values():
        if other != content:
            assert await page.locator("#" + other).is_hidden()


async def check_initial_controls(page):
    for control in (
        "assemblyTab",
        "fitTab",
        "partsToggle",
        "resetView",
        "stroke",
        "rest",
        "pressed",
        "historyToggle",
        "checksToggle",
        "resultsToggle",
        "collisionCount",
        "pinCount",
    ):
        assert await page.locator("#" + control).is_visible(), control
    assert await page.locator("#pinMode, #note, #savePin, #pinForm").count() == 0
    for content in ("parts", *DETAILS.values()):
        assert await page.locator("#" + content).is_hidden(), content
    # Opening one detail replaces the previous detail, including after closing it.
    for toggle in DETAILS:
        await open_detail(page, toggle)
    await page.click("#resultsToggle")
    assert all([await page.locator("#" + content).is_hidden() for content in DETAILS.values()])


async def choose_surface(page, x, y, label):
    # Fractions of the visible canvas for the two fixed test viewports. The
    # returned part ID and local coordinates independently verify the pick.
    await page.click("#resetView")
    canvas = page.locator("#canvas")
    box = await canvas.bounding_box()
    assert box
    async with page.expect_response("**/api/selection") as pending:
        await canvas.click(position={"x": x * box["width"], "y": y * box["height"]})
    response = await pending.value
    assert response.status == 200
    result = await response.json()
    selected = result["selection"]
    assert selected and not selected["stale"] and "note" not in selected
    await page.locator("#pinDescription").filter(has_text=label).wait_for(timeout=5000)
    await page.locator("#selectionLabel").filter(has_text=label).wait_for(timeout=5000)
    await page.locator("#marker").wait_for()
    return selected


async def drag_model(page):
    canvas = page.locator("#canvas")
    before = await canvas.screenshot()
    box = await canvas.bounding_box()
    assert box
    start = {"x": box["x"] + box["width"] * 0.45, "y": box["y"] + box["height"] * 0.5}
    await page.mouse.move(start["x"], start["y"])
    await page.mouse.down()
    await page.mouse.move(
        start["x"] + box["width"] * 0.08, start["y"] - box["height"] * 0.05, steps=4
    )
    await page.mouse.up()
    assert await canvas.screenshot() != before


async def check_quick_reselection(page, call):
    """A slow response to the first click must not overwrite the next one."""
    canvas = page.locator("#canvas")
    box = await canvas.bounding_box()
    received, release = asyncio.Event(), asyncio.Event()

    async def hold_first(route):
        received.set()
        await release.wait()
        await route.continue_()

    await page.route("**/api/selection", hold_first, times=1)
    try:
        await canvas.click(position={"x": box["width"] * 0.45, "y": box["height"] * 0.45})
        await asyncio.wait_for(received.wait(), timeout=5)
        await canvas.click(position={"x": box["width"] * 0.55, "y": box["height"] * 0.45})
        async with page.expect_response(
            lambda response: (
                response.url.endswith("/api/selection")
                and response.request.post_data_json["expected_id"] is not None
            ),
            timeout=5000,
        ) as pending:
            release.set()
        response = await pending.value
        point = (await response.json())["selection"]
        assert point["id"] != response.request.post_data_json["expected_id"]
        assert point["part_id"] == "key"
        await page.locator("#marker").wait_for(timeout=5000)
        assert (await call("play_status"))["active_selection"] == point
    finally:
        release.set()
    async with page.expect_response("**/api/selection") as pending:
        await page.keyboard.press("Escape")
    assert (await pending.value).status == 200
    await page.locator("#marker").wait_for(state="hidden")
    assert (await call("play_status"))["active_selection"] is None


async def check_narrow_selection(page, call):
    await page.emulate_media(color_scheme="dark")
    for width in (320, 440):
        await page.set_viewport_size({"width": width, "height": 760})
        await check_initial_controls(page)
        assert await page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    await page.click("#assemblyTab")
    selected = await choose_surface(page, 0.52, 0.45, "Крышка")
    assert selected["part_id"] == "key" and selected["scene"] == "assembly"
    status = await call("play_status")
    assert status["selection"] == selected and status["active_selection"] == selected
    assert status["pins"] == []
    await drag_model(page)
    after_drag = await call("play_status")
    assert after_drag["selection"] == selected and after_drag["active_selection"] == selected
    assert after_drag["pins"] == []
    assert await page.locator("#note, #savePin, #pinForm").count() == 0
    assert await page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    async with page.expect_response("**/api/selection") as pending:
        await page.click("#clearPin")
    response = await pending.value
    assert response.status == 200 and await response.json() == {"selection": None}
    await page.locator("#marker").wait_for(state="hidden")
    cleared = await call("play_status")
    assert cleared["selection"] is None and cleared["active_selection"] is None
    assert cleared["pins"] == [] and await page.inner_text("#pinCount") == "0"
    assert await page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    await page.emulate_media(color_scheme="light")
    await page.set_viewport_size({"width": 1440, "height": 1000})
    await page.click("#resetView")


async def check_viewer_theme(page):
    async def background():
        return await page.locator("body").evaluate("el => getComputedStyle(el).backgroundColor")

    theme = page.get_by_role("combobox", name="Тема оформления")
    assert await theme.input_value() == "auto"
    await page.emulate_media(color_scheme="light")
    light = await background()
    await page.emulate_media(color_scheme="dark")
    dark = await background()
    assert light != dark
    await theme.select_option("light")
    assert await background() == light
    await page.emulate_media(color_scheme="light")
    await theme.select_option("dark")
    await page.reload()
    await page.locator("#canvas[data-revision]").wait_for()
    assert await background() == dark
    await theme.select_option("auto")
    assert await background() == light


async def click_selection(page, call):
    await check_viewer_theme(page)
    await check_initial_controls(page)
    await check_quick_reselection(page, call)
    await check_narrow_selection(page, call)
    await drag_model(page)
    assert (await call("play_status"))["selection"] is None
    await page.click("#partsToggle")
    await page.locator("#hideKey").wait_for(state="visible")
    await page.click("#hideKey")
    assert await page.locator("#parts").is_hidden()
    await page.click("#partsToggle")
    assert not await page.get_by_role("checkbox", name="Крышка", exact=True).is_checked()
    await page.click("#partsToggle")
    await page.click("#pressed")
    assert await page.locator("#canvas").get_attribute("data-stroke-mm") == "5.5"
    await page.click("#fitTab")
    selected = await choose_surface(page, 0.596, 0.66, "Пробная ось")
    assert selected["part_id"] == "pin" and -10.85 <= selected["local_mm"][0] < -7.6
    canvas = page.locator("#canvas")
    marker = page.locator("#marker")
    before_zoom = await canvas.screenshot()
    start = await marker.bounding_box()
    await canvas.dispatch_event(
        "wheel",
        {
            "clientX": start["x"] + start["width"] / 2,
            "clientY": start["y"] + start["height"] / 2,
            "deltaY": -800,
        },
    )
    assert await canvas.screenshot() != before_zoom
    end = await marker.bounding_box()
    assert end and all(abs(start[key] - end[key]) < 2 for key in ("x", "y"))
    assert selected["world_mm"][0] > 100
    assert selected["source"].split(":")[0].endswith("v12b/design.py")
    status = await call("play_status")
    assert status["selection"] == selected and status["active_selection"] == selected
    assert status["pins"] == []
    return selected


async def run(client, project, browser_enabled):
    elapsed = []

    async def call(name):
        start = time.monotonic()
        result = await client.call_tool(name, {})
        assert not result.is_error, result
        data = result.structured_content or json.loads(result.content[0].text)
        if name == "rebuild_play":
            elapsed.append(round(time.monotonic() - start, 3))
            print(name, elapsed[-1], data["current"]["status"], flush=True)
        return data

    v12b = project / "v12b"
    first = (await call("rebuild_play"))["current"]
    check_slice(first, ("4.29", "27m 20s", "87"))
    assert first["diameters_mm"] == {"left": 8.16, "right": 8}
    assert first["plate"]["path"] == str(v12b / FIT)
    assert first["plate"]["changed_parts"] == []
    for stroke, height in zip(("0.0", "2.75", "5.5"), (38.54, 35.79, 33.04)):
        np.testing.assert_allclose(first["assembly_sizes_mm"][stroke], [68, 64, height])
    output = Path(first["slice"]["gcode"]).parent.parent
    async with viewer(PlayState(project, output / "play"), browser_enabled) as (url, page):
        selected = (
            await click_selection(page, call)
            if page
            else selection_from_mesh(url, first["revision"])
        )
        await iterate(call, v12b, first, selected, page, url)
        if (v12b / STAND).exists():
            assert "stand" not in first, first.get("stand")
            await check_stand(call, v12b, url, page)
    print(f"PASS — {len(elapsed)} MCP rebuilds {sum(elapsed):.3f}s, original SHA-256 unchanged")


async def check_stand(call, v12b, url, page):
    # Enlarge only the key pilot hole in the temporary fixture. Same outer bounds.
    source = v12b / "design.py"
    original = source.read_text()
    anchor = "q-=post(x,y,-1.28,pilot,6)"
    assert original.count(anchor) == 1
    source.write_text(original.replace(anchor, "q-=post(x,y,-1.28,pilot+.4,6)"))
    report = (await call("rebuild_play"))["current"]
    check_slice(report, ("4.29", "27m 21s", "87"))
    stand = report["stand"]
    assert stand["status"] == "checked", stand.get("error")
    plate, reference, sliced = stand["plate"], stand["baseline"], stand["slice"]
    assert plate["changed_parts"] == ["key"]
    assert reference["objects_verified"] == sliced["objects_verified"] == 6
    assert reference["config_sha256"] == sliced["config_sha256"]
    assert (reference["grams"], reference["estimated_time"], reference["layers"]) == (
        "34.15",
        "2h 4m 50s",
        "140",
    )
    assert not sliced["stale"] and not sliced["warning"]
    assert digest(v12b / STAND) == plate["source_sha256"]
    with zipfile.ZipFile(v12b / STAND) as template, zipfile.ZipFile(plate["path"]) as new:
        for member in template.namelist():
            if member == "3D/Objects/object_2.model":
                assert template.read(member) != new.read(member)
            elif member.startswith("3D/") or member == "Metadata/project_settings.config":
                assert template.read(member) == new.read(member)
    link = url + "api/stand/" + report["revision"]
    with urlopen(link) as response:
        assert response.read() == Path(plate["path"]).read_bytes()
    if page:
        await open_detail(page, "resultsToggle")
        await page.locator("#standDownload").wait_for()
        assert "34,15" in await page.inner_text("#standMetrics")
        async with page.expect_download() as downloaded:
            await page.click("#standDownload")
        assert digest(await (await downloaded.value).path()) == plate["sha256"]
    source.write_text(original)
    assert (await call("play_status"))["current"]["stand"]["slice"]["stale"]
    try:
        urlopen(link)
    except HTTPError as exc:
        assert exc.code == 409
    else:
        raise AssertionError("Stale Stand remained downloadable")
    if page:
        await page.locator("#standDownload").wait_for(state="detached")
    print("PASS — Stand reference, six placements, changed key, verified download and stale block")


async def iterate(call, v12b, first, selected, page, url):
    initial = await call("play_status")
    assert initial["selection"] == selected and initial["active_selection"] == selected
    assert initial["pins"] == []
    # Deterministic test edit. The live Codex trial is separate from this replay.
    source = v12b / "design.py"
    original = source.read_text()
    assert original.count("peg(8.16).r(z=180)") == 1
    source.write_text(original.replace("peg(8.16).r(z=180)", "peg(8.18).r(z=180)"))
    stale = await call("play_status")
    assert stale["stale"] and stale["current"]["slice"]["stale"]
    assert stale["selection"]["id"] == selected["id"] and stale["selection"]["stale"]
    assert stale["active_selection"] is None and stale["pins"] == []
    post_selection(
        url,
        {
            **{
                key: selected[key]
                for key in ("revision", "scene", "part_id", "triangle", "local_mm", "stroke_mm")
            },
            "expected_id": selected["id"],
        },
        409,
    )
    if page:
        await page.locator("#staleBanner").wait_for()
        await page.locator("#marker").wait_for(state="hidden")
        await page.locator("#selectionLabel").wait_for(state="hidden")
    result = await call("rebuild_play")
    changed = result["current"]
    check_slice(changed, ("4.29", "27m 21s", "87"))
    assert changed["diameters_mm"] == {"left": 8.18, "right": 8}
    assert changed["plate"]["changed_parts"] == ["pin"]
    assert changed["slice"]["config_sha256"] == first["slice"]["config_sha256"]
    assert result["selection"]["id"] == selected["id"] and result["selection"]["stale"]
    assert result["active_selection"] is None and result["pins"] == []
    assert result["previous"]["slice"]["stale"]
    with zipfile.ZipFile(v12b / FIT) as template, zipfile.ZipFile(changed["plate"]["path"]) as new:
        for member in (
            "Metadata/project_settings.config",
            "3D/3dmodel.model",
            "3D/Objects/object_1.model",
            "3D/Objects/object_3.model",
        ):
            assert template.read(member) == new.read(member)
        for rel in ET.fromstring(new.read("_rels/.rels")):
            assert rel.get("Target").lstrip("/") in new.namelist()
        model = new.read("3D/Objects/object_2.model")
        assert b'xmlns:p="' in model and b'xmlns:BambuStudio="' in model
    if page:
        await page.get_by_text("Ø 8,18 / Ø 8,00 мм").wait_for()
        await open_detail(page, "historyToggle")
        assert "устар" in (await page.inner_text("#selectionDetails")).lower()
        assert await page.locator("#pins .saved-pin").count() == 0
        assert await page.is_hidden("#marker")
        await open_detail(page, "resultsToggle")
        async with page.expect_download() as downloaded:
            await page.get_by_text("Скачать новый Fit.3mf").click()
        assert digest(await (await downloaded.value).path()) == changed["plate"]["sha256"]
    assembly = v12b / "test.py"
    good = assembly.read_text()
    assert good.count("g+1.96") == 1
    assembly.write_text(good.replace("g+1.96", "g+1.96-0.5"))
    assert (await call("play_status"))["stale"]
    bad = (await call("rebuild_play"))["current"]
    assert bad["status"] == "collision" and bad["slice"] is None
    hit = next(h for h in bad["collisions"] if h["pair"] == ["base", "key"])
    print(hit, flush=True)
    assert hit["onset_bracket_mm"] == [5, 5.05] and hit["peak_mm"] == 5.5
    assert abs(hit["max_mm3"] - 36.6381) < 0.001
    if page:
        await open_detail(page, "checksToggle")
        await page.locator(".collision-item").filter(has_text="Основание / Крышка").click()
        assert not await page.locator("#resultsPanel a").count()
        assert await page.inner_text("#strokeValue") == "5,05"
        assert "3,6639" in await page.inner_text("#currentHit")
        await page.click("#pressed")
        assert "36,6381" in await page.inner_text("#currentHit")
        image = np.array(Image.open(BytesIO(await page.locator("#canvas").screenshot())))
        assert ((image[:, :, 0] > 190) & (image[:, :, 1] < 65)).sum() > 100
    assembly.write_text(good)
    result = await call("rebuild_play")
    fixed = result["current"]
    check_slice(fixed, ("4.29", "27m 21s", "87"))
    assert fixed["slice"]["gcode"] != changed["slice"]["gcode"]
    assert fixed["geometry_sha256"] == changed["geometry_sha256"]
    assert result["previous"]["collisions"] == bad["collisions"]
    assert result["baseline"]["revision"] == first["revision"]
    assert digest(v12b / FIT) == first["plate"]["source_sha256"]
    if page:
        await page.locator("#collisionCount").filter(has_text="0").wait_for()
        await open_detail(page, "resultsToggle")
        assert "27 мин 21 с" in await page.inner_text("#comparison")
        print(
            "PASS — WebGL, direct selection, MCP handoff, drag, clear, live stale and collision fix"
        )


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_copy", type=Path)
    parser.add_argument("--browser", action="store_true", help="Exercise Chrome via Playwright")
    parser.add_argument("--stand", action="store_true", help="Also test the original Stand plate")
    args = parser.parse_args()
    source = args.project_copy.resolve(strict=True) / "v12b"
    inputs = (*INPUTS, STAND) if args.stand else INPUTS
    before = {name: digest(source / name) for name in inputs}
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary).resolve()
        project = root / "copy"
        (project / "v12b").mkdir(parents=True)
        for name in inputs:
            shutil.copyfile(source / name, project / "v12b" / name)
        # Permit a repeat using the lab copy after the single accepted Pin edit.
        # Only reset this specific change inside the temporary fixture.
        design = project / "v12b" / "design.py"
        code = design.read_text()
        if code.count("peg(8.18).r(z=180)") == 1:
            design.write_text(code.replace("peg(8.18).r(z=180)", "peg(8.16).r(z=180)"))
        params = StdioServerParameters(
            command=str(ROOT / "run.sh"),
            args=[str(project), "--play"],
            env={"BAMBU_LOOP_RUNTIME_DIR": str(root / "runtime")},
        )
        async with stdio_client(params) as (r, w):
            async with ClientSession(r, w, read_timeout_seconds=180) as client:
                await client.initialize()
                await run(client, project, args.browser)
    assert before == {name: digest(source / name) for name in inputs}


if __name__ == "__main__":
    asyncio.run(main())
