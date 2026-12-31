# Connect a CadQuery assembly

Use this opt-in mode to connect a trusted Python assembly, one printable part and an existing Bambu Studio project. Run it on a copy of your source. The repository does not include personal CAD projects or printer profiles.

## Supported input

The project contains one Python source file with a no-argument factory. The factory returns an iterable of `(name, shape)` pairs, with unique part names and valid CadQuery shapes containing one closed solid each. Shapes must use world coordinates in millimetres. At least two parts are required. Imports must be available in the separate CAD interpreter. Adjacent project modules and data files are not copied into the worker.

The configured printable part needs a Bambu project with one printable object on one 256 × 256 mm plate. The initial shape must match the template. The supported layout uses translation without rotation or scaling and has no painting. Create a separate workspace for a different configured part or template.

Save a geometry-only 3MF as a separate project in Bambu Studio first. Explicitly choose the printer, process, filament and placement. Subsequent comparisons use that saved project as the reference.

An example project layout is

```text
project-copy/
  loop.json
  src/models.py
  cover.3mf
```

Create `loop.json` at the root of the copy

```json
{
  "title": "Assembly",
  "source": "src/models.py",
  "factory": "assembly",
  "part": "cover",
  "template": "cover.3mf",
  "lift_mm": 5.5,
  "labels": {"cover": "Cover"},
  "colors": {"cover": "#F7EEDC"}
}
```

All paths are relative to the project root. `factory` names the function in the source file, and `part` matches a returned part name. `labels` is optional and supplies display names without changing IDs.

The optional `colors` map sets viewer colors by part ID in `#RRGGBB` format. Unspecified parts use the default palette. This leaves sliced filament settings unchanged. Set these options before the first rebuild, as the baseline records the entire configuration.

`lift_mm` prescribes movement of the selected part along world +Z from its initial position. It accepts 0.05–50 mm in 0.05 mm steps. This is a geometric test path supplied by the configuration. Loop does not infer a joint or physical mechanism from the shapes. It checks all part pairs, including stationary pairs, with no excluded pairs in this mode.

## Install the optional CAD environment

From the Bambu Loop checkout, prepare a separate interpreter for trusted CAD execution

```sh
uv sync --locked
uv venv --python 3.13 .runtime/cad
uv pip install --python .runtime/cad/bin/python cadquery==2.8.0
```

The main Python package does not install CadQuery. `BAMBU_LOOP_CAD_PYTHON` selects the optional interpreter. Input hashes cover the Python source, `loop.json` and template. Use a new workspace when changing the CAD environment because its installed packages are not part of those hashes.

## Open the viewer and connect Codex

From the checkout, start the viewer

```sh
project=/absolute/path/to/trusted-copy
./run.sh "$project" --assembly --viewer
```

Open its local URL in the Codex browser panel or a WebGL browser. The viewer reads rebuild results and saves selections. Leave this terminal running.

In another terminal, from the same Bambu Loop checkout, start Codex with the same project directory

```sh
project=/absolute/path/to/trusted-copy
codex -C "$project" \
  -c "mcp_servers.bambu_loop.command=\"$PWD/run.sh\"" \
  -c "mcp_servers.bambu_loop.args=[\"$project\",\"--assembly\"]" \
  -c "mcp_servers.bambu_loop.env.BAMBU_LOOP_CAD_PYTHON=\"$PWD/.runtime/cad/bin/python\"" \
  -c 'mcp_servers.bambu_loop.tool_timeout_sec=400'
```

The viewer and MCP must use the same local account, workspace and runtime root. Both launchers use the checkout's ignored `.runtime/` by default. If overriding `BAMBU_LOOP_RUNTIME_DIR`, use the same value in both processes.

For a single build without starting an MCP session, set `BAMBU_LOOP_CAD_PYTHON` to the absolute path of the CadQuery interpreter and run `./run.sh "$project" --assembly --rebuild`. This executes the trusted factory under the same sandbox and writes the comparison to stdout as JSON. An intersection, a stale result or a failed slice gives a nonzero exit status. The viewer can stay open.

## Complete an iteration

1. Ask Codex to call `rebuild_assembly` on the unmodified source. The first accepted build must match the template and establishes the baseline. This call executes a snapshot of the trusted Python source.
2. Rotate or zoom the assembly, hide parts as needed and click a visible surface. Wait for the acknowledged marker, then describe the change in ordinary chat. A click alone does not start an agent turn.
3. Codex calls `assembly_status` and uses `active_selection` to resolve “here”. It contains the part ID, triangle, geometry and input hashes, source file, factory line, lift and local and world coordinates. If it is absent or stale, select the location again before editing.
4. Codex edits the source in your copy and calls `rebuild_assembly`. The viewer refreshes the geometry and makes the old selection visibly stale. Intersections block a new slice. A slicing failure leaves geometry available with no current verified slice.
5. Open **3MF** to compare dimensions, sampled intersections, print time, filament weight and layers. Download the checked project and review it in Bambu Studio.

Local mesh coordinates use the centre of the bottom face of the part's bounding box as the origin. World coordinates include the part placement and current lift. The source may define a different local frame, so the agent must account for that when editing. The source line points to the assembly factory.

For a read-only selection check outside an MCP session, run

```sh
./run.sh "$project" --assembly --selection
```

## Display and validation limits

The viewer chooses English or Russian from the browser language, with English as fallback. Append `?lang=en` or `?lang=ru` to choose explicitly. Custom part labels stay as supplied by the project. The theme follows the system or your choice in the theme menu and is remembered for the current tab.

Mesh export uses a 0.035 mm linear tolerance and a 0.12 radian angular tolerance. The intersection check samples motion in 0.05 mm steps and reports volumes at or above 0.0005 mm³. Small events can fall between positions or below the threshold. This does not establish physical clearance, forces, stiffness or print quality. Display colours identify parts and do not change filament settings.

The [assembly replay test](verification.md#cadquery-assembly-replay) verifies the MCP and real slicer using a supplied source edit. The [second assembly report](assembly-pilot.md) records a live browser-to-Codex trial and its measurement limits.
