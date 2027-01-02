"""Local project and slicing tools. No printer or cloud connections."""

import json
import sys

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from .live_view import LiveView
from .project import ProjectTools
from .slicing import SliceTools
from .workspace import Workspace


def create_server(workspace: Workspace, *, play: bool = False, assembly: bool = False) -> MCPServer:
    app = MCPServer(
        "bambu-loop",
        instructions=(
            "Local slicer and preview. Inputs must be inside the configured read-only "
            "workspace or output; no hardware control. Exact slicing does not reconstruct the input 3MF."
            " Call open_viewer first whenever using Bambu Loop. Immediately show viewer_url "
            "using open_in_codex with placement right and a browser target. Reuse that tab. "
            "If already using a tool, its viewer_url is the same. Never open an external browser."
            + (
                " For PLAY model requests referring to a point or part, call play_status first. "
                "Use only active_selection to resolve the current click, including references "
                "such as here or здесь. If the requested location depends on the click and "
                "it is unavailable or stale, stop and ask for the location before editing "
                "or generating variants. Never treat a click or an old note as an edit request."
                if play
                else " For edits like here or здесь, call assembly_status first. "
                "Only use active_selection. If missing, stop and request a new click. "
                "Edit the requested CAD source and call rebuild_assembly to verify it."
                if assembly
                else ""
            )
        ),
    )
    mode = "assembly" if assembly else "play" if play else "project"
    viewer = LiveView(mode)
    app.tool()(viewer.open_viewer)
    project = ProjectTools(workspace, viewer if mode == "project" else None)
    slicing = SliceTools(workspace, viewer if mode == "project" else None)
    for tool in (
        project.inspect_project,
        project.preview_plate,
        project.measure_object,
        project.check_print_risks,
        slicing.slice_exact_3mf,
        slicing.preview_exact_layer,
        project.set_experiment_setting,
        project.save_experiment,
    ):
        app.tool(
            description=f"{tool.__doc__} First call open_viewer and show viewer_url on the right with open_in_codex."
        )(viewer.tool(tool))
    if play:
        from .play import PlayTools

        loop = PlayTools(workspace)
        app.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))(
            viewer.tool(loop.play_status)
        )
        app.tool()(viewer.tool(loop.rebuild_play))
    if assembly:
        from .assembly import AssemblyTools

        cad = AssemblyTools(workspace)
        app.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))(
            viewer.tool(cad.assembly_status)
        )
        app.tool()(viewer.tool(cad.rebuild_assembly))
    return app


if __name__ == "__main__":
    workspace = Workspace.from_env()
    assembly = "--assembly" in sys.argv[1:]
    if assembly and "--rebuild" in sys.argv[1:]:
        # A skill can opt in to a single CAD run without registering code
        # execution tools in every Codex workspace. The same sandbox applies.
        from .assembly import AssemblyTools

        report = AssemblyTools(workspace).rebuild_assembly()
        print(json.dumps(report, allow_nan=False))
        if report["stale"] or report["current"]["status"] != "checked":
            sys.exit(1)
    else:
        create_server(workspace, play="--play" in sys.argv[1:], assembly=assembly).run()
