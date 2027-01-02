# Bambu Loop in Codex

The [GitHub marketplace](../.agents/plugins/marketplace.json) distributes a Codex plugin with a local MCP server and a workspace skill. Install it once from a terminal outside your Bambu Loop checkout.

```sh
codex plugin marketplace add https://github.com/0x12th/bambu-loop.git --ref main
codex plugin add bambu-loop@bambu-loop
codex plugin list -m bambu-loop --json
```

Look for `installed: true`, `enabled: true` and the GitHub URL in `marketplaceSource`. The first half of `bambu-loop@bambu-loop` is the plugin name and the second is the marketplace. Start a new session in a narrow project folder. If the desktop app still shows an old tool list, reopen the app.

## Existing projects

The [MCP configuration](../plugins/bambu-loop/.mcp.json) starts `uvx` with a pinned Git commit in the current Codex workspace. It provides [nine tools](tools.md). Version 0.3.0 reads Bambu projects and renders previews in the plugin process. Its Python dependencies come from PyPI. The first launch needs network access to retrieve the package and dependencies. Studio runs in the local network-denied process group after installation. Keep your original 3MF inside the workspace. The skill calls `open_viewer` and asks Codex to show the returned browser URL on the right before analysis. Repeated calls reuse the same local session. The panel updates after each operation without reloading. A headless client can still consume PNGs. Geometry-only millimetre 3MFs can be inspected without a profile. Save a Bambu Studio profile before slicing.

To confirm everything works with a real file and no model turn, run the [plugin smoke test](verification.md#installed-codex-plugin).

## Source edits

The [workspace skill](../plugins/bambu-loop/skills/bambu-loop/SKILL.md) can launch a viewer, read a point and run one rebuild at a time for a trusted [CadQuery project](cadquery.md). That execution is opt-in. The nine ordinary MCP tools never run a project's Python code.

Open the folder containing `loop.json`. Tell Codex which CadQuery interpreter to use. For example, replace the path below with the one from your own setup.

> Use Bambu Loop with this trusted project copy. My CadQuery interpreter is /absolute/path/to/cad/bin/python. Build the baseline and open the viewer.

After clicking a surface, wait for the marker, then write the change in chat. If the point goes stale, click again. The viewer has to stay running for live refresh.

The plugin defaults to `~/.local/state/bambu-loop/`. The checkout launcher defaults to `.runtime/` inside the checkout. Use one method throughout an iteration. If combining them, set the same absolute `BAMBU_LOOP_RUNTIME_DIR` for both. When using the manual MCP configuration instead, avoid registering two servers with the same name.

## Update or remove

Refresh the Git snapshot and reinstall the plugin after a new plugin version.

```sh
codex plugin marketplace upgrade bambu-loop
codex plugin remove bambu-loop@bambu-loop
codex plugin add bambu-loop@bambu-loop
```

To uninstall, remove the plugin and its marketplace. These commands do not remove your project copy.

```sh
codex plugin remove bambu-loop@bambu-loop
codex plugin marketplace remove bambu-loop
```

If startup fails, check `codex --version`, `uvx --version` and the Studio installation in `/Applications/BambuStudio.app`. Check the workspace before retrying an out-of-scope file. For a development checkout use the [manual launcher](tools.md#run-from-source).
