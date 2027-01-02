# MCP tools and configuration

The default server exposes nine tools and executes no project source code.

| Tool | Purpose |
| --- | --- |
| `open_viewer` | Start or reuse the private live viewer and return its URL. Use `reset=true` to clear the comparison for an unrelated 3MF. |
| `inspect_project` | Read model objects, embedded settings and the input SHA-256. |
| `preview_plate` | Render the inspected geometry and layout. |
| `measure_object` | Measure geometry and an optional cross section. |
| `check_print_risks` | Report heuristics for adhesion or tall and narrow objects. |
| `slice_exact_3mf` | Slice the unchanged input with the installed Bambu Studio CLI and return its hash, time, filament weight, layer count and result paths. |
| `preview_exact_layer` | Render extrusion paths from generated G-code. Its preview assumes the A1's 256 × 256 mm bed. |
| `set_experiment_setting` | Change a permitted mechanical slicing setting in memory. |
| `save_experiment` | Export pending changes to a separate unsliced 3MF in the runtime directory. |

Start with `open_viewer`. The Codex skill opens the resulting URL in one visible right-hand browser panel. Other clients can display that same URL. Tool discovery alone opens no listening socket. A direct tool call also starts the viewer. Structured dictionary results carry `viewer_url` and an instruction for the host, while image results keep their PNG format. If the host cannot bind loopback the URL is null.

The viewer belongs to the MCP process and expires with it. Its launcher serves only loopback HTTP. The isolated 3MF worker answers requests over inherited pipes with the current state or a known geometry or path snapshot. It never accepts a path or a browser command. The first 3MF is the reference. Each inspection, experiment, slice or preview updates the same view. A changed input or generated G-code invalidates the displayed result until the next inspection or slice. Layer positions come from the G-code, with illustrative line widths.

Use `inspect_project` on a Bambu Studio 3MF. It reads embedded settings, model geometry and plate assignments directly. When matching system presets are available, the summary also shows differences from them. The file stays authoritative. Each inspection discards pending experiment edits. If the file changes on disk, inspect it again.

- **Geometry** — Choose an object by its 1-based ID or a unique name. Use `part` to measure a single component. Positions are local to the plate. The preview shows the model meshes and their assigned colours. It omits slicer modifiers and negative volumes and reports those omissions in the inspection warnings.
- **Measurements** — Set `z` in millimetres for a cross section. The wall check samples horizontal sections and gaps between boundary rings. It can miss narrow features. The risk check estimates bed contact and aspect ratio. Neither check establishes physical fit or adhesion.
- **Toolpaths** — Slice the original directly, then pass the returned G-code path to `preview_exact_layer`. The preview uses Bambu layer markers and draws extrusion paths, including tessellated XY arcs. It assumes a 256 × 256 mm bed and does not simulate firmware or deposited plastic.
- **Experiments** — Stage changes with `set_experiment_setting` and export with `save_experiment`. The export changes only the embedded project settings and their process override markers. Object and part overrides can still take precedence. Embedded G-code disqualifies a project from this export. Slice the separate file to verify its effective settings.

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
