# Verification

Run these commands from the repository root. Unit tests use generated fixtures. The [static demo test](../demo/README.md) runs without a slicer. The local slicing tests require macOS, Bambu Studio and suitable inputs. You can generate the [Pocket Control example](../examples/pocket-control/) locally for the 3MF and plugin checks. The measured pilots used Bambu Studio 02.09.02.65. Slice estimates can vary with the installed version.

```sh
uv run --locked ruff check
uv run --locked ruff format --check
uv run --locked pytest
```

## Installed Codex plugin

[Install the plugin](plugin.md), then run the test with an existing Studio project. This command works with the Pocket Control reference if you used the default example directory.

```sh
uv run --locked python tests/integration/plugin.py "$HOME/bambu-loop-pocket-control/faceplate.3mf"
```

The test starts an ephemeral Codex app-server thread without a model turn. It verifies the plugin ID and connection, inspects a temporary copy, slices it with Studio, checks the first-layer image and compares SHA-256 hashes. It does not submit a print.

## Direct MCP connection

Run the MCP integration smoke test with an existing Bambu Studio 3MF

```sh
uv run --locked python tests/integration/smoke.py /absolute/path/to/model.3mf
```

It checks the exposed tool set, object measurements, geometric risk reporting, both previews, real CLI slicing, rejection of out-of-workspace files and SHA-256 equality. The output lives in a temporary directory. Add `--experiment` for an unsliced project to exercise all nine tools. It changes the wall count in a new 3MF, checks that the rest of the archive retains its content and verifies the new wall count with a second Studio slice.

To check automatic updates in a single document, use two distinct Studio projects for the same part with Chrome and Playwright installed. The test makes temporary copies. It checks rotation, layer selection, comparison by Z, a 320 px viewport, both themes, stale data and reset. Set `PROJECT_SHOTS` to a private screenshot directory if needed.

```sh
node tests/integration/project.cjs /absolute/path/to/original.3mf /absolute/path/to/variant.3mf
```

For a known reference, pin the expected estimates. The example below uses the PLAY Fit reference. Estimates can change between Studio releases.

```sh
uv run --locked python tests/integration/smoke.py /absolute/path/to/PLAY_v12b_01_Fit.3mf \
  --expected-grams 4.29 --expected-layers 87 --expected-time '27m 20s' --experiment
```

For the PLAY checks, use a trusted v12b copy and the same Bambu Studio version as the pilot. The test copies only the three inputs into a temporary directory, including when repeating after the tested 8.18 mm edit. It calls the actual MCP four times to rebuild and runs Bambu CLI on the three collision-free revisions. The scripted source edits make the replay deterministic. The live Codex trial is documented separately.

```sh
uv run --locked python tests/integration/play.py /absolute/path/to/project-copy
uv run --locked --with playwright==1.66.1 python tests/integration/play.py /absolute/path/to/project-copy --browser
```

The second command uses installed Chrome and an ephemeral Playwright dependency. It checks camera rotation, visibility, direct surface selection, clearing, live invalidation and refresh, the collision overlay and the downloaded project's SHA-256. It also checks system and manual themes, Russian and English browser locales, English fallback, URL overrides and the layout at 320 pixels.

Append `--stand` to either command for an additional rebuild using a copy of the original Stand plate and the standard v12b key. The test widens a pilot hole only in the temporary key, verifies six placements and unchanged profile and layout, checks the Stand download and confirms that a subsequent source edit blocks the old file.

## CadQuery assembly replay

Prepare the unchanged reference directory described in the [CadQuery guide](cadquery.md) and a separate edited Python file. Set `BAMBU_LOOP_CAD_PYTHON` to the interpreter containing CadQuery.

```sh
uv run --locked python tests/integration/assembly.py /absolute/path/to/reference /absolute/path/to/edited.py
```

This test copies its inputs into a temporary workspace, builds both revisions through MCP and the real CLI, and verifies selection handoff, invalidation, the single changed part, profile, layout, effective G-code settings and the downloaded archive. It replays the supplied source edit. It does not launch a new coding agent or infer an edit from its test point.
