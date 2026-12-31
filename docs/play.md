# PLAY v12b workflow

This project-specific pilot requires your own trusted copy of PLAY v12b. Its models and source files are not distributed with Bambu Loop. For another supported CadQuery assembly, use the [CadQuery guide](cadquery.md).

This workflow covers the Stand mechanism and the separate Fit coupon plate. It requires a **trusted project copy** containing `v12b/design.py`, `v12b/test.py` and the unmodified `v12b/PLAY_v12b_01_Fit.3mf`. The two Python files execute during a rebuild. The ordinary eight-tool server never executes project code.

From the Bambu Loop checkout, start the viewer in one terminal. Open its private loopback URL in the Codex browser panel next to the conversation, or in a WebGL browser. The panel and MCP share one current selection per project copy. The viewer stays local. A click neither starts a Codex turn nor edits a file.

```sh
./run.sh /absolute/path/to/project-copy --viewer
```

In another terminal, launch Codex with the same workspace and launcher. This example overrides settings only for that session.

```sh
codex -C /absolute/path/to/project-copy \
  -c 'mcp_servers.bambu_loop.command="/absolute/path/to/bambu-loop/run.sh"' \
  -c 'mcp_servers.bambu_loop.args=["/absolute/path/to/project-copy","--play"]' \
  -c 'mcp_servers.bambu_loop.tool_timeout_sec=180'
```

1. Ask Codex to call `rebuild_play` before editing. A successful run matching the original Fit becomes the baseline. Open the assembly, drag to rotate, use the wheel to zoom, hide individual parts and move the stroke. Choose a collision to isolate its pair at the first positive sample.
2. Click directly on a visible surface. For example, choose **Coupon** and click an end of the orange axle. The marker appears when the server has validated and saved the point. Dragging rotates the view. A new click replaces the point. Escape, the × button, or an empty spot clears it.
3. Type the change directly in your regular chat, for example “Increase this end diameter by 0.02 mm, keep the other end unchanged, check the assembly, and give me a new 3MF with the same profile.” The agent reads `play_status.active_selection` while handling the request. The selection reflects the latest acknowledged click at read time. Keep that point selected until the agent has read it.
4. The viewer polls the local state every two seconds. Open **3MF** for the comparison and the verified download. **Pins** shows point details and historical Pins, **Collisions** opens the sampled motion check and **Parts** controls visibility. The MCP response includes the editable project, the sliced archive and the actual G-code path for `preview_exact_layer`.

For a click on the **Stand assembly**, include the original `v12b/PLAY_v12b_02_Stand.3mf` in the same copy. If the rebuild changes a printed Stand part, Loop packages it separately and compares fresh Studio slices of the original and modified Stand. Check `current.stand` in the MCP response or **3MF → Assembly · Stand** in the viewer. The Fit estimates only describe the coupon. Changing motion alone does not produce a new Stand print plate.

The local viewer listens only on 127.0.0.1 with a random URL. Stop it with Ctrl+C. Its same-origin write endpoints accept only a point selection or a legacy annotated Pin. MCP and Studio remain in the network-denied process group. Both commands share workspace-specific results under `.runtime/`. Use the same `BAMBU_LOOP_RUNTIME_DIR` if overriding it. Run the viewer and MCP under the same local account. Project code runs in a separate interpreter on copies of the two files. The macOS sandbox protects the configured workspace from writes by the MCP. **Only run code you trust.** Codex edits the selected project copy separately with its normal permissions.

## What gets verified

- The generator produces each part mesh. The viewer uses transforms recorded during actual `test.py` assembly calls. Six printed instances and eight source-defined hardware envelopes are shown. Displaying Fit uses the original plate coordinates.
- Manifold measures intersection volumes at 111 positions from 0 to 5.5 mm. The step is 0.05 mm, the reporting threshold is 0.0005 mm³, and the intentional PLAY / actuator pair is recorded separately. Red geometry is the Boolean intersection shown through the parts. Picking targets visible part surfaces and ignores the red overlay. A first hit brackets a sampled transition. Short events can fall between samples.
- The selected point includes the part ID, source location, hashes, triangle, local and world coordinates, scene and stroke at click time. The server verifies the triangle and derives world coordinates. End diameters come from mesh cross sections. Only the chat provides the requested change. Older annotated Pins remain in history.
- `play_status.active_selection` is null for a missing, cleared or stale point. A stale point keeps its original coordinates in `selection`. The client checks the previous selection ID to prevent stale tabs from overwriting newer clicks. For a session without the PLAY MCP connection, the agent can read the validated selection with `./run.sh /absolute/path/to/project-copy --selection`. This read-only command uses the same workspace and runtime as the viewer.
- Changes to either Python file or the original Fit, missing results, and modified checked files mark prior results stale. Old Pins keep their own coordinates. Each accepted rebuild has a new output directory. Reports compare the previous distinct revision and the first verified baseline. Any unresolved collision suppresses slicing, and a failed slice leaves the current geometry with no current slice.
- The plate adapter supports the tested translation-only layouts of Fit (three objects) and Stand (six, including two separately positioned bearings). Mesh comparison matches vertices within 0.00001 mm and checks triangle connectivity. Unchanged Fit goes directly to the exact slicer. Unchanged Stand incurs no extra slice. For a change the adapter replaces just the affected mesh in original coordinates, retains settings and transforms, and removes obsolete previews. Studio must import all instances at their expected bounds and triangle counts. The embedded profile, effective G-code settings and layout are checked against the corresponding baseline. The generated G-code must match the sliced archive.
- Stand downloads require a verified Stand slice and fresh input and output hashes. The discrete geometric check cannot certify force, play, physical fit, or print quality. Source-project exports outside the runtime, including previously generated STL and SCAD, are left alone.

See the [pilot results and measurement limits](play-pilot.md) and [interaction references](interaction-references.md).

See [verification commands](verification.md) for a replay of the tested edits.
