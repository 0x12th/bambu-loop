"""Read marked Bambu G-code layers and draw their extrusion paths locally."""

import io
import math
import re
from dataclasses import dataclass, field

from PIL import Image, ImageDraw, ImageFont

_COMMAND = re.compile(r"^\s*(?:N\d+\s*)?([GMT]\d+(?:\.\d+)?)", re.I)
_VALUE = re.compile(r"([A-Z])\s*([-+]?(?:\d+(?:\.\d*)?|\.\d+))", re.I)
_LAYER = re.compile(r"^;\s*layer num/total_layer_count:\s*(\d+)\s*/\s*(\d+)", re.I)
_HEIGHT = re.compile(r"^;\s*Z_HEIGHT:\s*([-+\d.]+)", re.I)


@dataclass(frozen=True)
class Segment:
    start: tuple[float, float]
    end: tuple[float, float]
    tool: int = 0


@dataclass
class Layer:
    height: float | None = None
    segments: list[Segment] = field(default_factory=list)


def _sweep(start: float, end: float, clockwise: bool) -> float:
    angle = (start - end if clockwise else end - start) % math.tau
    return angle if angle > 1e-10 else math.tau


def _arc(start, end, values, clockwise, absolute_center, unit, offset):
    """Approximate XY arcs to at most 0.02 mm chord error and 0.5 mm steps."""
    x, y = start
    nx, ny = end
    if "R" in values:
        radius = abs(values["R"] * unit)
        chord = math.hypot(nx - x, ny - y)
        if chord < 1e-10 or chord > 2 * radius + 1e-7:
            raise ValueError("Invalid G-code radius arc")
        h = math.sqrt(max(0, radius * radius - chord * chord / 4))
        mid = ((x + nx) / 2, (y + ny) / 2)
        candidates = [
            (mid[0] + sign * (y - ny) * h / chord, mid[1] + sign * (nx - x) * h / chord)
            for sign in (-1, 1)
        ]
        major = values["R"] < 0
        cx, cy = min(
            candidates,
            key=lambda c: abs(
                _sweep(math.atan2(y - c[1], x - c[0]), math.atan2(ny - c[1], nx - c[0]), clockwise)
                - (math.tau if major else 0)
            ),
        )
    elif "I" in values or "J" in values:
        cx = values.get("I", (x - offset[0]) / unit if absolute_center else 0) * unit
        cy = values.get("J", (y - offset[1]) / unit if absolute_center else 0) * unit
        if absolute_center:
            cx, cy = cx + offset[0], cy + offset[1]
        else:
            cx, cy = cx + x, cy + y
        radius = math.hypot(x - cx, y - cy)
        if radius < 1e-10 or abs(math.hypot(nx - cx, ny - cy) - radius) > max(0.05, radius * 0.02):
            raise ValueError("Invalid G-code centre arc")
    else:
        raise ValueError("Extruding G2/G3 needs an XY centre or radius")
    a = math.atan2(y - cy, x - cx)
    sweep = _sweep(a, math.atan2(ny - cy, nx - cx), clockwise)
    turns = values.get("P", 1)
    if turns < 1 or turns != int(turns) or turns > 100:
        raise ValueError("Unsupported G-code arc turn count")
    sweep += math.tau * (turns - 1)
    step = min(0.5 / radius, 2 * math.acos(max(-1, 1 - min(0.02 / radius, 2))))
    count = max(1, math.ceil(sweep / max(step, 1e-8)))
    if count > 100_000:
        raise ValueError("G-code arc exceeds preview limits")
    direction = -1 if clockwise else 1
    points = [start]
    for k in range(1, count):
        angle = a + direction * sweep * k / count
        points.append((cx + radius * math.cos(angle), cy + radius * math.sin(angle)))
    points.append(end)
    return points


def all_layer_paths(text: str) -> list[Layer]:
    """Parse all marked Bambu layers once, retaining nominal heights and extrusion tools.

    XY arcs and coordinate modes use the same interpretation as the PNG preview.
    StringIO avoids allocating a second list containing every G-code source line.
    """
    marked = False
    layers: list[Layer] = []
    current = None
    position = [0.0, 0.0, 0.0]
    offset = [0.0, 0.0, 0.0]
    absolute, absolute_e, absolute_center = True, True, False
    unit, plane, tool = 1.0, "G17", 0
    extruders = {0: 0.0}
    for raw in io.StringIO(text):
        line = raw.strip()
        if line.startswith(("; MACHINE_END_GCODE_START", "; EXECUTABLE_BLOCK_END")):
            current = None
        if line.upper() == "; CHANGE_LAYER":
            if not marked:
                # Explicit change markers take precedence over ordinal comments.
                layers.clear()
                marked = True
            current = Layer()
            layers.append(current)
        match = _LAYER.match(line)
        if match and not marked:
            current = Layer()
            layers.append(current)
        match = _HEIGHT.match(line)
        if match and current is not None:
            current.height = float(match[1])
        command = _COMMAND.match(line.partition(";")[0])
        if not command:
            continue
        code = command[1].upper()
        values = {
            k.upper(): float(v) for k, v in _VALUE.findall(line[command.end() :].partition(";")[0])
        }
        if code in ("G90", "G91"):
            absolute = code == "G90"
        elif code in ("M82", "M83"):
            absolute_e = code == "M82"
        elif code in ("G90.1", "G91.1"):
            absolute_center = code == "G90.1"
        elif code in ("G17", "G18", "G19"):
            plane = code
        elif code in ("G20", "G21"):
            unit = 25.4 if code == "G20" else 1.0
        elif code.startswith("T") and code[1:].isdigit() and int(code[1:]) < 256:
            tool = int(code[1:])
        elif code == "G92":
            for index, key in enumerate("XYZ"):
                if key in values:
                    offset[index] = position[index] - values[key] * unit
            if "E" in values:
                extruders[tool] = values["E"] * unit
        elif code in ("G0", "G1", "G2", "G3"):
            end = [
                (values[key] * unit + (offset[i] if absolute else position[i]))
                if key in values
                else position[i]
                for i, key in enumerate("XYZ")
            ]
            old_e = extruders.get(tool, 0.0)
            new_e = values.get("E", old_e / unit if absolute_e else 0) * unit
            extrusion = new_e - old_e if absolute_e else new_e
            extruders[tool] = new_e if absolute_e else old_e + new_e
            if current is not None and extrusion > 1e-10:
                if current.height is None:
                    current.height = end[2]
                start_xy, end_xy = tuple(position[:2]), tuple(end[:2])
                if code in ("G2", "G3"):
                    if plane != "G17":
                        raise ValueError("Only XY-plane extrusion arcs are supported")
                    points = _arc(
                        start_xy, end_xy, values, code == "G2", absolute_center, unit, offset
                    )
                else:
                    points = [start_xy, end_xy]
                current.segments.extend(
                    Segment(a, b, tool) for a, b in zip(points, points[1:]) if a != b
                )
            position = end
    return layers


