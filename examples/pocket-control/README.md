# Pocket Control

A small desktop control enclosure for trying the complete Bambu Loop workflow. The original CadQuery source creates a 64 × 44 mm faceplate, enclosure, display, knob, buttons and feet as eleven separate parts. The faceplate lifts along +Z for the sampled intersection check. The electronic parts are simplified geometric envelopes.

[Explore all three builds in your browser](https://0x12th.github.io/bambu-loop/) or follow the steps below to make your own edit in Codex.

## Prepare a project

You need macOS, Bambu Studio at its standard application path and uv. Start with a new checkout or skip the first two commands if you are already in the repository root.

```sh
git clone https://github.com/0x12th/bambu-loop.git
cd bambu-loop
uv sync --locked
uv venv --python 3.13 .runtime/cad
uv pip install --python .runtime/cad/bin/python cadquery==2.8.0
project="$HOME/bambu-loop-pocket-control"
.runtime/cad/bin/python examples/pocket-control/prepare_example.py "$project"
```

Choose a new destination directory. The helper copies the example source there and creates a reference `faceplate.3mf` with the installed Bambu Studio CLI. It explicitly selects the bundled A1 0.4 mm nozzle, 0.20 mm Standard, Generic PLA and Textured PEI presets. It keeps generated meshes, resolved presets and logs in the destination's ignored `.prepare/` directory. These are demonstration defaults. An existing print project retains its own saved profile during the ordinary Loop workflow.

## Make an edit

With the [Codex plugin](../../docs/plugin.md) installed, open the prepared copy and pass the CAD interpreter path in your first prompt.

```sh
codex -C "$project" "Use Bambu Loop to build this trusted Pocket Control example and open its viewer. Use the CadQuery interpreter at $PWD/.runtime/cad/bin/python."
```

Start with the unmodified model. The printed part is the faceplate. The knob, case and controls provide assembly geometry.

1. Click the knob in the local viewer and ask Codex to set `WIDE_KNOB = True` in the copy of `model.py`, leave `SERVICE_PANEL = False` and rebuild. The grip grows from 15 to 22 mm across. Both endpoints of the lift are clear. A collision between those endpoints blocks slicing.
2. Scrub the lift. The first sampled overlap is at 1.05 mm. At 2.60 mm the shared volume reaches 201.80 mm³. The surface shown in red at that position is the computed intersection.
3. Pick the faceplate and ask Codex to keep the larger knob, enable `SERVICE_PANEL` and rebuild. Leave the knob installed while testing the full 5.5 mm lift.
4. Compare the new **3MF** with the original baseline. The blocked build has no slice. Time and filament estimates depend on your version and presets.

The source includes both designs for repeatability. With the new panel, the opening radius is 11.6 mm. Keeping the original slots would merge the opening with the lowest vent. Fourteen rounded slots in two arcs give 85.24 mm² of nominal open area, up from 53.07 mm². This geometric comparison makes no prediction about airflow.

## Alternative setup with the checkout launcher

Use this route if you prefer the explicit assembly MCP tools. Keep both terminals on the same checkout runtime.

```sh
export BAMBU_LOOP_CAD_PYTHON="$PWD/.runtime/cad/bin/python"
./run.sh "$project" --assembly --viewer
```

Leave the viewer running. Follow the [CadQuery connection guide](../../docs/cadquery.md#open-the-viewer-and-connect-codex) to connect Codex to the same project and interpreter. Ask Codex to run `rebuild_assembly` before editing, then click a clear area of the faceplate and describe a change in chat.

Use the same sequence of edits above. In either setup the source change invalidates the old selection. Pick a fresh point in the new geometry before asking for the next change.

This folder contains source and display settings. The [browser demo](../../demo/) includes a separate recording of the example. Colours identify parts in the viewer and do not select print filaments. The intersection check samples 111 vertical positions over 5.5 mm. Printed dimensions, physical fit and operation still require a physical test.
