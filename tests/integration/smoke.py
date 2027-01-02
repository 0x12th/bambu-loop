"""Integration smoke against an explicitly supplied real Bambu 3MF."""

import argparse
import asyncio
import base64
import http.client
import json
import math
import re
import struct
import tempfile
import zipfile
from hashlib import sha256
from pathlib import Path
from urllib.parse import quote, urlsplit

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

ROOT = Path(__file__).resolve().parents[2]
TOOLS = {
    "open_viewer",
    "inspect_project",
    "preview_plate",
    "measure_object",
    "check_print_risks",
    "slice_exact_3mf",
    "preview_exact_layer",
    "set_experiment_setting",
    "save_experiment",
}


def payload(result):
    return result.structured_content or json.loads(result.content[0].text)


def viewer_request(url, route="api/state", *, method="GET"):
    address = urlsplit(url)
    assert address.scheme == "http" and address.hostname == "127.0.0.1"
    assert address.port and not address.username and not address.password
    assert address.path.startswith("/") and address.path.endswith("/")
    assert not address.query and not address.fragment
    connection = http.client.HTTPConnection("127.0.0.1", address.port, timeout=15)
    try:
        connection.request(method, address.path + route, body=b"{}" if method == "POST" else None)
        response = connection.getresponse()
        return response.status, response.read()
    except (OSError, http.client.HTTPException):
        raise RuntimeError("The local viewer HTTP request failed") from None
    finally:
        connection.close()


def viewer_json(url, route="api/state"):
    status, data = viewer_request(url, route)
    assert status == 200, "The viewer did not return HTTP 200"
    return json.loads(data)


def viewer_state(url, expected_status):
    state = viewer_json(url)
    assert isinstance(state["revision"], str)
    assert state["status"] in {
        "waiting",
        "inspecting",
        "ready",
        "slicing",
        "sliced",
        "pending",
        "saved",
        "error",
        "stale",
    }
    assert state["status"] == expected_status, state["status"]
    assert isinstance(state["pending"], dict)
    focus = state["focus"]
    if focus is not None:
        assert isinstance(focus["plate"], int) and focus["plate"] > 0
        if "layer" in focus:
            assert isinstance(focus["layer"], int) and focus["layer"] > 0
    for model in (state["current"], state["baseline"]):
        if model is None:
            continue
        assert isinstance(model["name"], str) and Path(model["name"]).name == model["name"]
        assert re.fullmatch(r"[a-f0-9]{64}", model["sha256"])
        for key in ("printer", "process"):
            assert model[key] is None or isinstance(model[key], str)
        assert isinstance(model["warnings"], list)
        assert all(isinstance(warning, str) for warning in model["warnings"])
        assert isinstance(model["plates"], list)
        for plate in model["plates"]:
            assert isinstance(plate["plate"], int) and plate["plate"] > 0
            assert isinstance(plate["name"], str)
            for key in ("scene", "paths", "estimated_time", "grams"):
                assert plate[key] is None or isinstance(plate[key], str)
            assert isinstance(plate["heights"], list)
            assert all(isinstance(z, (int, float)) and math.isfinite(z) for z in plate["heights"])
    return state


def check_scene(url, plate):
    assert plate["scene"], "The inspected plate has no geometry asset"
    scene = viewer_json(url, "api/scene/" + quote(plate["scene"], safe=""))
    assert scene["meshes"] and scene["parts"]
    for mesh in scene["meshes"].values():
        stl = base64.b64decode(mesh["stl"], validate=True)
        assert len(stl) >= 84 and len(stl) == 84 + 50 * struct.unpack_from("<I", stl, 80)[0]
    for part in scene["parts"].values():
        assert isinstance(part["name"], str) and part["mesh"] in scene["meshes"]
        assert len(part["matrix"]) == 16 and all(math.isfinite(x) for x in part["matrix"])
        assert re.fullmatch(r"#[0-9a-f]{6}", part["color"])


