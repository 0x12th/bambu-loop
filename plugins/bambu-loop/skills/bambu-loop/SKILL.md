---
name: bambu-loop
description: Use whenever Bambu Loop is invoked or used, including «бамбу луп», any 3MF inspection, print optimization, G-code preview, before/after comparison, or trusted CadQuery and PLAY edits. Immediately display the live viewer on the right in Codex.
---

# Bambu Loop

Use the project's language. Work in a narrow project directory or trusted copy. Keep paths absolute. Never submit a print, transfer a project off the Mac or change printer preferences.

## Show the live viewer first

Open it without waiting for a separate request to see the model. Skip the UI only for a headless client or if the user opted out.

1. For a 3MF or a connected PLAY or assembly MCP session, call `open_viewer` immediately, before analysis or slicing. Use the connected server for the requested mode. For a trusted CadQuery copy with only the default project MCP, start the **assembly viewer** below instead, before rebuilding. Do not start both viewers.
2. Immediately call `open_in_codex` from the Codex app tools with `{"placement":"right","target":{"type":"browser","url":"<viewer_url>"}}`. Use the exact fresh loopback URL returned by Bambu Loop. Discover the tool if deferred. If another Bambu Loop tool already ran, show its `viewer_url` now. If the tool is unavailable or reports `queued`, check the current chat's in-app tabs for that exact URL. If missing, use `cua.createBrowserTab("iab", viewer_url, {visible:true})`. Verify the viewer is visible and mark the tab as a deliverable when using browser automation. A queued request alone does not confirm visibility.
3. Reuse that tab for the whole task. Do not reopen, reload, or focus it after every update. If the MCP restarts, get its new URL and reuse the existing Bambu Loop tab when possible. For an unrelated new comparison, call `open_viewer(reset=true)` once. Never reset between variants.
4. If the client cannot show the viewer, share the live local link with this user when available and continue with the normal tools. Do not open an external browser, generate a substitute HTML viewer, or claim a panel opened without confirmation.

## Existing 3MF

Call `inspect_project` to show the model. A geometry-only 3MF needs a saved Studio profile before slicing. For an exact baseline, pass the original project to `slice_exact_3mf`. Confirm `unchanged`, compare SHA-256 with the inspection, and report only the returned plates. Avoid `save_experiment` for the baseline.

Keep the same MCP session. The viewer follows inspection, settings, exports, slicing and previews automatically. For a specific layer, use `preview_exact_layer` with that run's G-code path. Use `preview_plate` for geometry. After each file edit or new candidate, inspect the new 3MF and slice it through the plugin to refresh the same panel. If the source is out of scope, work on a permitted project copy.

## Trusted CadQuery project

For source work in a trusted copy containing `loop.json`, use the scripts beside this skill. Execute `bash /absolute/path/to/loop.sh /absolute/path/to/project --assembly FLAG` with exactly one flag below. Keep the same project and runtime throughout. If an assembly MCP session is connected, prefer its `open_viewer`, `assembly_status` and `rebuild_assembly`.

- `--viewer` starts the local assembly viewer. Keep it running and show its printed loopback URL on the right as described above.
- `--rebuild` executes the project's Python factory. Review the source and verify the user's trust before running it. Set `BAMBU_LOOP_CAD_PYTHON` to the absolute path of a separate Python environment with CadQuery. Establish the baseline before editing. The original source must match the template.
- `--selection` reads the current point without executing project code. For “here” or “здесь”, use only a non-stale `active_selection`. If missing, ask for a new click. Never use a previous Pin. A click alone is not an edit request.

Check the selected part and the actual source frame. Local coordinates are relative to the bounding box's bottom centre. World coordinates include lift. Only the configured part has a print plate. Make the requested change in the Python source, then rebuild. Inspect the JSON even on a nonzero exit. If stale, intersecting or unverified, explain why and withhold the download. Compare dimensions, sampled intersections, material, time and layers. Share the verified current plate path only. Distinguish the sampled geometry check from a physical test.
