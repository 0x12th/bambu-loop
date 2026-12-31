# MCP tools and configuration

The default server exposes eight tools and executes no project source code.

| Tool | Purpose |
| --- | --- |
| `inspect_project` | Read model objects, embedded settings and the input SHA-256. |
| `preview_plate` | Render the inspected geometry and layout. |
| `measure_object` | Measure geometry and an optional cross section. |
| `check_print_risks` | Report heuristics for adhesion or tall and narrow objects. |
| `slice_exact_3mf` | Slice the unchanged input with the installed Bambu Studio CLI and return its hash, time, filament weight, layer count and result paths. |
| `preview_exact_layer` | Render extrusion paths from generated G-code. Its preview assumes the A1's 256 × 256 mm bed. |
| `set_experiment_setting` | Change a permitted mechanical slicing setting in memory. |
| `save_experiment` | Save an experiment as a separate 3MF through upstream serialization. This can change settings. |

Use `inspect_project` before the stateful preview, measurement and experiment tools. Use `slice_exact_3mf` for comparison with the original project. `save_experiment` does not provide the profile-preservation guarantees of the iteration pipeline.

The opt-in [PLAY mode](play.md) adds `play_status` and `rebuild_play`. The opt-in [CadQuery mode](cadquery.md) adds `assembly_status` and `rebuild_assembly`. These modes execute trusted Python source on explicit rebuild calls. The status tools expose the latest acknowledged point through `active_selection`. A historical Pin is not an implicit edit request.

## Run from source

Use the checkout launcher to run with the full dependency lock or to connect a different MCP client. Install macOS Bambu Studio and uv first.

```sh
git clone https://github.com/0x12th/bambu-loop.git
cd bambu-loop
uv sync --locked
./run.sh /absolute/path/to/3d-project
```

The last command starts an MCP stdio server. A client normally starts it for you. To configure one Codex session without the plugin, replace the absolute paths below.

```sh
codex -C /absolute/path/to/3d-project \
  -c 'mcp_servers.bambu_loop.command="/absolute/path/to/bambu-loop/run.sh"' \
  -c 'mcp_servers.bambu_loop.args=["/absolute/path/to/3d-project"]' \
  -c 'mcp_servers.bambu_loop.startup_timeout_sec=30' \
  -c 'mcp_servers.bambu_loop.tool_timeout_sec=180'
```

## Project configuration

As an alternative to the command-line overrides, register the server in a trusted project's `.codex/config.toml`

```toml
[mcp_servers.bambu_loop]
command = "/absolute/path/to/bambu-loop/run.sh"
args = ["/absolute/path/to/3d-project"]
startup_timeout_sec = 30
tool_timeout_sec = 180
```

Use a dedicated source directory outside the runtime. Add the mode argument only after preparing the corresponding guide's input contract. A CadQuery connection also needs `BAMBU_LOOP_CAD_PYTHON` in the server's environment.

`run.sh` keeps results under the checkout's ignored `.runtime/workspaces/`, separated by source directory. The installed `bambu-loop` entry point defaults to `~/.local/state/bambu-loop/`. The viewer and MCP must use the same runtime root to share their selection and results.

The launcher looks for `/Applications/BambuStudio.app`. Set `BAMBU_STUDIO_EXE` and `BAMBU_STUDIO_RESOURCES` for another installation. `BAMBU_LOOP_RUNTIME_DIR` overrides the runtime root.
