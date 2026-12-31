"""Build the PLAY pilot from its Python generator and source assembly transforms.

This module runs only in the build worker, in an isolated copy of the explicitly
selected source directory. No CAD dimensions or assembly motion are recreated here.
"""

import ast
import base64
import contextlib
import importlib.util
import itertools
import math
import os
import sys
from pathlib import Path

import numpy as np
import trimesh
from manifold3d import Manifold, Mesh64

THRESHOLD_MM3 = 0.0005
EXCLUDED_PAIR = frozenset(("play", "tip"))


def _rotation(angles):
    x, y, z = np.radians(angles)
    rx = np.array([[1, 0, 0], [0, math.cos(x), -math.sin(x)], [0, math.sin(x), math.cos(x)]])
    ry = np.array([[math.cos(y), 0, math.sin(y)], [0, 1, 0], [-math.sin(y), 0, math.cos(y)]])
    rz = np.array([[math.cos(z), -math.sin(z), 0], [math.sin(z), math.cos(z), 0], [0, 0, 1]])
    matrix = np.eye(4)
    matrix[:3, :3] = rz @ ry @ rx
    return matrix


class _Placed:
    """Record the same translate/rotate calls the source applies to a printable part."""

    def __init__(self, mesh, solid, matrix=None):
        self.mesh = mesh
        self.solid = solid
        self.matrix = np.eye(4) if matrix is None else matrix

    def translate(self, vector):
        transform = np.eye(4)
        transform[:3, 3] = vector
        return _Placed(self.mesh, self.solid.translate(vector), transform @ self.matrix)

    def rotate(self, angles):
        return _Placed(self.mesh, self.solid.rotate(angles), _rotation(angles) @ self.matrix)


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    # A same-size edit in the same second can match Python's .pyc cache key.
    # Compile this snapshot even if a cached module exists next to it.
    exec(compile(path.read_bytes(), str(path), "exec"), module.__dict__)
    return module


def _sources(directory):
    """Find constructor and assembly locations in the actual supplied source."""
    tree = ast.parse((directory / "design.py").read_text())
    definitions = {
        node.name: node.lineno for node in tree.body if isinstance(node, ast.FunctionDef)
    }
    links = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign) or not any(
            isinstance(target, ast.Name) and target.id == "pieces" for target in node.targets
        ):
            continue
        for key, value in zip(node.value.keys, node.value.values):
            constructor = next(
                (
                    child.func.id
                    for child in ast.walk(value)
                    if isinstance(child, ast.Call) and isinstance(child.func, ast.Name)
                ),
                None,
            )
            links[key.value] = f"design.py:{definitions.get(constructor, value.lineno)}"
    assembly = ast.parse((directory / "test.py").read_text())
    for node in ast.walk(assembly):
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if not isinstance(target, ast.Subscript):
                continue
            if not isinstance(target.value, ast.Name) or target.value.id != "p":
                continue
            key = target.slice
            if isinstance(key, ast.BinOp):
                key = key.left
            if isinstance(key, ast.Constant) and isinstance(key.value, str):
                links.setdefault(key.value, f"test.py:{node.lineno}")
        if isinstance(node.value, ast.Dict):
            for key, value in zip(node.value.keys, node.value.values):
                if isinstance(key, ast.Constant) and isinstance(key.value, str):
                    links.setdefault(key.value, f"test.py:{value.lineno}")
    return links


def _mesh_metadata(mesh):
    return {
        "bounds_mm": mesh.bounds.tolist(),
        "volume_mm3": float(mesh.volume),
        "triangles": len(mesh.faces),
    }


def _diameters(mesh):
    vertices = np.asarray(mesh.vertices)
    ends = []
    for x in (vertices[:, 0].min(), vertices[:, 0].max()):
        end = vertices[np.abs(vertices[:, 0] - x) < 1e-5]
        if len(end) < 8:
            raise ValueError("Coupon has no measurable end cross section")
        # The end faces exclude the joining plate. Both Y extrema remain on
        # the cylindrical arc even though its underside and diagonals are cut.
        ends.append(float(np.ptp(end[:, 1])))
    return dict(zip(("left", "right"), ends))


def _matrix_list(matrix):
    return matrix.T.reshape(-1).tolist()


def _check_rigid_transform(placed, mesh):
    vertices = mesh.vertices @ placed.matrix[:3, :3].T + placed.matrix[:3, 3]
    actual = np.asarray(placed.solid.bounding_box()).reshape(2, 3)
    bounds = np.array([vertices.min(axis=0), vertices.max(axis=0)])
    if not np.allclose(bounds, actual, atol=1e-5, rtol=0):
        raise ValueError(f"Unsupported assembly transform for {placed.mesh}")


