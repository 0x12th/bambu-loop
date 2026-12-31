"""Measurements and conservative XY section checks on already-positioned meshes."""

import math
from collections import defaultdict

import numpy as np
import trimesh
from shapely import maximum_inscribed_circle
from shapely.geometry import LineString, Polygon
from shapely.ops import polygonize_full, unary_union


def _number(value):
    return round(float(value), 4)


def _vector(values):
    return [_number(v) for v in values]


def _mesh(mesh):
    if not isinstance(mesh, trimesh.Trimesh) or not len(mesh.faces):
        raise ValueError("An object needs a nonempty triangle mesh.")
    if not np.isfinite(mesh.vertices).all():
        raise ValueError("Mesh coordinates must be finite.")
    return mesh


def _cut_part(mesh, height):
    """Polygonize horizontal cut segments without optional graph dependencies."""
    segments = trimesh.intersections.mesh_plane(
        mesh, plane_normal=[0, 0, 1], plane_origin=[0, 0, height]
    )
    if not len(segments):
        return [], True
    xy = np.round(segments[:, :, :2], 7)
    lines = [LineString(line) for line in xy if np.linalg.norm(line[1] - line[0]) > 1e-8]
    faces, cuts, dangles, invalid = polygonize_full(unary_union(lines))
    complete = all(g.is_empty for g in (cuts, dangles, invalid))
    selected = []
    for face in faces.geoms:
        point = face.representative_point()
        x, y = point.x, point.y
        a, b = xy[:, 0], xy[:, 1]
        crosses = (a[:, 1] > y) != (b[:, 1] > y)
        indexes = np.flatnonzero(crosses)
        if len(indexes):
            v, w = a[indexes], b[indexes]
            hit = v[:, 0] + (y - v[:, 1]) * (w[:, 0] - v[:, 0]) / (w[:, 1] - v[:, 1])
            if np.count_nonzero(hit > x) % 2:
                selected.append(face)
    return selected, complete


def _section(meshes, height):
    # Apply the even/odd fill rule within each part. Applying it once to all
    # parts would incorrectly turn their overlaps into holes.
    polygons = []
    complete = True
    for mesh in meshes:
        faces, closed = _cut_part(mesh, height)
        polygons.extend(faces)
        complete &= closed
    if not polygons:
        return [], complete
    solid = unary_union(polygons)
    return ([solid] if isinstance(solid, Polygon) else list(solid.geoms)), complete


def _bed_contact(meshes, bounds):
    low, high = bounds[:, 2]
    if low > 0.01 or high <= 0:
        return 0.0
    start = max(low, 0)
    polygons, closed = _section(meshes, start + min(0.001, (high - start) / 1000))
    return _number(sum(p.area for p in polygons)) if closed else None


def _dimensions(polygon):
    rectangle = polygon.minimum_rotated_rectangle
    corners = np.asarray(rectangle.exterior.coords)
    lengths = np.linalg.norm(np.diff(corners, axis=0), axis=1)
    return _number(max(lengths)), _number(min(lengths))


def _island(polygon):
    length, width = _dimensions(polygon)
    center = polygon.centroid
    holes = []
    for ring in polygon.interiors:
        hole = Polygon(ring)
        long, short = _dimensions(hole)
        centroid = hole.centroid
        entry = {
            "center_xy": _vector([centroid.x, centroid.y]),
            "length_mm": long,
            "width_mm": short,
            "area_mm2": _number(hole.area),
        }
        # An equal-area diameter is reported only for nearly circular contours.
        circularity = 4 * math.pi * hole.area / hole.length**2
        if circularity >= 0.98:
            entry["round_diameter_mm"] = _number(2 * math.sqrt(hole.area / math.pi))
        holes.append(entry)
    return {
        "center_xy": _vector([center.x, center.y]),
        "length_mm": length,
        "width_mm": width,
        "thickest_mm": _number(2 * maximum_inscribed_circle(polygon).length),
        "area_mm2": _number(polygon.area),
        "holes": holes,
    }


def _ligament(polygon):
    """Boundary distances detect thin ligaments around holes and thin whole islands."""
    rings = [polygon.exterior, *polygon.interiors]
    distances = [_dimensions(polygon)[1]]
    for i, first in enumerate(rings):
        distances.extend(first.distance(second) for second in rings[i + 1 :])
    return min(distances)


