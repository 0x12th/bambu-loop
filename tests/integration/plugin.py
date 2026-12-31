"""Check an installed Codex plugin against a supplied Bambu 3MF without a model turn."""

import argparse
import asyncio
import json
import os
import shutil
import signal
import tempfile
from hashlib import sha256
from pathlib import Path

PLUGIN = "bambu-loop@bambu-loop"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


class AppServer:
    def __init__(self, process):
        self.process = process
        self.sequence = 0

    async def send(self, message):
        self.process.stdin.write((json.dumps(message) + "\n").encode())
        await self.process.stdin.drain()

    async def request(self, method, params):
        self.sequence += 1
        request_id = self.sequence
        await self.send({"id": request_id, "method": method, "params": params})
        while line := await self.process.stdout.readline():
            message = json.loads(line)
            if "method" in message:
                if "id" in message:
                    # The smoke test never approves requests or supplies credentials.
                    await self.send(
                        {
                            "id": message["id"],
                            "error": {"code": -32601, "message": "Unavailable during smoke test"},
                        }
                    )
                continue
            if message.get("id") == request_id:
                require("error" not in message, f"Codex rejected {method}")
                return message["result"]
        raise RuntimeError("Codex app-server exited before replying")


def structured(result):
    if result.get("structuredContent") is not None:
        return result["structuredContent"]
    text = next((c["text"] for c in result.get("content", []) if c.get("type") == "text"), None)
    require(text is not None, "The tool returned no structured result")
    return json.loads(text)


async def check(client, project, model, checksum):
    await client.request(
        "initialize",
        {
            "clientInfo": {"name": "bambu-loop-plugin-smoke", "version": "1.0"},
            "capabilities": {"experimentalApi": True},
        },
    )
    await client.send({"method": "initialized"})
    thread = (await client.request("thread/start", {"cwd": str(project), "ephemeral": True}))[
        "thread"
    ]["id"]
    servers = []
    cursor = None
    while True:
        page = await client.request(
            "mcpServerStatus/list", {"threadId": thread, "limit": 100, "cursor": cursor}
        )
        servers.extend(s for s in page["data"] if s.get("pluginId") == PLUGIN)
        cursor = page.get("nextCursor")
        if not cursor:
            break
    require(len(servers) == 1, f"Enable exactly one MCP server from {PLUGIN} in Codex")
    server = servers[0]
    require(not server.get("toolsError"), "The Bambu Loop plugin could not start its MCP server")
    require(server.get("runtimeStatus") == "connected", "The plugin MCP server is not connected")
    require(
        {"inspect_project", "slice_exact_3mf", "preview_exact_layer"} <= server["tools"].keys(),
        "The installed plugin is missing the required tools",
    )

    async def tool(name, arguments):
        result = await client.request(
            "mcpServer/tool/call",
            {"threadId": thread, "server": server["name"], "tool": name, "arguments": arguments},
        )
        require(not result.get("isError"), f"The plugin tool {name} failed")
        return result

    inspection = structured(await tool("inspect_project", {"path": str(model)}))
    require(inspection.get("sha256") == checksum, "Inspection SHA-256 differs from the input")
    sliced = structured(await tool("slice_exact_3mf", {"path": str(model)}))
    require(
        sliced.get("source_sha256") == checksum and sliced.get("unchanged"),
        "Slicing did not confirm the original SHA-256",
    )
    require(bool(sliced.get("plates")), "The slice returned no plates")
    plate = sliced["plates"][0]
    preview = await tool("preview_exact_layer", {"gcode_path": plate["gcode"], "layer": 1})
    require(
        any(c.get("type") == "image" for c in preview.get("content", [])),
        "The first-layer preview returned no image",
    )
    require(sha256(model.read_bytes()).hexdigest() == checksum, "The copied input changed")
    print(f"PASS — {PLUGIN}, connected MCP, inspection, real slice and layer image")
    print(f"Slice — {plate['estimated_time']}, {plate['grams']} g, {plate['layers']} layers")


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "model", type=Path, help="A Bambu Studio 3MF with an embedded print profile"
    )
    parser.add_argument("--timeout", type=int, default=240, help="Overall timeout in seconds")
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    source = args.model.resolve(strict=True)
    if not source.is_file() or source.suffix.lower() != ".3mf":
        parser.error("model must be an existing .3mf file")
    require(
        shutil.which("codex") is not None, "Install Codex CLI and configure the Bambu Loop plugin"
    )
    checksum = sha256(source.read_bytes()).hexdigest()
    with tempfile.TemporaryDirectory(prefix="bambu-loop-plugin-") as temporary:
        root = Path(temporary).resolve()
        project = root / "project"
        project.mkdir()
        model = project / "model.3mf"
        shutil.copyfile(source, model)
        with (root / "app-server.stderr").open("wb") as stderr:
            process = await asyncio.create_subprocess_exec(
                "codex",
                "app-server",
                "--stdio",
                cwd=project,
                env={**os.environ, "BAMBU_LOOP_RUNTIME_DIR": str(root / "runtime")},
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=stderr,
                limit=32 * 1024 * 1024,
                start_new_session=True,
            )
            try:
                async with asyncio.timeout(args.timeout):
                    await check(AppServer(process), project, model, checksum)
            finally:
                if process.returncode is None:
                    try:
                        os.killpg(process.pid, signal.SIGTERM)
                    except ProcessLookupError:
                        pass
                    try:
                        await asyncio.wait_for(process.wait(), 8)
                    except TimeoutError:
                        os.killpg(process.pid, signal.SIGKILL)
                        await process.wait()
    require(sha256(source.read_bytes()).hexdigest() == checksum, "The supplied input changed")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except TimeoutError:
        raise SystemExit("FAIL — Codex plugin smoke test timed out") from None
    except (RuntimeError, ValueError, OSError, KeyError) as error:
        message = str(error) if isinstance(error, RuntimeError) else type(error).__name__
        raise SystemExit(f"FAIL — {message}") from None
