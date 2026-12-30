"""Stateful inspection and experimental edits through the pinned upstream."""

import json
import re
import zipfile
from hashlib import sha256

from mcp.server.mcpserver import Image
from unofficial_bambu_mcp import server as upstream

from .workspace import Workspace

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
MECHANICAL_SETTINGS = {
    "wall_loops",
    "sparse_infill_density",
    "bottom_shell_layers",
    "top_shell_layers",
    "layer_height",
    "enable_support",
    "brim_type",
}


class ProjectTools:
    def __init__(self, workspace: Workspace):
        self.workspace = workspace

    def inspect_project(self, path: str) -> dict:
        """Inspect existing Bambu 3MF geometry and original embedded settings. Never overwrites."""
        model = self.workspace.input_file(path, ".3mf")
        with zipfile.ZipFile(model) as archive:
            settings = json.loads(archive.read("Metadata/project_settings.config"))
        summary = upstream.open_project(str(model), keep_file_values=True)
        return {
            "sha256": sha256(model.read_bytes()).hexdigest(),
            "original_settings": {key: settings.get(key) for key in ORIGINAL_SETTINGS},
            "summary": summary,
        }

    def preview_plate(
        self, plate: int = 1, view: str = "iso", zoom: bool = True, labels: bool = True
    ) -> Image:
        """Render current inspected plate with named parts. Geometry, not G-code."""
        return upstream.preview_plate(plate, view, zoom, labels)

    def measure_object(
        self, object: str, z: float = -1, part: str = "", min_wall: float = 0
    ) -> dict:
        """Measure an object in the inspected project and optionally a section at height z."""
        return upstream.measure_object(object, z, part, min_wall)

    def check_print_risks(self, plate: int = 0):
        """Heuristics for adhesion or tall/narrow objects, not a physical test."""
        return upstream.check_print_risks(plate)

    def set_experiment_setting(self, key: str, value: str) -> dict:
        """Change one mechanical slicing setting in memory only, without modifying input."""
        if key not in MECHANICAL_SETTINGS:
            raise ValueError("Only mechanical slicing settings allowed.")
        return upstream.set_setting(key, value, 0)

    def save_experiment(self, name: str) -> dict:
        """Save an edited project in tool output only; may differ from original presets."""
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", name):
            raise ValueError("Use a simple filename without extension")
        target = self.workspace.output / (name + ".3mf")
        if not target.resolve().is_relative_to(self.workspace.output):
            raise ValueError("Output must remain inside runtime")
        return upstream.save_project(str(target), False)
