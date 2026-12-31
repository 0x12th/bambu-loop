# Pocket Control on GitHub Pages

[Open the interactive example](https://0x12th.github.io/bambu-loop/). Play the lift to find the first overlap. Switch panels at the same height and compare the two valid slices. The site uses the local viewer’s WebGL renderer and its actual mesh transforms. All requests stay on the static site. Codex, CAD execution, slicing and 3MF downloads belong to the [local workflow](../examples/pocket-control/).

## Preview and check

From the repository root, build into a dedicated directory and serve that directory alone.

```sh
python3 scripts/build_demo.py
python3 -m http.server 47613 --bind 127.0.0.1 --directory dist/site
```

Open [the preview](http://127.0.0.1:47613/). Add `?lang=ru` or `?lang=en` to override the browser locale. To run the browser checks, use Node.js and installed Chrome in another terminal.

```sh
npm install --prefix .runtime/site-tests --no-save playwright@1.65.1
NODE_PATH="$PWD/.runtime/site-tests/node_modules" node tests/integration/demo.cjs
```

The test exercises both languages, light and dark themes, the camera, first collision, peak overlay, successful lift and toolpath comparison at four viewport sizes. Pass the deployed URL as an argument to check the published site.

## What the recording contains

`pocket.json` contains the public assembly's binary STL geometry with empty headers, part colours, placement matrices and 111 lift samples from 0 to 5.5 mm. The second build replaces the knob, the third keeps it and replaces the faceplate. The recorded overlap volumes drive the slider plot. Red marks the actual Boolean surface at the peak. At other colliding positions orange identifies the knob.

Only the original and revised panels have slices. Both use the same profile and layout. Each has time, mass, layer count and layer 2 extrusion paths in millimetres. Each segment stores `[x1, y1, x2, y2]` relative to the centre of the plate. The strokes show centre lines. They do not measure extruded bead width.

## Reproduce the recording

Prepare the CadQuery interpreter as in the [example setup](../examples/pocket-control/README.md#prepare-a-project). From the repository root, use a fresh temporary directory for the three builds. Keep the same work directory and template throughout. The middle command should return exit code 1 because the panel is trapped. The exporter checks that specific failure and rejects missing or stale slices.

```sh
lab=$(mktemp -d)
export BAMBU_LOOP_RUNTIME_DIR="$lab/runtime"
export BAMBU_LOOP_CAD_PYTHON="$PWD/.runtime/cad/bin/python"
"$BAMBU_LOOP_CAD_PYTHON" examples/pocket-control/prepare_example.py "$lab/project"
./run.sh "$lab/project" --assembly --rebuild > "$lab/stock.json"
sed -i '' 's/WIDE_KNOB = False/WIDE_KNOB = True/' "$lab/project/model.py"
./run.sh "$lab/project" --assembly --rebuild > "$lab/jam.json" || test "$?" -eq 1
sed -i '' 's/SERVICE_PANEL = False/SERVICE_PANEL = True/' "$lab/project/model.py"
./run.sh "$lab/project" --assembly --rebuild > "$lab/fixed.json"
.venv/bin/python scripts/export_demo.py "$lab" --output "$lab/pocket.json"
```

Compare the fresh measurements with the published data. Duration can vary by Studio build or run. Update the documented estimates and browser checks together if publishing new data.

Only this public example is included. Keep runtime directories, local paths, private meshes, source 3MFs, raw G-code and printer settings out of the site.

## Publish an update

Pages serves the root of the separate `gh-pages` branch. Changes to `main` do not deploy automatically. After checking the preview, build from the reviewed checkout into a clean worktree for that branch.

```sh
git fetch origin gh-pages
git worktree add --detach ../bambu-loop-site origin/gh-pages
python3 scripts/build_demo.py ../bambu-loop-site
git -C ../bambu-loop-site status --short
git -C ../bambu-loop-site diff --stat
```

Review the files, commit the site changes there and push with `git -C ../bambu-loop-site push origin HEAD:gh-pages`. Verify the live URL before removing the worktree.
