# Bambu Loop

A local iteration workflow for Codex and Bambu Studio on macOS. Select a point on a 3D assembly, describe the change in chat, and let Codex edit the source. Loop rebuilds the scene, checks sampled intersections and compares fresh Bambu Studio slices while preserving the original print profile and layout.

The viewer, revision tracking and CAD rebuilds are an experimental MVP. Exact slicing is also available on its own for existing Bambu 3MF projects. Bambu Loop is an independent project with no affiliation to Bambu Lab or OpenAI.

## Start with an existing 3MF

You need macOS, Python 3.13, [uv](https://docs.astral.sh/uv/), Codex CLI and Bambu Studio installed at its standard application path.

```sh
git clone https://github.com/0x12th/bambu-loop.git
cd bambu-loop
uv sync --locked
```

Connect a specific directory containing your project to Codex. Replace the absolute paths with your checkout and project directory.

```sh
codex -C /absolute/path/to/3d-project \
  -c 'mcp_servers.bambu_loop.command="/absolute/path/to/bambu-loop/run.sh"' \
  -c 'mcp_servers.bambu_loop.args=["/absolute/path/to/3d-project"]' \
  -c 'mcp_servers.bambu_loop.startup_timeout_sec=30' \
  -c 'mcp_servers.bambu_loop.tool_timeout_sec=180'
```

Ask Codex to inspect a Bambu project, call `slice_exact_3mf`, and show a layer with `preview_exact_layer`. This path reads the original 3MF directly with the installed Bambu Studio CLI and checks that its SHA-256 stays unchanged. A geometry-only 3MF needs a print profile saved in Bambu Studio first.

## Select a point and edit through chat

For a supported assembly, open the local viewer beside the conversation. Click a surface, wait for the marker, and write a request such as “Make a 3 mm through-hole here and compare the new slice.” Codex reads the validated selection through MCP, edits the real Python source and requests a rebuild.

- [Connect a CadQuery assembly](docs/cadquery.md) through `loop.json`. This opt-in mode uses one trusted Python factory and one configured printable part.
- [Run the PLAY v12b workflow](docs/play.md) with its project-specific mechanism and Fit and Stand layouts.

The viewer requires a modern WebGL browser with CSS `light-dark()` and container-query support. English and Russian are selected from the browser language, with English as the fallback. Append `?lang=en` or `?lang=ru` to choose explicitly. The theme follows the system or your choice in the theme menu.

## What the loop checks

- Individual meshes and positions come from the rebuilt source. You can rotate, zoom, hide parts and inspect the configured motion.
- A selection carries the part ID, local and world coordinates, mechanism state, source location and geometry revision. Source changes make old selections visibly stale.
- Intersection volumes are checked at discrete positions. A reported first hit brackets a sampled transition. Short events can fall between samples.
- A successful rebuild compares dimensions, intersections, estimated print time, filament weight and layer count. Changed plates retain the supported original layout and embedded profile, which are checked against the baseline and effective G-code settings.
- Changed or missing inputs and outputs invalidate previous results. A failed slice cannot become the current verified result.

These are geometric and digital checks. Physical fit, force, play, print quality and the final diameter of a printed hole require physical validation. Inspect the result in Bambu Studio and start printing manually.

## Scope and local data

The ordinary MCP exposes [eight tools](docs/tools.md) for inspection, previews, exact slicing and separate experiments. CAD execution is enabled explicitly with `--assembly` or `--play`, and only trusted source should be used. Generic assembly mode currently supports a single printable object on a 256 × 256 mm plate and a configured vertical lift. Supported replacement layouts use translations without rotation, scaling or painting.

The MCP has read-only access to the selected source workspace. Codex edits the project copy with its own normal permissions. Runtime results go into the ignored `.runtime/` directory, separated by workspace. The launcher gives Studio isolated preferences and denies network access to the MCP process group. This scoped isolation is not a fully hardened security boundary. Select a narrow project directory and keep the viewer local.

No printer, cloud, camera or print-job tools are exposed. Models, printer settings and local logs are excluded from this repository.

## Development and evidence

```sh
uv run --locked ruff check
uv run --locked ruff format --check
uv run --locked pytest
```

[Verification](docs/verification.md) covers real CLI and browser integration tests using your own inputs. The repository keeps a normal Python package under `src/bambu_loop/` and pins dependencies in `uv.lock`.

Measured pilot reports are available in Russian. Their observations apply to the stated versions and inputs, and the private model files are not distributed.

- [PLAY edits and comparison with manual Codex + Bambu Studio](docs/play-pilot.md)
- [Second assembly and the 3 mm hole](docs/assembly-pilot.md)
- [Practical comparison with Agent 3D Workbench](docs/workbench-pilot.md)
- [Interaction references](docs/interaction-references.md) and [related workflows](docs/workflow-comparison.md)

Geometry and preview helpers use [unofficial-bambu-mcp](https://github.com/danielefinocchiaro/unofficial-bambu-mcp), pinned by commit in `pyproject.toml` and `uv.lock`. Its upstream repository is not copied into this checkout. `save_experiment` uses upstream serialization, which may change settings. Use `slice_exact_3mf` for comparisons against the original project.

## License

Copyright 2026 Bambu Loop contributors.

Bambu Loop is licensed under the [Apache License, Version 2.0](LICENSE). Third-party dependencies and external applications retain their own licenses.