def layer_paths(text: str, layer: int | None = 1, z: float | None = None):
    """Return XY extrusion segments, layer ordinal, nominal height and layer count.

    Layer and Z selectors use Bambu's explicit comments, so travel lifts and
    startup extrusion do not become model layers. Z selects the closest marked
    height. G2/G3 are tessellated for display. This is a path preview, with no
    temperature, pressure, deposited volume or firmware-condition simulation.
    """
    if layer is not None and (
        isinstance(layer, bool) or not math.isfinite(layer) or int(layer) != layer or layer < 1
    ):
        raise ValueError("Layer must be a positive 1-based integer")
    if z is not None and (not math.isfinite(z) or z < 0):
        raise ValueError("Layer height must be finite and nonnegative")
    layers = all_layer_paths(text)
    if not layers:
        return [], 1, 0.0, 0
    if z is not None and layer is None:
        index = min(range(len(layers)), key=lambda k: abs((layers[k].height or 0) - z))
    else:
        index = (layer or 1) - 1
        if index >= len(layers):
            raise ValueError(f"Layer must be between 1 and {len(layers)}")
    selected = layers[index]
    return selected.segments, index + 1, selected.height or 0.0, len(layers)


def render_layer(
    segments: list[Segment],
    bed_size: tuple[float, float] = (256, 256),
    title: str = "G-code extrusion paths",
    *,
    zoom: bool = True,
) -> bytes:
    """Draw an equal-scale top view as a PNG, using only local font data."""
    if not all(math.isfinite(v) and v > 0 for v in bed_size):
        raise ValueError("Bed size must be positive and finite")
    points = [p for segment in segments for p in (segment.start, segment.end)]
    if not all(math.isfinite(v) for p in points for v in p):
        raise ValueError("G-code path contains nonfinite coordinates")
    if zoom and points:
        low = [min(p[i] for p in points) for i in range(2)]
        high = [max(p[i] for p in points) for i in range(2)]
        padding = max(max(b - a for a, b in zip(low, high)) * 0.06, 1.0)
        low = [a - padding for a in low]
        high = [b + padding for b in high]
    else:
        low, high = [0, 0], list(bed_size)
    scale = 2
    image = Image.new("RGB", (900 * scale, 900 * scale), "#f4f4f3")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=15 * scale)
    draw.text((28 * scale, 22 * scale), title, fill="#202522", font=font)
    span = max(high[0] - low[0], high[1] - low[1])
    centre = [(a + b) / 2 for a, b in zip(low, high)]
    origin = [v - span / 2 for v in centre]

    def pixel(point):
        return (
            (50 + (point[0] - origin[0]) / span * 800) * scale,
            (850 - (point[1] - origin[1]) / span * 800) * scale,
        )

    draw.rectangle((50 * scale, 50 * scale, 850 * scale, 850 * scale), fill="white")
    step = 10 ** math.floor(math.log10(span / 8))
    step *= next((n for n in (1, 2, 5, 10) if span / (step * n) <= 12), 10)
    for axis in (0, 1):
        tick = math.ceil(origin[axis] / step) * step
        while tick <= origin[axis] + span:
            a, b = list(origin), [origin[0] + span, origin[1] + span]
            a[axis] = b[axis] = tick
            draw.line((pixel(a), pixel(b)), fill="#e9ece9", width=scale)
            tick += step
    paths = Image.new("RGBA", (800 * scale, 800 * scale))
    path_draw = ImageDraw.Draw(paths)
    for segment in segments:
        a, b = pixel(segment.start), pixel(segment.end)
        path_draw.line(
            ((a[0] - 50 * scale, a[1] - 50 * scale), (b[0] - 50 * scale, b[1] - 50 * scale)),
            fill="#555d59",
            width=2 * scale,
        )
    image.paste(paths, (50 * scale, 50 * scale), paths)
    if not segments:
        draw.text(
            (300 * scale, 430 * scale),
            "No extrusion paths in this layer",
            fill="#626862",
            font=font,
        )
    draw.text(
        (50 * scale, 867 * scale),
        f"X [{origin[0]:.1f}, {origin[0] + span:.1f}] mm    "
        f"Y [{origin[1]:.1f}, {origin[1] + span:.1f}] mm",
        fill="#626862",
        font=font,
    )
    output = io.BytesIO()
    image.resize((900, 900), Image.Resampling.LANCZOS).save(output, format="PNG")
    return output.getvalue()
