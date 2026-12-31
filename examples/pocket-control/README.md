# Pocket Control

A small desktop control enclosure for trying the complete Bambu Loop workflow. The original CadQuery source creates a 64 × 44 mm faceplate, enclosure, display, knob, buttons and feet as eleven separate parts. The faceplate lifts along +Z for the sampled intersection check. The electronic parts are simplified geometric envelopes.

## Prepare a project

You need macOS, Bambu Studio at its standard application path and a checkout of Bambu Loop. Run from the repository root.

```sh
uv sync --locked
uv venv --python 3.13 .runtime/cad
uv pip install --python .runtime/cad/bin/python cadquery==2.8.0
project="$HOME/bambu-loop-pocket-control"
.runtime/cad/bin/python examples/pocket-control/prepare_example.py "$project"
```

Choose a new destination directory. The helper copies the example source there and creates a reference `faceplate.3mf` with the installed Bambu Studio CLI. It explicitly selects the bundled A1 0.4 mm nozzle, 0.20 mm Standard, Generic PLA and Textured PEI presets. It keeps generated meshes, resolved presets and logs in the destination's ignored `.prepare/` directory. These are demonstration defaults. An existing print project retains its own saved profile during the ordinary Loop workflow.

## Make an edit

```sh
export BAMBU_LOOP_CAD_PYTHON="$PWD/.runtime/cad/bin/python"
./run.sh "$project" --assembly --viewer
```

Leave the viewer running. Follow the [CadQuery connection guide](../../docs/cadquery.md#open-the-viewer-and-connect-codex) to connect Codex to the same project and interpreter. Ask Codex to run `rebuild_assembly` before editing, then click a clear area of the faceplate and describe a change in chat.

For example, ask “Make a 3 mm through-hole here and compare the new slice.” Codex reads the selected point, edits `model.py` and rebuilds the actual geometry and print plate. Open **3MF** in the viewer to compare the freshly sliced versions and download the result.

The repository contains only source and display settings for this example. Colours identify parts in the viewer and do not select print filaments. The intersection check samples 111 vertical positions over 5.5 mm. Printed dimensions, physical fit and operation still require a physical test.
