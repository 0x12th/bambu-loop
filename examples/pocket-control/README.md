# Pocket Control

A small desktop control enclosure for trying the complete Bambu Loop workflow. The original CadQuery source creates a 64 × 44 mm faceplate, enclosure, display, knob, buttons and feet as eleven separate parts. The faceplate lifts along +Z for the sampled intersection check. The electronic parts are simplified geometric envelopes.

[Explore both versions in your browser](https://0x12th.github.io/bambu-loop/) or follow the steps below to make your own edit in Codex.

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

Once the baseline appears, click the faceplate just below the orange button. Wait for the marker.

> Make a 3 mm through-hole here and compare the new slice.

The hole is created by editing the Python source. There is no preset hole in the example. Compare the updated plate under **3MF**. In the recorded run only the faceplate changed, with a volume reduction of 16.96 mm³. The time estimate went from 17 min 49 s to 17 min 59 s. Your click, mesh tessellation and Studio version can change the result.

## Alternative setup with the checkout launcher

Use this route if you prefer the explicit assembly MCP tools. Keep both terminals on the same checkout runtime.

```sh
export BAMBU_LOOP_CAD_PYTHON="$PWD/.runtime/cad/bin/python"
./run.sh "$project" --assembly --viewer
```

Leave the viewer running. Follow the [CadQuery connection guide](../../docs/cadquery.md#open-the-viewer-and-connect-codex) to connect Codex to the same project and interpreter. Ask Codex to run `rebuild_assembly` before editing, then click a clear area of the faceplate and describe a change in chat.

For example, ask “Make a 3 mm through-hole here and compare the new slice.” Codex reads the selected point, edits `model.py` and rebuilds the actual geometry and print plate. Open **3MF** in the viewer to compare the freshly sliced versions and download the result.

This folder contains source and display settings. The [browser demo](../../demo/) includes a separate recording of the example. Colours identify parts in the viewer and do not select print filaments. The intersection check samples 111 vertical positions over 5.5 mm. Printed dimensions, physical fit and operation still require a physical test.
