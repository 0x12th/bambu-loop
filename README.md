<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/assets/pocket-control.png">
  <img src="docs/assets/pocket-control.gif" width="100%" alt="Bambu Loop. A wider knob traps the faceplate midway through a lift. A redesigned panel clears the rim and keeps the vents.">
</picture>

<p align="center">
  <a href="https://0x12th.github.io/bambu-loop/"><strong>Try the live demo</strong></a> &nbsp; · &nbsp;
  <a href="#install-in-codex">Install in Codex</a> &nbsp; · &nbsp;
  <a href="docs/cadquery.md">Connect your assembly</a> &nbsp; · &nbsp;
  <a href="docs/ru.md">По-русски</a>
</p>

**Bambu Loop gives “here” a location in your 3D model.** Click a surface in the local viewer and describe the edit in Codex. Codex changes the Python source. Loop checks the assembly, runs Bambu Studio and shows what changed on the plate.

Already have a Bambu Studio project? You can also slice the original 3MF directly and inspect the actual G-code, with no CAD setup.

## The panel that wouldn't come off

A 22 mm knob fits the [Pocket Control enclosure](examples/pocket-control/) at rest. The faceplate also clears it at full lift. **Between those two positions, the panel catches under the rim.**

[Try the lift in your browser](https://0x12th.github.io/bambu-loop/). Press **▶** to stop at the first detected overlap. Drag the slider to inspect the rest of the path. **Show fix** keeps the same camera and lift so you can compare the redesigned panel at the point of failure.

> Keep the new knob. Make the faceplate removable without taking the knob off. Preserve the mounting envelope and at least the original vent area.

Simply widening the opening would cut into the lowest vent. Codex moved the slots into two arcs and gave the rim 0.6 mm of radial clearance. The case, display and switches stayed in place.

| Build | Lift check, 111 positions | Studio estimate for the faceplate |
| --- | --- | --- |
| Original 15 mm knob | No overlap detected | 17:50 · 5.23 g · 12 layers |
| Wider knob, original panel | First overlap at 1.05 mm, peak 201.80 mm³ | Slicing blocked |
| Wider knob, revised panel | No overlap detected | 19:02 · 4.83 g · 12 layers |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/slice-dark.png">
  <img src="docs/assets/slice-light.png" width="100%" alt="The redesigned panel lifted by 5.5 mm. Two arcs of vents surround the wider knob.">
</picture>

Both slices used the same placement and A1 profile with a 0.4 mm nozzle and Generic PLA. The revision saves **0.40 g** and adds **1 min 12 s**. The browser replays recorded builds and actual layer 2 extrusion paths. [Reproduce the check with Codex and Bambu Studio](examples/pocket-control/README.md#make-an-edit).

## Install in Codex

You need **macOS**, [Bambu Studio](https://bambulab.com/en/download/studio) in Applications, [uv](https://docs.astral.sh/uv/getting-started/installation/) with `uvx` on your PATH, and a [Codex CLI](https://developers.openai.com/codex/cli/) with `codex plugin` support. Tested with Codex CLI 0.171.0.

```sh
codex plugin marketplace add https://github.com/0x12th/bambu-loop.git --ref main
codex plugin add bambu-loop@bambu-loop
```

Open a **new Codex session in the folder containing your 3MF**. On first use, `uvx` fetches Python 3.13 if needed, a pinned revision of Bambu Loop and its dependencies. Try this prompt with the name of your file.

> Inspect bracket.3mf, slice the original without rearranging it, and show me layer 1. Confirm the file stayed unchanged.

In Codex Desktop the skill opens a live viewer in the right panel before working. Rotate the model, then scrub the layers of the actual G-code. Compare the original with the current variant at the closest available Z height. The same tab follows each tool call. A mesh-only 3MF can be viewed without a print profile.

The plugin includes [nine MCP tools](docs/tools.md) and a skill for trusted CadQuery projects. To try point-and-edit without sharing a personal model, [build Pocket Control locally](examples/pocket-control/). For other MCP clients, [run the server from a checkout](docs/tools.md#run-from-source).

## From a point to a new 3MF

| Step | What you can check |
| --- | --- |
| **Pick** | Rotate the assembly, hide parts or move the mechanism. The point carries the part ID, local and world coordinates, source location, travel and geometry revision. |
| **Edit** | Tell Codex what to change in chat. Changing the source invalidates the old point and slice. Picking a point alone never edits a file. |
| **Check** | Loop samples the configured motion and reports the first detected overlap and peak volume. An unresolved collision blocks slicing. |
| **Slice** | Loop checks the supported plate layout, embedded profile and effective G-code settings against the baseline. Open **3MF** to compare dimensions, time, filament and layers, then download the verified project. |

The [CadQuery workflow](docs/cadquery.md) currently supports one printable part on one 256 × 256 mm plate with translation-only placement and a vertical lift. The [PLAY pilot](docs/play.md) has its own articulated mechanism. An arbitrary 3MF alone does not provide editable CAD source or motion.

The viewer follows the system theme and browser language. Use `?lang=en` or `?lang=ru` to override the language. [Static preview](docs/assets/pocket-control.png) · [Light viewer](docs/assets/slice-light.png) · [Dark viewer](docs/assets/slice-dark.png)

## What stays on your Mac

The viewer listens on loopback. Studio runs locally with isolated preferences. The MCP and slicer process group have network access disabled. Codex uses your normal session and permissions. Review what you share with the agent and run Python factories only from trusted copies.

The original 3MF is checked by SHA-256. A separate experimental export tool can change settings. Use `slice_exact_3mf` for faithful comparisons. Sampled geometry can miss contact between positions. Check physical fit, force and print quality separately. Bambu Loop has no printer controls or automatic print submission.

## Development

[Verification and integration tests](docs/verification.md) · [Contributing](CONTRIBUTING.md) · [Plugin setup and updates](docs/plugin.md)

Pilot notes in Russian cover [manual iteration](docs/play-pilot.md), [a second assembly](docs/assembly-pilot.md), [Agent 3D Workbench](docs/workbench-pilot.md), [interaction references](docs/interaction-references.md) and [other workflows](docs/workflow-comparison.md).

Bambu Loop reads the saved 3MF and renders the plate and G-code locally. The installed Bambu Studio CLI performs the slice. The Python package depends only on packages from PyPI. This independent project is unaffiliated with Bambu Lab or OpenAI.

Copyright 2026 Bambu Loop contributors. Licensed under the [Apache License, Version 2.0](LICENSE). Third-party dependencies and applications retain their own licenses.