def check_paths(url, plate, output):
    assert plate["paths"], "The sliced plate has no toolpath asset"
    layers = viewer_json(url, "api/paths/" + quote(plate["paths"], safe=""))
    assert len(layers) == len(plate["heights"]) == int(output["layers"])
    nonempty = False
    for layer in layers:
        raw = base64.b64decode(layer, validate=True)
        assert len(raw) % 16 == 0
        nonempty |= bool(raw)
        assert all(math.isfinite(x) for values in struct.iter_unpack("<4f", raw) for x in values)
    assert nonempty, "All viewer toolpath layers are empty"
    assert plate["estimated_time"] == output["estimated_time"]
    assert plate["grams"] == output["grams"]


def check_http_boundaries(url):
    for route in (
        "../../etc/passwd",
        "api/scene/../../etc/passwd",
        "api/paths/%2Fetc%2Fpasswd",
        "api/scene/" + "0" * 64,
        "api/paths/" + "0" * 64,
        "plate_1.gcode",
    ):
        status, _ = viewer_request(url, route)
        assert status in {400, 403, 404}, "The viewer served an unlisted asset"
    for route in ("api/state", "api/selection", "api/pins"):
        status, _ = viewer_request(url, route, method="POST")
        assert status in {403, 404, 405}, "The project viewer accepted a POST request"


async def check_experiment(call, model, inspection, url, baseline):
    walls = "4" if str(inspection["original_settings"]["wall_loops"]) != "4" else "3"
    await call("set_experiment_setting", {"key": "wall_loops", "value": walls})
    pending = viewer_state(url, "pending")
    assert str(pending["pending"]["wall_loops"]) == walls
    saved = payload(await call("save_experiment", {"name": "test-walls"}))
    assert saved["viewer_url"] == url, "Experiment export opened a different viewer"
    viewer_state(url, "saved")
    copy = Path(saved["saved"])
    assert copy != model and saved["unchanged"] and saved["requires_reslice"]
    settings = "Metadata/project_settings.config"
    with zipfile.ZipFile(model) as original, zipfile.ZipFile(copy) as experiment:
        assert original.namelist() == experiment.namelist()
        for key in original.namelist():
            if key != settings:
                assert original.read(key) == experiment.read(key), key
        old, new = (json.loads(z.read(settings)) for z in (original, experiment))
        assert {k for k in old if old[k] != new[k]} <= {
            "wall_loops",
            "different_settings_to_system",
        }
        assert str(new["wall_loops"]) == walls
    result = payload(await call("slice_exact_3mf", {"path": str(copy)}))
    assert result["viewer_url"] == url, "Experiment slicing opened a different viewer"
    assert result["unchanged"] and str(result["wall_loops"]) == walls, result["wall_loops"]
    assert result["source_sha256"] == sha256(copy.read_bytes()).hexdigest()
    state = viewer_state(url, "sliced")
    assert state["baseline"] == baseline, "The experiment replaced the original viewer baseline"
    assert state["current"]["name"] == copy.name
    assert state["current"]["sha256"] == result["source_sha256"] != baseline["sha256"]
    for output in result["plates"]:
        number = int(re.fullmatch(r"plate_(\d+)\.gcode", Path(output["gcode"]).name)[1])
        plate = next(p for p in state["current"]["plates"] if p["plate"] == number)
        check_paths(url, plate, output)
    print(f"PASS — separate experiment, unchanged geometry and layout, Studio used {walls} walls")


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    parser.add_argument("--expected-grams")
    parser.add_argument("--expected-layers")
    parser.add_argument("--expected-time")
    parser.add_argument("--experiment", action="store_true", help="Also slice a wall-count variant")
    args = parser.parse_args()
    model = args.model.resolve(strict=True)
    before = sha256(model.read_bytes()).hexdigest()
    with tempfile.TemporaryDirectory() as runtime:
        await verify(model, before, runtime, args)


