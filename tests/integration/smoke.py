"""Integration smoke against an explicitly supplied real Bambu 3MF."""

import argparse
import asyncio
import json
import tempfile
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


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    parser.add_argument("--expected-grams")
    parser.add_argument("--expected-layers")
    args = parser.parse_args()
    model = args.model.resolve(strict=True)
    before = sha256(model.read_bytes()).hexdigest()
    async with stdio_client(
        StdioServerParameters(command=str(ROOT / "run.sh"), args=[str(model.parent)])
    ) as (r, w):
        async with ClientSession(r, w, read_timeout_seconds=180) as session:
            init = await session.initialize()
            assert init.server_info.name == "bambu-loop", init.server_info
            assert {t.name for t in (await session.list_tools()).tools} == TOOLS

            async def call(name, arguments):
                result = await session.call_tool(name, arguments)
                assert not result.is_error, result
                return result

            await call("inspect_project", {"path": str(model)})
            preview = await call("preview_plate", {"plate": 1})
            assert any(c.type == "image" for c in preview.content)
            result = await call("slice_exact_3mf", {"path": str(model)})
            data = result.structured_content or json.loads(result.content[0].text)
            assert data["unchanged"] and data["source_sha256"] == before
            plate = data["plates"][0]
            print(json.dumps({k: v for k, v in plate.items() if k != "gcode"}))
            if args.expected_grams is not None:
                assert plate["grams"] == args.expected_grams, plate
            if args.expected_layers is not None:
                assert plate["layers"] == args.expected_layers, plate
            layer = await call("preview_exact_layer", {"gcode_path": plate["gcode"], "layer": 1})
            assert any(c.type == "image" for c in layer.content)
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
