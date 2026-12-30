"""Explicit, narrow MCP surface. No upstream hardware or cloud tools are registered."""

from mcp.server.mcpserver import MCPServer

from .project import ProjectTools
from .slicing import SliceTools
from .workspace import Workspace


def create_server(workspace: Workspace) -> MCPServer:
    app = MCPServer(
        "bambu-loop",
        instructions=(
            "Local slicer and preview. Inputs must be inside the configured read-only "
            "workspace or output; no hardware control. Exact slicing does not reconstruct the input 3MF."
        ),
    )
    project = ProjectTools(workspace)
    slicing = SliceTools(workspace)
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
        app.tool()(tool)
    return app


if __name__ == "__main__":
    create_server(Workspace.from_env()).run()
