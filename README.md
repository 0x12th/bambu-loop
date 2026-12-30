# Bambu Loop

An experimental local MCP adapter for Codex and Bambu Studio on macOS. Inspect an existing Bambu 3MF, review its geometry and slicing settings, slice with the installed Bambu Studio CLI, inspect the real G-code, and keep iterations separate from the input model.

**Not an official Bambu Lab or OpenAI integration.** No printer, cloud, camera, or print-job tools are exposed. A future motion/annotation viewer is not integrated into this adapter yet.

## Setup

Requirements: macOS, Bambu Studio, Python 3.13 and [uv](https://docs.astral.sh/uv/).

```sh
uv sync --locked
```

Connect it to Codex for an explicit source workspace:

```sh
codex -C /absolute/path/to/3d-project \
  -c 'mcp_servers.bambu_loop.command="/absolute/path/to/bambu-loop/run.sh"' \
  -c 'mcp_servers.bambu_loop.args=["/absolute/path/to/3d-project"]' \
  -c 'mcp_servers.bambu_loop.startup_timeout_sec=30' \
  -c 'mcp_servers.bambu_loop.tool_timeout_sec=180'
```

Or register it in that project's trusted `.codex/config.toml`:

```toml
[mcp_servers.bambu_loop]
command = "/absolute/path/to/bambu-loop/run.sh"
args = ["/absolute/path/to/3d-project"]
startup_timeout_sec = 30
tool_timeout_sec = 180
```

Do not select your whole home directory. The configured source workspace is read-only to the server, paths are checked, and runtime outputs are separated by workspace under `.runtime/workspaces/` when launched with `run.sh`. The installed `bambu-loop /absolute/path/to/3d-project` command uses `~/.local/state/bambu-loop/` by default. Bambu Studio uses isolated preferences and bundled presets; networking is denied by the macOS sandbox. This is a scoped local tool, not a fully hardened security boundary. Do not expose it directly to the network.

## Tools

| Tool | Purpose |
| --- | --- |
| `inspect_project` | Read model objects and original embedded settings. |
| `preview_plate` | Render the inspected geometry and layout. |
| `measure_object` | Measure geometry and optional cross section. |
| `check_print_risks` | Flag potential adhesion or geometry risks (heuristic). |
| `slice_exact_3mf` | Call Bambu Studio on the original unchanged 3MF, without rearranging it. Return SHA-256, time, filament weight, layer count and result paths. |
| `preview_exact_layer` | Render actual extrusion paths from generated G-code; currently assumes A1's 256 × 256 mm bed. |
| `set_experiment_setting` | Adjust a limited set of mechanical settings in memory. |
| `save_experiment` | Write a separate 3MF; the upstream serialization may alter settings, so use the exact slicer for baseline comparisons. |

Example request: "Inspect this 3MF and compare the estimated printing time and filament weight, show layer 22, and do not edit the source file."

The MCP cannot establish physical fit, load, or actual print success. Review the output and start printing manually in Bambu Studio.

## Upstream

The geometry and preview helpers come from [unofficial-bambu-mcp](https://github.com/danielefinocchiaro/unofficial-bambu-mcp) (MIT), pinned by Git commit in `pyproject.toml` and `uv.lock`. No copy of the upstream repository is maintained here. The adapter deliberately exposes a smaller set of tools and performs exact CLI slicing instead of reserializing the original input. Personal models, logs, printer config and runtime outputs are not included.

## Structure

```text
src/bambu_loop/
  cli.py        # Prepare isolated runtime and start the MCP
  server.py     # Register only the eight supported tools
  workspace.py  # Validate filesystem scope
  project.py    # Inspect geometry and edit experimental settings
  slicing.py    # Exact Bambu Studio invocation and G-code preview
tests/
  unit/
  integration/
pyproject.toml
uv.lock
```

`run.sh` remains a compatibility launcher for existing project MCP configs.

## Verification

```sh
uv run --locked ruff check
uv run --locked ruff format --check
uv run --locked pytest
```

Run the MCP integration smoke test with an existing Bambu Studio 3MF:

```sh
uv run --locked python tests/integration/smoke.py /absolute/path/to/model.3mf
```

It checks the exposed tool set, geometry and G-code previews, real CLI slicing, rejection of out-of-workspace files, and input SHA-256 equality. Pass `--expected-grams` and `--expected-layers` for known baselines.
