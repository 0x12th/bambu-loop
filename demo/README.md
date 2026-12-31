# Pocket Control on GitHub Pages

[Open the interactive example](https://0x12th.github.io/bambu-loop/). The orange pin reveals a recorded edit. The site uses the local viewer’s WebGL renderer and its actual mesh transforms. All requests stay on the static site. Codex, CAD execution, slicing and 3MF downloads belong to the [local workflow](../examples/pocket-control/).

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

The test exercises both languages, light and dark themes, the marker, camera, lift, and toolpath colours at four viewport sizes. Pass the deployed URL as an argument to check the published site.

## What the recording contains

`pocket.json` holds the original public example’s binary STL geometry with empty headers, part colours, placement matrices, the original point and 111 lift samples. The second version replaces only the faceplate mesh. The two slices share the same profile and layout. Each has time, mass, layer count, overlap count and a set of layer 2 extrusion segments relative to the centre of the hole. Each segment stores `[x1, y1, x2, y2, isWall]` in millimetres. Stroke colours and widths help show the paths. The plot is a visual comparison of toolpath centre lines, not a bead-width measurement.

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
