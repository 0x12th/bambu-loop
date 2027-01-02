"""Inspection state belongs to this MCP server and one exact input revision."""

from hashlib import file_digest

from mcp.server.mcpserver import Image

from .archive import Project, read_project
from .experiment import Experiment
from .inspection import measure_mesh, print_risks
from .plate_preview import render_plate
from .presets import overrides
from .workspace import Workspace, WorkspaceInputError

ORIGINAL_SETTINGS = (
    "printer_settings_id",
    "print_settings_id",
    "filament_settings_id",
    "layer_height",
    "wall_loops",
    "sparse_infill_density",
    "bottom_shell_layers",
    "top_shell_layers",
    "initial_layer_print_height",
    "enable_support",
    "brim_type",
    "detect_narrow_internal_solid_infill",
    "curr_bed_type",
)


def _slot(settings, key, index):
    values = settings.get(key, [])
    if not isinstance(values, list):
        values = [values]
    return values[index] if index < len(values) else None


def _summary(project: Project):
    settings = project.settings
    filaments = [
        {"slot": i + 1, "preset": name, "color": _slot(settings, "filament_colour", i)}
        for i, name in enumerate(settings.get("filament_settings_id", []))
    ]
    plates = []
    for i, (number, name) in enumerate(project.plates.items()):
        plate = {
            "plate": number,
            "name": name,
            "objects": [o.summary() for o in project.objects if o.plate == number],
        }
        tower = [_slot(settings, f"wipe_tower_{axis}", i) for axis in "xy"]
        if all(v is not None for v in tower):
            plate["prime_tower_xy"] = list(map(float, tower))
        plates.append(plate)
    return {
        "name": project.path.stem,
        "printer": settings.get("printer_settings_id"),
        "process": settings.get("print_settings_id"),
        "bed_mm": list(project.bed),
        "build_plate": settings.get("curr_bed_type"),
        "source_file": str(project.path),
        "filaments": filaments,
        "overrides": overrides(settings),
        "plates": plates,
        "warnings": project.warnings,
    }


def _select(items, query, kind):
    query = query.strip().casefold()
    if query.isdecimal() and 1 <= int(query) <= len(items):
        return items[int(query) - 1]
    matches = [item for item in items if item.name.casefold() == query]
    if not matches and query:
        matches = [item for item in items if query in item.name.casefold()]
    if len(matches) != 1:
        raise WorkspaceInputError(
            f"Unknown or ambiguous {kind}. Use a 1-based number or unique name."
        )
    return matches[0]


def _objects(project, plate):
    if plate and plate not in project.plates:
        raise WorkspaceInputError("Unknown plate number. See the inspected project.")
    return [
        {
            "id": obj.id,
            "name": obj.name,
            "mesh": obj.mesh,
            "meshes": [part.mesh for part in obj.parts],
            "plate": obj.plate,
            "colors": [_slot(project.settings, "filament_colour", p.slot - 1) for p in obj.parts],
        }
        for obj in project.objects
        if not plate or obj.plate == plate
    ]


class ProjectTools:
    def __init__(self, workspace: Workspace, viewer=None):
        self.viewer = viewer
        self.workspace = workspace
        self._project: Project | None = None
        self._experiment: Experiment | None = None

    def _current(self):
        project = self._project
        if project is None:
            raise WorkspaceInputError("Call inspect_project on a Bambu Studio 3MF first.")
        path = self.workspace.input_file(str(project.path), ".3mf")
        with path.open("rb") as stream:
            if file_digest(stream, "sha256").hexdigest() != project.digest:
                raise WorkspaceInputError("Project changed. Inspect it again before continuing.")
        return project

    def inspect_project(self, path: str) -> dict:
        """Read 3MF geometry and any saved Studio settings. Starts a fresh experiment."""
        if self.viewer:
            self.viewer.inspecting()
        self._project = self._experiment = None
        project = read_project(self.workspace.input_file(path, ".3mf"))
        summary = _summary(project)
        self._project = project
        if self.viewer:
            self.viewer.show(project)
        return {
            "sha256": project.digest,
            "original_settings": {key: project.settings.get(key) for key in ORIGINAL_SETTINGS},
            "summary": summary,
        }

    def preview_plate(
        self, plate: int = 1, view: str = "iso", zoom: bool = True, labels: bool = True
    ) -> Image:
        """Show geometry on one inspected plate. Views: iso, top, bottom, front, back, left, right."""
        project = self._current()
        if plate < 1:
            raise WorkspaceInputError("Choose one plate by its 1-based number.")
        data = render_plate(
            _objects(project, plate), view=view, zoom=zoom, labels=labels, bed=project.bed
        )
        if self.viewer:
            self.viewer.show(project, focus={"plate": plate})
        return Image(data=data, format="png")

    def measure_object(
        self, object: str, z: float = -1, part: str = "", min_wall: float = 0
    ) -> dict:
        """Measure by ID or unique name, optionally selecting a part and an XY section at bed Z in mm."""
        project = self._current()
        item = _select(project.objects, object, "object")
        selected = _select(item.parts, part, "part") if part else item
        if min_wall == 0:
            try:
                min_wall = float(_slot(project.settings, "line_width", 0) or 0)
            except ValueError:
                pass  # Percentage widths aren't absolute distances.
        return measure_mesh(
            selected.mesh,
            z=z,
            min_wall=min_wall,
            object_id=item.id,
            name=selected.name,
            parts=None if part else [(p.name, p.mesh) for p in item.parts],
        )

    def check_print_risks(self, plate: int = 0):
        """Check contact, bounds and proportions geometrically. Use 0 for all plates."""
        project = self._current()
        reports = print_risks(_objects(project, plate), project.bed)
        return reports[0] if len(reports) == 1 else reports

    def _changes(self):
        if self._experiment is None:
            project = self._current()
            self._experiment = Experiment(project.path, project.digest, project.settings)
        return self._experiment

    def set_experiment_setting(self, key: str, value: str) -> dict:
        """Stage a mechanical process setting in memory only. Reinspection clears pending edits."""
        result = self._changes().set_setting(key, value)
        if self.viewer:
            self.viewer.show(
                self._current(),
                "pending" if result["pending_settings"] else "ready",
                pending=result["pending_settings"],
            )
        return result

    def save_experiment(self, name: str) -> dict:
        """Write a separate 3MF in runtime output. Slice that copy to verify its settings."""
        result = self._changes().save(self.workspace.output, name)
        if self.viewer and self.viewer.link.url:
            saved = self.workspace.input_file(result["saved"], ".3mf", output_only=True)
            self.viewer.show(read_project(saved), "saved", pending=result["changed_settings"])
        return result
