"""Launch the MCP in an isolated macOS runtime, before importing upstream."""

import argparse
import json
import os
import shutil
import sys
from hashlib import sha256
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--play",
        action="store_true",
        help="Enable PLAY MCP tools. Only for a trusted workspace: executes v12b/design.py and test.py.",
    )
    mode.add_argument(
        "--viewer",
        action="store_true",
        help="Serve iteration results and point selection on loopback.",
    )
    mode.add_argument(
        "--selection",
        action="store_true",
        help="Read the current 3D selection as JSON without running project code or Studio.",
    )
    mode.add_argument(
        "--rebuild",
        action="store_true",
        help="Run one trusted --assembly rebuild and print its verification report as JSON.",
    )
    parser.add_argument(
        "--assembly",
        action="store_true",
        help="Use loop.json. The assembly MCP runs trusted CadQuery code on explicit rebuild.",
    )
    args = parser.parse_args()
    if args.play and args.assembly:
        parser.error("Choose either --play or --assembly")
    if args.rebuild and not args.assembly:
        parser.error("--rebuild requires --assembly and executes the trusted project factory")
    source = args.workspace.resolve()
    home = Path.home()
    runtime_root = Path(
        os.environ.get("BAMBU_LOOP_RUNTIME_DIR", home / ".local/state/bambu-loop")
    ).resolve()
    if not source.is_dir():
        parser.error("Workspace must be a directory")
    if runtime_root.is_relative_to(source) or source.is_relative_to(runtime_root):
        parser.error("Select a narrower workspace, outside the runtime")
    runtime = runtime_root / "workspaces" / sha256(str(source).encode()).hexdigest()[:20]
    if args.viewer or args.selection:
        from .play_state import PlayState

        state_class = PlayState
        if args.assembly:
            from .assembly import AssemblyState

            state_class = AssemblyState
        output = runtime / "output" / ("assembly" if args.assembly else "play")
    if args.selection:
        status = state_class(source, output).status()
        print(
            json.dumps(
                {
                    "active_selection": status["active_selection"],
                    "stale": status["stale"] or bool((status["selection"] or {}).get("stale")),
                    "reason": status["reason"],
                },
                ensure_ascii=False,
            )
        )
        return
    if args.viewer:
        from .viewer import serve

        serve(source, output, state_class)
        return
    studio = Path(
        os.environ.get(
            "BAMBU_STUDIO_EXE", "/Applications/BambuStudio.app/Contents/MacOS/BambuStudio"
        )
    )
    resources = Path(
        os.environ.get("BAMBU_STUDIO_RESOURCES", "/Applications/BambuStudio.app/Contents/Resources")
    )
    if not os.access(studio, os.X_OK) or not (resources / "profiles/BBL.json").is_file():
        parser.error(
            "Bambu Studio not found; configure BAMBU_STUDIO_EXE and BAMBU_STUDIO_RESOURCES"
        )
    for folder in (
        "home",
        "tmp",
        "output",
        "bambu-data/user",
        "bambu-data/system",
        "preset-backups",
    ):
        (runtime / folder).mkdir(parents=True, exist_ok=True)
    system = runtime / "bambu-data/system"
    if not (system / "BBL.json").is_file():
        shutil.copytree(resources / "profiles/BBL", system / "BBL", dirs_exist_ok=True)
        shutil.copyfile(resources / "profiles/BBL.json", system / "BBL.json")
    env = dict(os.environ)
    env.update(
        BAMBU_LOOP_WORKSPACE=str(source),
        HOME=str(runtime / "home"),
        TMPDIR=str(runtime / "tmp") + "/",
        UBMCP_DIR=str(runtime / "output"),
        BAMBU_STUDIO_DATA=str(runtime / "bambu-data"),
        UBMCP_PRESET_BACKUPS=str(runtime / "preset-backups"),
        BAMBU_STUDIO_EXE=str(studio),
        BAMBU_STUDIO_RESOURCES=str(resources),
        PYTHONDONTWRITEBYTECODE="1",
    )
    for key in (
        "BAMBU_CLOUD_TOKEN",
        "BAMBU_PRINTER_ACCESS_CODE",
        "BAMBU_PRINTER_SERIAL",
        "BAMBU_PRINTER_IP",
        "BAMBU_CLOUD_REGION",
        "PYTHONPATH",
        "PLAY_FIT",
    ):
        env.pop(key, None)
    # Network denied; workspace read-only. This is scoped local isolation, not a complete sandbox.
    protected = " ".join(
        f"(subpath {json.dumps(str(home / part))})" for part in (".ssh", ".codex", ".config")
    )
    profile = (
        "(version 1)(allow default)(deny network*)"
        f"(deny file-write* (subpath {json.dumps(str(source))}))"
        f"(deny file-read-data {protected})"
    )
    os.execve(
        "/usr/bin/sandbox-exec",
        [
            "/usr/bin/sandbox-exec",
            "-p",
            profile,
            sys.executable,
            "-I",
            "-B",
            "-m",
            "bambu_loop.server",
            *(["--play"] if args.play else []),
            *(["--assembly"] if args.assembly else []),
            *(["--rebuild"] if args.rebuild else []),
        ],
        env,
    )