def measure_mesh(mesh, *, z=-1, min_wall=0, object_id="", name="", parts=None):
    """Measure a positioned mesh and sample explicitly described boundary gaps."""
    mesh = _mesh(mesh)
    if not math.isfinite(z) or not math.isfinite(min_wall) or min_wall < 0:
        raise ValueError(
            "Section height and wall threshold must be finite, with a nonnegative threshold."
        )
    parts = parts or [(name, mesh)]
    meshes = [piece for _, piece in parts]
    bounds = mesh.bounds
    size = mesh.extents
    epsilon = min(0.001, size[2] * 0.001)
    result = {
        "id": object_id,
        "name": name,
        "size_mm": _vector(size),
        "from_xyz": _vector(bounds[0]),
        "to_xyz": _vector(bounds[1]),
        "parts": [
            {
                "name": label,
                "size_mm": _vector(piece.extents),
                "volume_mm3": _number(abs(piece.volume)) if piece.is_watertight else None,
                "surface_mm2": _number(piece.area),
                "watertight": bool(piece.is_watertight),
            }
            for label, piece in parts
        ],
        "on_bed_mm2": _bed_contact(meshes, bounds),
        "on_bed_method": "XY section just above Z=0, a geometric approximation",
    }
    if z >= 0:
        islands, complete = _section(meshes, z)
        result["section"] = {
            "z": z,
            "islands": [_island(p) for p in islands],
            "complete": complete,
        }
    if min_wall:
        heights = np.linspace(bounds[0, 2] + epsilon, bounds[1, 2] - epsilon, 9)
        if z >= 0 and bounds[0, 2] < z < bounds[1, 2]:
            heights = np.unique(np.append(heights, z))
        findings = []
        smallest = None
        complete = True
        for height in heights:
            polygons, closed = _section(meshes, height)
            complete = complete and closed
            for polygon in polygons:
                gap = _ligament(polygon)
                smallest = gap if smallest is None else min(smallest, gap)
                if gap + 1e-7 < min_wall:
                    findings.append({"z": _number(height), "boundary_gap_mm": _number(gap)})
        result["wall_check"] = {
            "method": "Sampled XY island widths and distances between separate boundary rings",
            "threshold_mm": min_wall,
            "samples": len(heights),
            "complete_sections": complete,
            "smallest_boundary_gap_mm": _number(smallest) if smallest is not None else None,
            "below_threshold": findings,
            "limitations": "Does not measure every local wall, inclined wall or physical print thickness.",
        }
        result["thin_walls"] = (
            f"Sampled boundary gaps below {min_wall:g} mm at {len(findings)} sections."
            if findings
            else f"No sampled boundary gaps below {min_wall:g} mm. Unsampled walls are unverified."
        )
    else:
        result["thin_walls"] = (
            "Not checked. Set a positive min_wall for sampled XY boundary checks."
        )
    return result


def print_risks(objects, bed=(256, 256)):
    """Return per-plate geometric heuristics with explicit finite scope."""
    if len(bed) != 2 or not all(math.isfinite(x) and x > 0 for x in bed):
        raise ValueError("Bed dimensions must be two positive finite numbers.")
    plates = defaultdict(list)
    for obj in objects:
        plates[obj.get("plate", 1)].append(obj)
    reports = []
    for plate, items in sorted(plates.items()):
        risks = []
        for obj in items:
            mesh = _mesh(obj["mesh"])
            bounds, size = mesh.bounds, mesh.extents

            def warn(message, advice):
                risks.append(
                    {
                        "object": obj.get("name", ""),
                        "id": obj.get("id", ""),
                        "risk": message,
                        "advice": advice,
                    }
                )

            if bounds[0, 2] > 0.05:
                warn(
                    "Geometry starts above the bed.",
                    "Review the saved Z placement and supports in Bambu Studio.",
                )
            if bounds[0, 2] < -0.05:
                warn(
                    "Geometry extends below the bed.",
                    "Review the saved Z placement in Bambu Studio.",
                )
            if np.any(bounds[0, :2] < -0.05) or np.any(bounds[1, :2] > np.asarray(bed) + 0.05):
                warn(
                    "Geometry extends beyond the rectangular bed bounds.",
                    "Check the original plate layout in Bambu Studio.",
                )
            if not mesh.is_watertight:
                warn(
                    "Triangle mesh is not watertight.",
                    "Inspect the mesh and the resulting sliced contours.",
                )
            if size[2] / max(min(size[:2]), 1e-9) > 5:
                warn(
                    "Object height exceeds five times its smallest XY extent.",
                    "Review adhesion, a brim and print orientation in Bambu Studio.",
                )
            if bounds[0, 2] <= 0.01:
                contact = _bed_contact(obj.get("meshes", [mesh]), bounds)
                if contact is not None and contact < 100:
                    warn(
                        f"Adhesion heuristic — sampled bed contact is {contact:.1f} mm², below 100 mm².",
                        "Review adhesion, a brim and print orientation in Bambu Studio.",
                    )
        reports.append(
            {
                "plate": plate,
                "objects": len(items),
                "risks": risks or "none found",
                "method": "Geometric heuristics for bed bounds, contact and aspect ratio. Physical behavior is unverified.",
            }
        )
    return reports