def _check_part_geometry(name, solid, reference):
    """Reject local assembly edits even when they retain the printable bounds."""
    difference = (reference - solid).volume() + (solid - reference).volume()
    if not math.isfinite(difference) or abs(difference) > 1e-4:
        raise ValueError(f"Assembly geometry differs from exported STL for {name}")


def _auxiliary_transform(reference, actual):
    """Share source envelopes only after proving the affine mesh matches the solid."""
    a = np.asarray(reference.bounding_box()).reshape(2, 3)
    b = np.asarray(actual.bounding_box()).reshape(2, 3)
    if np.any(a[1] - a[0] <= 0):
        return None
    scale = (b[1] - b[0]) / (a[1] - a[0])
    translation = b[0] - a[0] * scale
    origin, target = reference.to_mesh64(), actual.to_mesh64()
    if not (
        np.array_equal(origin.tri_verts, target.tri_verts)
        and np.allclose(
            origin.vert_properties[:, :3] * scale + translation,
            target.vert_properties[:, :3],
            rtol=0,
            atol=1e-7,
        )
    ):
        # Equivalent solids can have different triangulations.
        transformed = reference.scale(scale).translate(translation)
        difference = (transformed - actual).volume() + (actual - transformed).volume()
        if abs(difference) > 1e-4:
            return None
    matrix = np.eye(4)
    matrix[:3, :3] = np.diag(scale)
    matrix[:3, 3] = translation
    return matrix


def _collisions(parts, *, exclude=EXCLUDED_PAIR, moving=None):
    bounds = {name: np.asarray(solid.bounding_box()).reshape(2, 3) for name, solid in parts.items()}
    hits, exclusions = [], []
    for a, b in itertools.combinations(parts, 2):
        if moving is not None and moving not in (a, b):
            continue
        extent = np.minimum(bounds[a][1], bounds[b][1]) - np.maximum(bounds[a][0], bounds[b][0])
        if min(extent) < 1e-5:
            continue
        intersection = parts[a] ^ parts[b]
        volume = float(intersection.volume())
        if volume < THRESHOLD_MM3:
            continue
        hit = {
            "pair": [a, b],
            "volume_mm3": volume,
            "bounds_mm": np.asarray(intersection.bounding_box()).reshape(2, 3).tolist(),
        }
        if frozenset((a, b)) == exclude:
            exclusions.append(hit)
        else:
            # Keep the actual Boolean surface in world mm for the WebGL overlay.
            # It is separate from the pickable source geometry.
            mesh = intersection.to_mesh64()
            triangles = mesh.vert_properties[mesh.tri_verts, :3].astype("<f4")
            hit["triangles_f32"] = base64.b64encode(triangles.tobytes()).decode("ascii")
            hits.append(hit)
    return hits, exclusions


def _summary(frames):
    collisions = {}
    for frame in frames:
        for hit in frame["hits"]:
            pair = tuple(sorted(hit["pair"]))
            stroke = frame["stroke_mm"]
            if pair not in collisions:
                collisions[pair] = {
                    "pair": list(pair),
                    "first_mm": stroke,
                    "last_mm": stroke,
                    "max_mm3": 0,
                    "peak_mm": stroke,
                    "onset_bracket_mm": [max(0, round(stroke - 0.05, 2)), stroke],
                }
            value = collisions[pair]
            value["last_mm"] = stroke
            if hit["volume_mm3"] > value["max_mm3"]:
                value["max_mm3"] = hit["volume_mm3"]
                value["peak_mm"] = stroke
    return list(collisions.values())


def build(directory: Path) -> dict:
    """Generate and validate the selected Stand source in a fresh build worker.

    The worker must set its current directory to this local copy. Source files
    execute as Python, so the caller owns workspace consent and process isolation.
    """
    directory = Path(directory).resolve(strict=True)
    if Path.cwd().resolve() != directory:
        raise ValueError("Build worker must run in its copied source directory")
    previous = {key: sys.modules.get(key) for key in ("design", "_bambu_loop_play_assembly")}
    previous_fit = os.environ.pop("PLAY_FIT", None)
    old_path = sys.path[:]
    sys.path.insert(0, str(directory))
    try:
        return _build(directory)
    finally:
        sys.path[:] = old_path
        if previous_fit is not None:
            os.environ["PLAY_FIT"] = previous_fit
        for key, value in previous.items():
            if value is None:
                sys.modules.pop(key, None)
            else:
                sys.modules[key] = value


