"""Software rendering for already-positioned plate geometry."""

import io
import math

import numpy as np
from PIL import Image, ImageColor, ImageDraw, ImageFont

_BASES = {
    "iso": ([1, -1, 0], [1, 1, 1.6]),
    "top": ([1, 0, 0], [0, 1, 0]),
    "bottom": ([1, 0, 0], [0, -1, 0]),
    "front": ([1, 0, 0], [0, 0, 1]),
    "back": ([-1, 0, 0], [0, 0, 1]),
    "left": ([0, -1, 0], [0, 0, 1]),
    "right": ([0, 1, 0], [0, 0, 1]),
    "side": ([0, 1, 0], [0, 0, 1]),
}


def _font(size):
    for path in (
        "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            pass
    return ImageFont.load_default(size=size)


def _draw_part(pixels, depth, mesh, coords, color):
    """Test depth at each covered pixel. Sorting whole faces obscures holes and ribs."""
    try:
        rgb = np.asarray(ImageColor.getrgb(color or "#879592")[:3])
    except (ValueError, TypeError):
        rgb = np.array([135, 149, 146])
    light = np.array([-0.25, -0.5, 0.83])
    shade = 0.51 + 0.49 * np.clip(mesh.face_normals @ light, 0, 1)
    faces = coords[mesh.faces]
    a, b, c = faces.transpose(1, 0, 2)
    u, v = b - a, c - a
    area = u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]
    low = np.maximum(0, np.ceil(faces[:, :, :2].min(axis=1))).astype(int)
    high = np.minimum(depth.shape[::-1], 1 + np.floor(faces[:, :, :2].max(axis=1))).astype(int)
    valid = (np.abs(area) > 1e-8) & (high > low).all(axis=1)
    if mesh.is_volume:
        valid &= area < 0  # screen Y points down
    for i in np.flatnonzero(valid):
        x0, y0 = low[i]
        x1, y1 = high[i]
        x = np.arange(x0, x1) - a[i, 0]
        y = np.arange(y0, y1)[:, None] - a[i, 1]
        s = (v[i, 1] * x - v[i, 0] * y) / area[i]
        t = (u[i, 0] * y - u[i, 1] * x) / area[i]
        z = a[i, 2] + u[i, 2] * s + v[i, 2] * t
        near = depth[y0:y1, x0:x1]
        mask = (s >= -1e-8) & (t >= -1e-8) & (s + t <= 1 + 1e-8) & (z > near)
        near[mask] = z[mask]
        pixels[y0:y1, x0:x1][mask] = rgb * shade[i]


def render_plate(objects, *, view="iso", zoom=True, labels=True, bed=(256, 256)):
    """Render exact mesh triangles as a 900 px PNG with an orthographic camera."""
    objects = list(objects)
    if not objects:
        raise ValueError("The selected plate has no printable meshes.")
    if view not in _BASES:
        raise ValueError("Supported views are iso, top, bottom, front, back, left, right and side.")
    if len(bed) != 2 or not all(math.isfinite(v) and v > 0 for v in bed):
        raise ValueError("Bed dimensions must be positive finite numbers.")
    for obj in objects:
        if not len(obj["mesh"].faces) or not np.isfinite(obj["mesh"].vertices).all():
            raise ValueError("Each object needs nonempty finite geometry.")
    horizontal, vertical = map(lambda v: np.asarray(v, dtype=float), _BASES[view])
    horizontal /= np.linalg.norm(horizontal)
    vertical /= np.linalg.norm(vertical)
    depth = np.cross(horizontal, vertical)
    basis = np.column_stack((horizontal, vertical, depth))
    geometry = [obj["mesh"].vertices @ basis for obj in objects]
    bed_points = np.array([[0, 0, 0], [bed[0], 0, 0], [bed[0], bed[1], 0], [0, bed[1], 0]])
    bed_projected = bed_points @ basis
    extent = np.vstack(geometry if zoom else geometry + [bed_projected])
    low, high = extent[:, :2].min(axis=0), extent[:, :2].max(axis=0)
    scale = min(760 / max(high[0] - low[0], 1), 720 / max(high[1] - low[1], 1))
    center = (low + high) / 2

    def screen(points):
        p = (np.asarray(points)[:, :2] - center) * scale
        return np.column_stack((450 + p[:, 0], 485 - p[:, 1]))

    image = Image.new("RGB", (900, 900), "#f6f7f8")
    draw = ImageDraw.Draw(image)
    font = _font(17)
    small = _font(14)
    draw.polygon([tuple(p) for p in screen(bed_projected)], fill="#e6e9eb", outline="#b9c1c6")
    if not zoom:
        for n in range(1, 10):
            for ends in (
                [[bed[0] * n / 10, 0, 0], [bed[0] * n / 10, bed[1], 0]],
                [[0, bed[1] * n / 10, 0], [bed[0], bed[1] * n / 10, 0]],
            ):
                draw.line([tuple(p) for p in screen(np.asarray(ends) @ basis)], fill="#d5dade")
    pixels = np.array(image)
    zbuffer = np.full((900, 900), -np.inf)
    for obj in objects:
        meshes = obj.get("meshes", [obj["mesh"]])
        colors = obj.get("colors", [obj.get("color")])
        for mesh, color in zip(meshes, colors, strict=True):
            projected = mesh.vertices @ basis
            _draw_part(
                pixels, zbuffer, mesh, np.column_stack((screen(projected), projected[:, 2])), color
            )
    image = Image.fromarray(pixels)
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 900, 80), fill="#f6f7f8")
    draw.text((28, 22), "Bambu Loop · Plate geometry", fill="#24282d", font=font)
    draw.text(
        (28, 49),
        f"{view} view · {len(objects)} objects · dimensions in mm",
        fill="#65717a",
        font=small,
    )
    if labels:
        for obj, projected in zip(objects, geometry, strict=True):
            location = screen(np.asarray([projected.mean(axis=0)]))[0]
            label = f"{obj.get('id', '')} · {obj.get('name', 'Part')}"
            x, y = location
            box = draw.textbbox((0, 0), label, font=small)
            width = box[2] + 12
            x = max(8, min(892 - width, x - width / 2))
            y = max(82, min(848, y))
            draw.rounded_rectangle(
                (x, y, x + width, y + 24), radius=5, fill="#ffffff", outline="#d9dfe2"
            )
            draw.text((x + 6, y + 4), label, font=small, fill="#22282d")
    draw.rectangle((0, 870, 900, 900), fill="#f6f7f8")
    draw.text(
        (28, 877),
        "Geometry preview · slice the project to inspect extrusion paths",
        font=small,
        fill="#65717a",
    )
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()
