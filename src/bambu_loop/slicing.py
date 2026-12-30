"""Exact Bambu Studio CLI slicing and preview of actual extrusion paths."""

import json
import re
import subprocess
import tempfile
from hashlib import sha256
from pathlib import Path

from mcp.server.mcpserver import Image
from unofficial_bambu_mcp import preview, slicer

from .workspace import Workspace


def gcode_metrics(path: Path) -> dict:
    text = path.read_text(errors="replace")

    def get(pattern: str) -> str | None:
        match = re.search(pattern, text, re.M)
        return match.group(1).strip() if match else None

    return {
        "gcode": str(path),
        "estimated_time": get(r"total estimated time: ([^\r\n;]+)"),
        "grams": get(r"; total filament weight \[g\] : (.+)"),
        "layers": get(r"; total layer number: (\d+)"),
    }


class SliceTools:
    def __init__(self, workspace: Workspace):
        self.workspace = workspace

    def slice_exact_3mf(self, path: str, plate: int = 0) -> dict:
        """Slice original 3MF via installed Bambu Studio without rearranging or rewriting it. Never prints."""
        model = self.workspace.input_file(path, ".3mf")
        before = sha256(model.read_bytes()).hexdigest()
        out = Path(tempfile.mkdtemp(prefix=model.stem + "-", dir=self.workspace.output))
        sliced = out / "sliced.gcode.3mf"
        result = subprocess.run(
            [
                str(self.workspace.slicer),
                "--arrange",
                "0",
                "--slice",
                str(plate),
                "--outputdir",
                str(out),
                "--export-3mf",
                sliced.name,
                str(model),
            ],
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
        (out / "slice.log").write_text(result.stdout + result.stderr)
        if before != sha256(model.read_bytes()).hexdigest():
            raise RuntimeError("Source file unexpectedly changed")
        metadata_path = out / "result.json"
        if not metadata_path.is_file():
            raise RuntimeError(f"Slicer did not produce result.json (exit {result.returncode})")
        metadata = json.loads(metadata_path.read_text())
        if result.returncode or metadata.get("return_code") != 0:
            raise RuntimeError(metadata.get("error_string", "Slicer failed"))
        return {
            "source_sha256": before,
            "unchanged": True,
            "sliced_archive": str(sliced) if sliced.exists() else None,
            "plates": [gcode_metrics(gcode) for gcode in sorted(out.glob("plate_*.gcode"))],
            "wall_loops": metadata.get("wall_loops"),
            "sparse_infill_density": metadata.get("sparse_infill_density"),
            "layer_height": metadata.get("layer_height"),
        }

    def preview_exact_layer(
        self, gcode_path: str, layer: int = 0, z: float = 0, zoom: bool = True
    ) -> Image:
        """Render actual extrusion moves by layer (1-based) or height; assumes A1 bed (256mm)."""
        gcode = self.workspace.input_file(gcode_path, ".gcode", output_only=True)
        segments, k, height, count = slicer.layer_paths(
            gcode.read_text(errors="replace"), layer or (None if z else 1), z or None
        )
        if not count:
            raise ValueError("No Bambu layers found")
        title = f"Exact G-code layer {k}/{count} z={height:.2f} mm {len(segments)} extrusion moves"
        return Image(
            data=preview.render_layer(segments, (256, 256), ["#808080"] * 9, title, zoom=zoom),
            format="png",
        )