def _build(directory):
    # Generator diagnostics remain in the worker log, never in the JSON return value.
    with contextlib.redirect_stdout(sys.stderr):
        design = _load("design", directory / "design.py")
    (directory / "stl").mkdir(exist_ok=True)
    meshes, metadata, dimensions, exported_solids = {}, {}, {}, {}
    for name, piece in design.pieces.items():
        mesh = design.mesh(piece.m)
        if not mesh.is_volume or len(piece.m.decompose()) != 1:
            raise ValueError(f"{name} must be a single closed oriented solid")
        path = directory / "stl" / f"{name}.stl"
        mesh.export(path, file_type="stl")
        # STL quantizes vertices to float32. Compare against what was actually
        # written for printing, rather than the generator's higher precision solid.
        exported = trimesh.load(path, force="mesh")
        exported_solids[name] = Manifold(
            Mesh64(
                vert_properties=np.ascontiguousarray(exported.vertices),
                tri_verts=np.array(exported.faces, dtype=np.uint64),
            )
        )
        meshes[name] = mesh
        metadata[name] = _mesh_metadata(mesh)
        dimensions[name] = mesh.extents.tolist()
    assembly = _load("_bambu_loop_play_assembly", directory / "test.py")
    real_part = assembly.part
    verified_parts = {}

    def checked_part(name):
        solid = real_part(name)
        # Manifold solids are immutable. Retain the checked object itself so its
        # identity cannot be recycled, while limiting the cache to one per name.
        if verified_parts.get(name) is not solid:
            _check_part_geometry(name, solid, exported_solids[name])
            verified_parts[name] = solid
        return _Placed(name, solid)

    links = _sources(directory)
    auxiliary, frames, assembly_sizes = {}, [], {}
    for index in range(111):
        stroke = round(index * 0.05, 2)
        assembly.part = checked_part
        try:
            traced = assembly.assembly(stroke)
        finally:
            assembly.part = real_part
        solids = {
            key: value.solid if isinstance(value, _Placed) else value
            for key, value in traced.items()
        }
        placements = {}
        for name, value in traced.items():
            if isinstance(value, _Placed):
                _check_rigid_transform(value, meshes[value.mesh])
                mesh_name, matrix = value.mesh, value.matrix
                links[name] = links[value.mesh]
            else:
                mesh_name = "aux-" + name
                if name not in auxiliary:
                    auxiliary[name] = value
                    mesh = design.mesh(value)
                    mesh.export(directory / "stl" / f"{mesh_name}.stl", file_type="stl")
                    metadata[mesh_name] = _mesh_metadata(mesh)
                    dimensions[mesh_name] = mesh.extents.tolist()
                matrix = _auxiliary_transform(auxiliary[name], value)
                if matrix is None:
                    mesh_name += f"-{index}"
                    mesh = design.mesh(value)
                    mesh.export(directory / "stl" / f"{mesh_name}.stl", file_type="stl")
                    metadata[mesh_name] = _mesh_metadata(mesh)
                    dimensions[mesh_name] = mesh.extents.tolist()
                    matrix = np.eye(4)
                for prefix in ("head", "spring", "lockB", "lockK", "tip", "play"):
                    if name.startswith(prefix):
                        links[name] = links[prefix]
                        break
            placements[name] = {"mesh": mesh_name, "matrix": _matrix_list(matrix)}
        hits, exclusions = _collisions(solids)
        frames.append(
            {"stroke_mm": stroke, "parts": placements, "hits": hits, "excluded_hits": exclusions}
        )
        if stroke in (0, 2.75, 5.5):
            all_bounds = np.array([solid.bounding_box() for solid in solids.values()]).reshape(
                -1, 2, 3
            )
            assembly_sizes[str(stroke)] = (
                all_bounds[:, 1].max(axis=0) - all_bounds[:, 0].min(axis=0)
            ).tolist()
    return {
        "dimensions_mm": dimensions,
        "diameters_mm": _diameters(meshes["pin"]),
        "meshes": metadata,
        "sources": links,
        "assembly_sizes_mm": assembly_sizes,
        "frames": frames,
        "collisions": _summary(frames),
        "check": {
            "kind": "discrete_geometry",
            "stroke_mm": [0, 5.5],
            "step_mm": 0.05,
            "samples": 111,
            "threshold_mm3": THRESHOLD_MM3,
            "excluded_pairs": [
                {
                    "pair": ["play", "tip"],
                    "reason": "Source scan excludes intentional actuator travel into the switch envelope",
                }
            ],
            "limits": "Sampled rigid geometry only. Onset is a sample bracket. No force, friction, backlash, deformation or printability simulation.",
        },
    }


if __name__ == "__main__":
    from .play_state import write_json

    directory = Path.cwd()
    write_json(directory / "geometry.json", build(directory))
