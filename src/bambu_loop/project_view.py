"""Serialize inspected geometry and real G-code for the local project viewer."""

import base64
import math
import re
from array import array
from collections.abc import Callable
from pathlib import Path
from sys import byteorder

from .archive import Project
from .toolpaths import all_layer_paths

_IDENTITY = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
_COLOR = re.compile(r"#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?\Z")
_PLATE = re.compile(r"plate_([1-9]\d*)\.gcode\Z", re.I)


def plate_number(gcode: Path) -> int:
    """Use Studio's explicit output filename, never the order of its output list."""
    match = _PLATE.fullmatch(gcode.name)
    if not match:
        raise ValueError("Expected a Bambu Studio plate_N.gcode output filename")
    return int(match[1])


def _plate(number: int, name: str = "") -> dict:
    return {
        "plate": number,
        "name": name,
        "scene": None,
        "paths": None,
        "heights": [],
        "estimated_time": None,
        "grams": None,
    }


def project_model(project: Project, store: Callable[[object], str]) -> dict:
    """Keep plate-local geometry, saved colours and omitted-volume warnings."""
    colors = project.settings.get("filament_colour", [])
    if not isinstance(colors, list):
        colors = [colors]
    plates = []
    for number, name in project.plates.items():
        plate = _plate(number, name)
        meshes, parts = {}, {}
        for obj in project.objects:
            if obj.plate != number:
                continue
            for index, part in enumerate(obj.parts):
                key = f"{obj.id}-{index + 1}"
                color = colors[part.slot - 1] if 0 < part.slot <= len(colors) else None
                if not isinstance(color, str) or not _COLOR.fullmatch(color):
                    color = "#00873c"
                meshes[key] = {
                    "stl": base64.b64encode(part.mesh.export(file_type="stl")).decode("ascii")
                }
                parts[key] = {
                    "name": part.name,
                    "mesh": key,
                    "matrix": _IDENTITY.copy(),
                    "color": color[:7].lower(),
                }
        if parts:
            plate["scene"] = store({"meshes": meshes, "parts": parts})
        plates.append(plate)
    return {
        "name": project.path.name,
        "sha256": project.digest,
        "printer": project.settings.get("printer_settings_id"),
        "process": project.settings.get("print_settings_id"),
        "bed_mm": list(project.bed),
        "warnings": project.warnings.copy(),
        "plates": plates,
    }


def _packed_layers(path: Path) -> tuple[list[str], list[float]]:
    layers = all_layer_paths(path.read_text(errors="replace"))
    packed, heights = [], []
    for layer in layers:
        height = layer.height if layer.height is not None else 0.0
        if not math.isfinite(height):
            raise ValueError("G-code layer height must be finite")
        coordinates = array("f")
        for segment in layer.segments:
            values = (*segment.start, *segment.end)
            if not all(math.isfinite(value) for value in values):
                raise ValueError("G-code path contains nonfinite coordinates")
            if any(abs(value) > 3.4028234663852886e38 for value in values):
                raise ValueError("G-code path coordinates exceed the preview range")
            coordinates.extend(values)
        if byteorder != "little":
            coordinates.byteswap()
        packed.append(base64.b64encode(coordinates.tobytes()).decode("ascii"))
        heights.append(height)
        # Release segments as each layer is encoded, avoiding two full path copies.
        layer.segments.clear()
    return packed, heights


def add_slice(model: dict, plates: list[dict], store: Callable[[object], str]) -> None:
    """Attach completed outputs to their actual plates, publishing only valid layers."""
    updates = []
    seen = set()
    for output in plates:
        path = Path(output["gcode"])
        number = plate_number(path)
        if number in seen:
            raise ValueError("Repeated sliced plate number")
        seen.add(number)
        packed, heights = _packed_layers(path)
        updates.append((number, output, packed, heights))
    for number, output, packed, heights in updates:
        plate = next((p for p in model["plates"] if p["plate"] == number), None)
        if plate is None:
            plate = _plate(number)
            model["plates"].append(plate)
        plate.update(
            paths=store(packed),
            heights=heights,
            estimated_time=output.get("estimated_time"),
            grams=output.get("grams"),
        )
