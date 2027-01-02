"""Read the build instances and saved plate layout of a Bambu Studio 3MF."""

import io
import json
import math
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from dataclasses import dataclass
from functools import cached_property
from hashlib import sha256
from pathlib import Path

import numpy as np
import trimesh

from .model_xml import PRODUCTION, metadata, tag, triangle_mesh
from .workspace import WorkspaceInputError, file_stamp

MAIN = "3D/3dmodel.model"
MODEL_SETTINGS = "Metadata/model_settings.config"
PROJECT_SETTINGS = "Metadata/project_settings.config"


@dataclass
class Part:
    name: str
    slot: int
    mesh: trimesh.Trimesh


@dataclass
class Instance:
    id: int
    name: str
    plate: int
    parts: list[Part]

    @cached_property
    def mesh(self) -> trimesh.Trimesh:
        if len(self.parts) == 1:
            return self.parts[0].mesh
        return trimesh.util.concatenate([p.mesh for p in self.parts])

    def summary(self):
        return {
            "id": self.id,
            "name": self.name,
            "center_xy": self.mesh.bounds.mean(axis=0)[:2].round(1).tolist(),
            "size_mm": self.mesh.extents.round(1).tolist(),
            "filaments": sorted({p.slot for p in self.parts}),
            "parts": len(self.parts),
        }


@dataclass
class Project:
    path: Path
    digest: str
    settings: dict
    bed: tuple[float, float]
    plates: dict[int, str]
    objects: list[Instance]
    warnings: list[str]
    source_stamp: tuple[int, ...] | None = None


def _transform(element):
    matrix = np.eye(4)
    if "transform" in element.attrib:
        # 3MF stores a row-vector 4 x 3 affine transform. Trimesh uses column vectors.
        values = [float(v) for v in element.attrib["transform"].split()]
        matrix[:3] = np.asarray(values).reshape(4, 3).T
        if not np.isfinite(matrix).all() or np.linalg.det(matrix[:3, :3]) == 0:
            raise WorkspaceInputError("Invalid 3MF transform.")
    return matrix


def _model(archive, path):
    if not path.startswith("3D/") or ".." in path.split("/") or not path.endswith(".model"):
        raise WorkspaceInputError("Invalid internal 3MF model path.")
    root = ET.fromstring(archive.read(path))
    if root.tag != tag("model") or root.get("unit", "millimeter") != "millimeter":
        raise WorkspaceInputError("Expected 3MF geometry in millimetres.")
    return root


def _parts(archive, root, item, config, offset, warnings, main=MAIN):
    """Expand component references inside this archive only, applying each transform once."""
    info = metadata(config)
    source_name = next(
        (o.get("name") for o in root.iter(tag("object")) if o.get("id") == item.attrib["objectid"]),
        None,
    )
    name = info.get("name") or source_name or f"Object {item.attrib['objectid']}"
    settings = {p.attrib["id"]: p for p in config.findall("part")}
    parts = []

    def visit(document, path, node, parent, ancestors):
        key = node.attrib["objectid"]
        target = node.get(f"{{{PRODUCTION}}}path", path).lstrip("/")
        if (target, key) in ancestors or len(ancestors) >= 32:
            raise WorkspaceInputError("Cyclic or excessively deep 3MF component tree.")
        if target != path:
            document = _model(archive, target)
        obj = next((o for o in document.iter(tag("object")) if o.get("id") == key), None)
        if obj is None:
            raise WorkspaceInputError("Missing referenced 3MF object.")
        transform = parent @ _transform(node)
        mesh = obj.find(tag("mesh"))
        if mesh is None:
            for child in obj.findall(f"{tag('components')}/{tag('component')}"):
                visit(document, target, child, transform, ancestors | {(target, key)})
            return
        cfg = settings.get(key)
        if cfg is not None and cfg.get("subtype", "normal_part") != "normal_part":
            warnings.append(f"{name}: omitted {cfg.get('subtype')} from mesh inspection.")
            return
        meta = metadata(cfg) if cfg is not None else {}
        slot = int(meta.get("extruder", 0)) or int(info.get("extruder", 1)) or 1
        shape = triangle_mesh(mesh).apply_transform(transform)
        parts.append(Part(meta.get("name") or obj.get("name") or name, slot, shape))

    visit(root, main, item, offset, set())
    if not parts:
        raise WorkspaceInputError("Build item has no model geometry.")
    return name, parts


