"""Integration smoke against an explicitly supplied real Bambu 3MF."""

import argparse
import asyncio
import json
import tempfile
import zipfile
from hashlib import sha256
from pathlib import Path

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

ROOT = Path(__file__).resolve().parents[2]
TOOLS = {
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


async def check_experiment(call, model, inspection):
    walls = "4" if str(inspection["original_settings"]["wall_loops"]) != "4" else "3"
    await call("set_experiment_setting", {"key": "wall_loops", "value": walls})
    saved = payload(await call("save_experiment", {"name": "test-walls"}))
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
    assert result["unchanged"] and str(result["wall_loops"]) == walls, result["wall_loops"]
    assert result["source_sha256"] == sha256(copy.read_bytes()).hexdigest()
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
                assert not result.is_error, result
                return result

            inspection = payload(await call("inspect_project", {"path": str(model)}))
            assert inspection["sha256"] == before
            first = next(p for p in inspection["summary"]["plates"] if p["objects"])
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
            assert data["unchanged"] and data["source_sha256"] == before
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
            if args.experiment:
                await check_experiment(call, model, inspection)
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
