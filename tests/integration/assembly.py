"""Replay a trusted, single-part edit against a real CadQuery assembly and Bambu plate."""

import argparse
import asyncio
import base64
import json
import os
import shutil
import tempfile
from pathlib import Path

import numpy as np
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from bambu_loop.assembly import AssemblyState
from bambu_loop.play_state import digest

ROOT = Path(__file__).resolve().parents[2]


async def replay(client, project, runtime, edited):
    async def call(name):
        response = await client.call_tool(name, {})
        assert not response.is_error, response.content
        return response.structured_content or json.loads(response.content[0].text)

    before = (await call("rebuild_assembly"))["current"]
    assert before["status"] == "checked" and not before["plate"]["changed_parts"], before.get(
        "error"
    )
    (root,) = (runtime / "workspaces").iterdir()
    state = AssemblyState(project, root / "output" / "assembly")
    config = state.config()
    part = config["part"]
    scene = json.loads(state.scene(before["revision"]))
    stl = base64.b64decode(scene["meshes"][part]["stl"])
    # The source change is supplied by the caller. Exercise the selection
    # handoff independently, without pretending a scripted click chose that edit.
    triangle = np.frombuffer(stl, "<f4", 9, 96).reshape(3, 3).astype(float)
    pin = state.select(
        dict(
            part_id=part,
            local_mm=triangle.mean(axis=0).tolist(),
            triangle=0,
            scene="assembly",
            stroke_mm=0,
            revision=before["revision"],
            expected_id=None,
        )
    )
    assert (await call("assembly_status"))["active_selection"] == pin
    shutil.copyfile(edited, state.source(config["source"]))
    status = await call("assembly_status")
    assert status["active_selection"] is None and status["selection"]["stale"]
    assert status["stale"] and status["current"]["slice"]["stale"]

    result = await call("rebuild_assembly")
    after = result["current"]
    assert after["status"] == "checked" and not after["collisions"], after.get("error")
    assert after["plate"]["changed_parts"] == [part]
    assert before["revision"] != after["revision"] and result["selection"]["stale"]
    assert result["active_selection"] is None and result["previous"]["slice"]["stale"]
    assert before["slice"]["config_sha256"] == after["slice"]["config_sha256"]
    assert before["slice"]["archive"] != after["slice"]["archive"]
    for field in ("profile_sha256", "layout_sha256", "source_sha256"):
        assert before["plate"][field] == after["plate"][field]
    rebuilt = json.loads(state.scene(after["revision"]))
    assert scene["meshes"].keys() == rebuilt["meshes"].keys()
    assert [k for k, m in scene["meshes"].items() if m != rebuilt["meshes"][k]] == [part]
    assert (
        state.plate_download(after["revision"], "Plate")
        == Path(after["plate"]["path"]).read_bytes()
    )
    print(
        "PASS",
        part,
        before["slice"]["estimated_time"],
        "->",
        after["slice"]["estimated_time"],
        "samples",
        after["check"]["samples"],
    )


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("edited", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp).resolve()
        source = AssemblyState(args.reference.resolve(), root / "unused")
        original = source.hashes()
        edited_hash = digest(args.edited)
        project, runtime = root / "project", root / "runtime"
        for key in original:
            dest = project / key
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source.source(key), dest)
        params = StdioServerParameters(
            command=str(ROOT / "run.sh"),
            args=[str(project), "--assembly"],
            env={
                "BAMBU_LOOP_RUNTIME_DIR": str(runtime),
                "BAMBU_LOOP_CAD_PYTHON": os.environ["BAMBU_LOOP_CAD_PYTHON"],
            },
        )
        async with stdio_client(params) as (r, w):
            async with ClientSession(r, w, read_timeout_seconds=400) as client:
                await client.initialize()
                await replay(client, project, runtime, args.edited)
        assert original == source.hashes() and edited_hash == digest(args.edited)


if __name__ == "__main__":
    asyncio.run(main())