def _bed(settings, warnings):
    if not settings.get("printable_area"):
        warnings.append("Printable area absent. Plate preview assumes a 256 × 256 mm bed.")
        return (256.0, 256.0)
    xy = np.array([[float(x) for x in point.split("x")] for point in settings["printable_area"]])
    size = np.ptp(xy, axis=0)
    if size.shape != (2,) or not np.isfinite(size).all() or min(size) <= 0:
        raise WorkspaceInputError("Invalid printable area.")
    if len(xy) != 4 or np.any(xy.min(axis=0) != 0):
        warnings.append("Bed checks use a rectangular bounding box with origin at zero.")
    return tuple(size.tolist())


def _layout(config):
    plates, placement = {}, {}
    for i, element in enumerate(config.findall("plate"), 1):
        info = metadata(element)
        number = int(info.get("plater_id", i))
        if number in plates or number <= 0:
            raise WorkspaceInputError("Invalid or repeated plate number.")
        plates[number] = info.get("plater_name", "")
        for instance in element.findall("model_instance"):
            m = metadata(instance)
            key = m["object_id"], int(m.get("instance_id", 0))
            if key in placement:
                raise WorkspaceInputError("Ambiguous 3MF instance placement.")
            placement[key] = number
    return plates or {1: ""}, placement


def _read(archive, path, digest):
    members = set(archive.namelist())
    if len(members) != len(archive.infolist()):
        raise WorkspaceInputError("Duplicate 3MF archive members.")
    mains = [name for name in members if name.casefold() == MAIN.casefold()]
    if len(mains) != 1 or mains[0] not in {MAIN, "3D/3dModel.model"}:
        raise WorkspaceInputError("Missing or ambiguous 3MF main model.")
    main = mains[0]
    root = _model(archive, main)
    has_model, has_settings = MODEL_SETTINGS in members, PROJECT_SETTINGS in members
    warnings = []
    if has_model != has_settings:
        raise WorkspaceInputError("Incomplete Bambu Studio metadata. Save the project again.")
    if has_settings:
        settings = json.loads(archive.read(PROJECT_SETTINGS))
        if not isinstance(settings, dict):
            raise WorkspaceInputError("Missing Bambu Studio project settings.")
        config = ET.fromstring(archive.read(MODEL_SETTINGS))
    else:
        settings = {}
        config = ET.Element("config")
        warnings.append(
            "No saved Bambu Studio print profile. Geometry inspection only; "
            "the displayed plate is assumed. Save a printer and process profile "
            "in Bambu Studio before slicing or exporting print experiments."
        )
    configs = {o.attrib["id"]: o for o in config.findall("object")}
    plates, placement = _layout(config)
    bed = _bed(settings, warnings)
    objects = []
    counts = Counter()
    # Studio arranges plates on a grid with a 20% gap. Build translations are
    # global, while the inspection and measurement APIs use plate-local XY.
    columns = math.ceil(math.sqrt(len(plates)))
    origins = {}
    for index, number in enumerate(plates):
        row, column = divmod(index, columns)
        transform = np.eye(4)
        transform[:2, 3] = (-column * bed[0] * 1.2, row * bed[1] * 1.2)
        origins[number] = transform
    for item in root.findall(f"{tag('build')}/{tag('item')}"):
        key = item.attrib["objectid"]
        pair = key, counts[key]
        counts[key] += 1
        number = placement.get(pair)
        # Single-plate Studio CLI exports can omit the instance list completely.
        if number is None and len(plates) == 1 and not placement:
            number = next(iter(plates))
        if item.get("printable", "1") in ("0", "false") or number is None:
            warnings.append(f"Skipped unprintable or unassigned build instance {pair}.")
            continue
        name, parts = _parts(
            archive,
            root,
            item,
            configs.get(key, ET.Element("object")),
            origins[number],
            warnings,
            main,
        )
        objects.append(Instance(len(objects) + 1, name, number, parts))
    if not objects:
        raise WorkspaceInputError("No printable objects assigned to the project plates.")
    return Project(path, digest, settings, bed, plates, objects, warnings)


def read_project(path: Path) -> Project:
    # Capture identity before reading. Studio can replace the archive while we parse it.
    stamp = file_stamp(path)
    data = path.read_bytes()
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            project = _read(archive, path, sha256(data).hexdigest())
            project.source_stamp = stamp
            return project
    except WorkspaceInputError:
        raise
    except (ValueError, KeyError, TypeError, ET.ParseError, zipfile.BadZipFile) as exc:
        raise WorkspaceInputError(
            "Invalid Bambu Studio 3MF. Check the saved profile, build and model references."
        ) from exc
