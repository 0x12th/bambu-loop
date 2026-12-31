---
name: bambu-loop
description: Inspect and slice existing Bambu Studio 3MFs, preview real G-code, or edit a trusted CadQuery assembly at a point selected in Bambu Loop on macOS. Use for 3D model changes, collision checks and before/after slice comparisons.
---

# Bambu Loop

Use the project's language. Keep paths absolute. Work only in a narrow project directory or a trusted copy. Never submit a print, transfer a project off the Mac or change printer preferences.

## Existing 3MF

Use the plugin's `inspect_project` to read the embedded settings. Pass the original project to `slice_exact_3mf`. Confirm `unchanged`, compare SHA-256 with the inspection, and report only the returned plates. For a layer view use `preview_exact_layer` with that run's G-code path. A plate preview shows geometry only. Do not use `save_experiment` to establish a baseline. If the file is outside the workspace, have the user open its project folder in Codex.

## Trusted CadQuery project

If the user requests source work in a trusted copy containing `loop.json`, use the scripts beside this skill. Execute `bash /absolute/path/to/loop.sh /absolute/path/to/project --assembly FLAG` with exactly one flag below. Keep the same project and runtime for all steps. If an assembly MCP session is already connected, prefer its `assembly_status` and `rebuild_assembly` with the matching viewer.

- `--rebuild` executes the project's Python factory. Review the source and verify the user's trust before running it. Set `BAMBU_LOOP_CAD_PYTHON` to the absolute path of a separate Python environment with CadQuery. Establish the baseline before editing. The original source must match the template.
- `--viewer` starts the local viewer. Keep it running and open its loopback URL in Codex when available. Share that URL only with this user.
- `--selection` reads the current point without executing project code. For “here” or “здесь”, use only a non-stale `active_selection`. If missing, ask for a new click. Never use a previous Pin. A click alone is not an edit request.

Check the selected part and the actual source frame. Local coordinates are relative to the bounding box's bottom centre. World coordinates include lift. Only the configured part has a print plate. Make the requested change in the Python source, then rebuild. Inspect the JSON even on a nonzero exit. If stale, intersecting or unverified, explain why and withhold the download. Compare dimensions, sampled intersections, material, time and layers. Share the verified current plate path only. Distinguish the sampled geometry check from a physical test.