async def verify(model, before, runtime, args):
    async with stdio_client(
        StdioServerParameters(
            command=str(ROOT / "run.sh"),
            args=[str(model.parent)],
            env={"BAMBU_LOOP_RUNTIME_DIR": runtime},
        )
    ) as (r, w):
        async with ClientSession(r, w, read_timeout_seconds=180) as session:
            init = await session.initialize()
            assert init.server_info.name == "bambu-loop", init.server_info
            assert {t.name for t in (await session.list_tools()).tools} == TOOLS

            async def call(name, arguments):
                result = await session.call_tool(name, arguments)
                assert not result.is_error, f"The MCP tool {name} failed"
                return result

            opened = payload(await call("open_viewer", {}))
            url = opened["viewer_url"]
            assert isinstance(url, str), "The viewer URL is unavailable"
            waiting = viewer_state(url, "waiting")
            assert waiting["current"] is None and waiting["baseline"] is None
            assert waiting["focus"] is None and waiting["pending"] == {}
            inspection = payload(await call("inspect_project", {"path": str(model)}))
            assert inspection["viewer_url"] == url, "Inspection opened a different viewer"
            assert inspection["sha256"] == before
            ready = viewer_state(url, "ready")
            assert ready["current"]["name"] == model.name
            assert ready["current"]["sha256"] == before
            first = next(p for p in inspection["summary"]["plates"] if p["objects"])
            check_scene(
                url, next(p for p in ready["current"]["plates"] if p["plate"] == first["plate"])
            )
            obj = first["objects"][0]
            measurements = payload(await call("measure_object", {"object": str(obj["id"])}))
            assert measurements["name"] == obj["name"]
            assert all(
                abs(a - b) <= 0.051
                for a, b in zip(measurements["size_mm"], obj["size_mm"], strict=True)
            )
            await call("check_print_risks", {"plate": first["plate"]})
            preview = await call("preview_plate", {"plate": first["plate"]})
            assert any(c.type == "image" for c in preview.content)
            result = await call("slice_exact_3mf", {"path": str(model)})
            data = payload(result)
            assert data["viewer_url"] == url, "Slicing opened a different viewer"
            assert data["unchanged"] and data["source_sha256"] == before
            state = viewer_state(url, "sliced")
            assert state["current"]["sha256"] == before
            baseline = state["current"]
            for output in data["plates"]:
                number = int(re.fullmatch(r"plate_(\d+)\.gcode", Path(output["gcode"]).name)[1])
                check_paths(
                    url, next(p for p in state["current"]["plates"] if p["plate"] == number), output
                )
            plate = data["plates"][0]
            print(json.dumps({k: v for k, v in plate.items() if k != "gcode"}))
            if args.expected_grams is not None:
                assert plate["grams"] == args.expected_grams, plate
            if args.expected_layers is not None:
                assert plate["layers"] == args.expected_layers, plate
            if args.expected_time is not None:
                assert plate["estimated_time"] == args.expected_time, plate
            layer = await call("preview_exact_layer", {"gcode_path": plate["gcode"], "layer": 1})
            assert any(c.type == "image" for c in layer.content)
            number = int(re.fullmatch(r"plate_(\d+)\.gcode", Path(plate["gcode"]).name)[1])
            assert viewer_state(url, "sliced")["focus"] == {"plate": number, "layer": 1}
            last_layer = int(plate["layers"])
            if last_layer > 1:
                preview = await call(
                    "preview_exact_layer", {"gcode_path": plate["gcode"], "layer": last_layer}
                )
                assert any(c.type == "image" for c in preview.content)
                assert viewer_state(url, "sliced")["focus"] == {
                    "plate": number,
                    "layer": last_layer,
                }
            assert payload(await call("open_viewer", {}))["viewer_url"] == url
            check_http_boundaries(url)
            if args.experiment:
                await check_experiment(call, model, inspection, url, baseline)
            with tempfile.TemporaryDirectory() as tmp:
                outside = Path(tmp) / "outside.3mf"
                # The same valid project must fail specifically at the workspace
                # boundary, not because a parser happened to reject a broken file.
                outside.write_bytes(model.read_bytes())
                blocked = await session.call_tool("inspect_project", {"path": str(outside)})
                assert blocked.is_error, blocked
                assert "configured workspace" in blocked.content[0].text
                assert str(outside) not in blocked.content[0].text
    assert sha256(model.read_bytes()).hexdigest() == before
    print("PASS: MCP tools, exact slice, image previews, workspace boundary, unchanged input")


if __name__ == "__main__":
    asyncio.run(main())
