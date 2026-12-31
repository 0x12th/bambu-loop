"""Replace meshes in translation-only Bambu plates while retaining their print setup.

Supports PLAY Fit/Stand and a single registered CadQuery part.
It deliberately fails on layouts it cannot map to the source STL coordinates.
"""

import json
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from hashlib import sha256
from pathlib import Path
from xml.dom import minidom

import numpy as np
import trimesh
from scipy.spatial import cKDTree

CORE = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
PRODUCTION = "http://schemas.microsoft.com/3dmanufacturing/production/2015/06"
NAMES = {"Образец посадок": "fit", "Пробная ось": "pin", "Втулка": "bearing"}
STAND_NAMES = {
    "Основание": "base",
    "Клавиша": "key",
    "Внутренняя рамка": "inner",
    "Наружная рамка": "outer",
    "Втулка": "bearing",
}
TOLERANCE_MM = 0.00001
ET.register_namespace("", CORE)
ET.register_namespace("p", PRODUCTION)  # requiredextensions="p" refers to this literal prefix


def _hash(data: bytes) -> str:
    return sha256(data).hexdigest()


def _tag(name: str) -> str:
    return f"{{{CORE}}}{name}"


def _metadata(element: ET.Element) -> dict:
    return {e.get("key"): e.get("value") for e in element.findall("metadata")}


def _translation(text: str | None) -> np.ndarray:
    values = np.fromstring(text or "1 0 0 0 1 0 0 0 1 0 0 0", sep=" ")
    if len(values) != 12 or not np.isfinite(values).all():
        raise ValueError("Invalid 3MF transform")
    if not np.allclose(values[:9], np.eye(3).reshape(-1), atol=1e-10, rtol=0):
        raise ValueError("Plate adapter supports translation-only layouts")
    return values[9:]


def _mesh(element: ET.Element, *, merge: bool = False) -> trimesh.Trimesh:
    vertices = element.find(_tag("vertices"))
    triangles = element.find(_tag("triangles"))
    if vertices is None or triangles is None:
        raise ValueError("Missing mesh vertices or triangles")
    vv = [[float(v.attrib[k]) for k in ("x", "y", "z")] for v in vertices]
    ff = [[int(v.attrib[k]) for k in ("v1", "v2", "v3")] for v in triangles]
    if not vv or not ff:
        raise ValueError("Empty mesh")
    m = trimesh.Trimesh(vertices=vv, faces=ff, process=False)
    if merge:
        m.merge_vertices()
    _validate_mesh(m)
    return m


def _validate_mesh(mesh: trimesh.Trimesh) -> None:
    if (
        not isinstance(mesh, trimesh.Trimesh)
        or not np.isfinite(mesh.vertices).all()
        or not mesh.is_volume
        or mesh.body_count != 1
    ):
        raise ValueError("Each plate part must be one finite, closed, oriented solid")


def _same_mesh(old: trimesh.Trimesh, offset: np.ndarray, new: trimesh.Trimesh) -> bool:
    """Match vertices within tolerance, then compare every triangle's connectivity.

    Decimal rounding alone splits near-identical coordinates across rounding
    boundaries. Nearest vertices only locate candidates. Coordinates must pass
    the tolerance and the vertex correspondence must be one-to-one.
    """
    if old.vertices.shape != new.vertices.shape or old.faces.shape != new.faces.shape:
        return False
    vertices = old.vertices + offset
    distances, correspondence = cKDTree(vertices).query(new.vertices, k=2, p=np.inf)
    if (
        np.any(distances[:, 0] > TOLERANCE_MM)
        or np.any(distances[:, 1] <= TOLERANCE_MM)
        or len(np.unique(correspondence[:, 0])) != len(vertices)
    ):
        return False
    correspondence = correspondence[:, 0]
    # Winding and closed-solid checks are performed separately. Here triangle
    # and vertex order may differ, while multiplicity and connectivity must agree.
    old_faces = sorted(tuple(sorted(face)) for face in old.faces)
    new_faces = sorted(tuple(sorted(face)) for face in np.asarray(correspondence)[new.faces])
    return old_faces == new_faces


def _same_surface(old: trimesh.Trimesh, offset: np.ndarray, new: trimesh.Trimesh) -> bool:
    """CAD exporters can triangulate the same planar face differently.

    Only for single-part CAD registration. Require a vertex bijection, then
    compare both directed solid differences on the template's vertex grid.
    """
    if old.vertices.shape != new.vertices.shape or old.faces.shape != new.faces.shape:
        return False
    points = old.vertices + offset
    distance, indices = cKDTree(points).query(new.vertices)
    if distance.max() > 2e-5 or len(np.unique(indices)) != len(points):
        return False
    aligned = new.copy()
    aligned.vertices = old.vertices[indices]
    _validate_mesh(aligned)
    return all(
        trimesh.boolean.difference(pair, engine="manifold").is_empty
        for pair in ((old, aligned), (aligned, old))
    )


def _write_mesh(element: ET.Element, mesh: trimesh.Trimesh, offset: np.ndarray) -> None:
    element.clear()
    vertices = ET.SubElement(element, _tag("vertices"))
    triangles = ET.SubElement(element, _tag("triangles"))
    for vector in mesh.vertices - offset:
        ET.SubElement(
            vertices,
            _tag("vertex"),
            {axis: format(float(value), ".10g") for axis, value in zip("xyz", vector)},
        )
    for face in mesh.faces:
        ET.SubElement(
            triangles,
            _tag("triangle"),
            {f"v{i + 1}": str(int(value)) for i, value in enumerate(face)},
        )


def prepare_fit(template: Path, stl_dir: Path, destination: Path) -> dict:
    """Prepare the three-object v12b Fit plate using its original print settings."""
    return _prepare(template, stl_dir, destination, NAMES, Counter(NAMES.values()), "Fit")


def prepare_stand(template: Path, stl_dir: Path, destination: Path) -> dict:
    """Prepare Stand's six objects, including both separately placed bearings.

    Instance bounds describe each original template mesh in source coordinates.
    They remain available when the first generated revision already has an edit.
    """
    expected = Counter({"base": 1, "key": 1, "inner": 1, "outer": 1, "bearing": 2})
    return _prepare(template, stl_dir, destination, STAND_NAMES, expected, "Stand")


def prepare_single(template: Path, stl_dir: Path, destination: Path, part: str) -> dict:
    """One named CAD solid per plate. Register at XY centre and bottom Z."""
    with zipfile.ZipFile(template) as archive:
        settings = ET.fromstring(archive.read("Metadata/model_settings.config"))
    objects = settings.findall("object")
    if len(objects) != 1 or not (name := _metadata(objects[0]).get("name")):
        raise ValueError("Expected one named Bambu object")
    return _prepare(template, stl_dir, destination, {name: part}, Counter([part]), "Plate")


def _prepare(
    template: Path,
    stl_dir: Path,
    destination: Path,
    names: dict,
    expected: Counter,
    label: str,
) -> dict:
    """Preserve source offsets, placements and settings, replacing only changed meshes.

    PLAY requires matching connectivity. A single CAD part may have retriangulated
    planar faces. Unsupported component trees and rotations fail explicitly.
    """
    template = template.resolve(strict=True)
    stl_dir = stl_dir.resolve(strict=True)
    destination = destination.resolve()
    if destination == template or destination.suffix.lower() != ".3mf":
        raise ValueError("Destination must be a separate .3mf file")
    original = template.read_bytes()
    with zipfile.ZipFile(template) as archive:
        members = archive.infolist()
        if len({member.filename for member in members}) != len(members):
            raise ValueError("Duplicate 3MF members are unsupported")
        data = {member.filename: archive.read(member) for member in members}
    if any(name.endswith(".gcode") for name in data):
        raise ValueError(f"Use the unsliced {label} project as the template")
    required = {
        "3D/3dmodel.model",
        "Metadata/model_settings.config",
        "Metadata/project_settings.config",
    }
    if not required <= data.keys():
        raise ValueError("Template lacks the Bambu project settings or model")
    json.loads(data["Metadata/project_settings.config"])
    root = ET.fromstring(data["3D/3dmodel.model"])
    settings = ET.fromstring(data["Metadata/model_settings.config"])
    if root.tag != _tag("model") or root.get("unit") != "millimeter":
        raise ValueError(f"{label} project must use millimetres")
    resources, build = root.find(_tag("resources")), root.find(_tag("build"))
    count = sum(expected.values())
    if resources is None or build is None or len(resources) != count or len(build) != count:
        raise ValueError(f"{label} adapter requires exactly {count} separate objects")
    plates = settings.findall("plate")
    single = label == "Plate"
    if len(plates) != 1 or (not single and len(plates[0].findall("model_instance")) != count):
        raise ValueError(f"{label} adapter requires one plate with {count} instances")
    objects = {o.get("id"): o for o in resources}
    configs = {o.get("id"): o for o in settings.findall("object")}
    plate_instances = [_metadata(e).get("object_id") for e in plates[0].findall("model_instance")]
    # Studio CLI export without slicing can omit model_instance. There is
    # only one possible mapping with a single build item on a single plate.
    if single and not plate_instances:
        plate_instances = [build[0].get("objectid")]
    if (
        set(plate_instances) != set(objects)
        or len(set(plate_instances)) != count
        or set(configs) != set(objects)
    ):
        raise ValueError("Unexpected object or plate instance mapping")
    changed, translations, layout, mesh_paths = [], {}, [], set()
    replacements, instances, seen = {}, [], Counter()
    for item in build:
        object_id = item.get("objectid")
        config = configs.get(object_id)
        if config is None:
            raise ValueError("Build references an unknown object")
        instance_name = _metadata(config).get("name")
        part_name = names.get(instance_name)
        if part_name is None or seen[part_name] >= expected[part_name]:
            raise ValueError(f"Expected the {label} object names and instance counts")
        seen[part_name] += 1
        components = objects[object_id].find(_tag("components"))
        if components is None or len(components) != 1:
            raise ValueError(f"{label} adapter requires one mesh component per object")
        component = components[0]
        if np.any(_translation(component.get("transform"))):
            raise ValueError("Component transforms must be identity")
        mesh_path = component.get(f"{{{PRODUCTION}}}path", "").lstrip("/")
        if not mesh_path.startswith("3D/Objects/") or ".." in mesh_path.split("/"):
            raise ValueError("Unsupported mesh path")
        if mesh_path in mesh_paths or mesh_path not in data:
            raise ValueError("Missing or shared mesh component")
        mesh_paths.add(mesh_path)
        leaf = ET.fromstring(data[mesh_path])
        if leaf.tag != _tag("model") or leaf.get("unit") != "millimeter":
            raise ValueError("Leaf meshes must use millimetres")
        leaf_objects = leaf.findall(f"{_tag('resources')}/{_tag('object')}")
        if len(leaf_objects) != 1 or leaf_objects[0].get("id") != component.get("objectid"):
            raise ValueError("Unexpected leaf object mapping")
        old_element = leaf_objects[0].find(_tag("mesh"))
        if old_element is None:
            raise ValueError("Nested component meshes are unsupported")
        parts = config.findall("part")
        if len(parts) != 1 or parts[0].get("id") != component.get("objectid"):
            raise ValueError("Unexpected Bambu part mapping")
        part = parts[0]
        meta = _metadata(part)
        try:
            offset = np.array([float(meta[f"source_offset_{axis}"]) for axis in "xyz"])
        except (KeyError, ValueError) as error:
            raise ValueError("Original source offsets are required") from error
        if not np.isfinite(offset).all():
            raise ValueError("Invalid source offset")
        old_mesh = _mesh(old_element, merge=single)
        if single:
            if part.get("subtype") != "normal_part" or any(
                set(face.attrib) != {"v1", "v2", "v3"}
                for face in old_element.find(_tag("triangles"))
            ):
                raise ValueError("Modifiers and painted triangles cannot be remapped")
            # The imported geometry may already be in bed coordinates. Both
            # CAD and template use the same part-local reference, independent
            # of the origin recorded in the source file by Studio.
            origin = old_mesh.bounds.mean(axis=0)
            origin[2] = old_mesh.bounds[0, 2]
            offset = -origin
        translation = _translation(item.get("transform")) - offset
        translations.setdefault(part_name, translation.tolist())
        layout.append((part_name, offset.tolist(), item.attrib, component.attrib))
        source_stl = (stl_dir / f"{part_name}.stl").resolve(strict=True)
        if not source_stl.is_relative_to(stl_dir):
            raise ValueError("STL must remain inside its source directory")
        new_mesh = trimesh.load(source_stl, force="mesh")
        _validate_mesh(new_mesh)
        world_bounds = new_mesh.bounds + translation
        if (
            np.any(world_bounds[0, :2] < -TOLERANCE_MM)
            or np.any(world_bounds[1, :2] > 256 + TOLERANCE_MM)
            or abs(world_bounds[0, 2]) > TOLERANCE_MM
        ):
            raise ValueError("Changed mesh must retain the original bed placement and Z=0")
        instances.append(
            {
                "name": instance_name,
                "mesh": part_name,
                "translation_mm": translation.tolist(),
                "original_triangles": int(len(old_mesh.faces)),
                "original_bounds_mm": (old_mesh.bounds + offset).tolist(),
            }
        )
        if _same_mesh(old_mesh, offset, new_mesh) or (
            single and _same_surface(old_mesh, offset, new_mesh)
        ):
            continue
        if part_name not in changed:
            changed.append(part_name)
        _write_mesh(old_element, new_mesh, offset)
        # A namespace used solely inside a metadata value is dropped by ElementTree.
        if b"xmlns:BambuStudio=" in data[mesh_path]:
            leaf.set("xmlns:BambuStudio", "http://schemas.bambulab.com/package/2021")
        replacements[mesh_path] = ET.tostring(leaf, encoding="utf-8", xml_declaration=True)
        # Bambu stores counts alongside a mesh. Keep those consistent without
        # altering object settings, source offsets or placement transforms.
        for node in config.findall("metadata"):
            if "face_count" in node.attrib:
                node.set("face_count", str(len(new_mesh.faces)))
        stat = part.find("mesh_stat")
        if stat is not None:
            stat.set("face_count", str(len(new_mesh.faces)))
    if seen != expected:
        raise ValueError(f"Unexpected {label} part counts")
    report = {
        "path": str(template),
        "source_sha256": _hash(original),
        "profile_sha256": _hash(data["Metadata/project_settings.config"]),
        "layout_sha256": _hash(json.dumps(layout, sort_keys=True).encode()),
        "changed_parts": changed,
        "translations_mm": translations,
    }
    if label != "Fit":
        report["instances"] = instances
    if changed:
        # A previous image or slice summary cannot describe the changed mesh.
        removed = {
            name
            for name in data
            if name.startswith("Metadata/")
            and (name.endswith(".png") or name == "Metadata/slice_info.config")
        }
        if "_rels/.rels" in data:
            with minidom.parseString(data["_rels/.rels"]) as rels:
                for rel in rels.getElementsByTagNameNS("*", "Relationship"):
                    if rel.getAttribute("Target").lstrip("/") in removed:
                        rel.parentNode.removeChild(rel)
                replacements["_rels/.rels"] = rels.toxml(encoding="utf-8")
        for meta in plates[0].findall("metadata"):
            if meta.get("key") in {
                "gcode_file",
                "thumbnail_file",
                "thumbnail_no_light_file",
                "top_file",
                "pick_file",
            }:
                meta.set("value", "")
        replacements["Metadata/model_settings.config"] = ET.tostring(
            settings, encoding="utf-8", xml_declaration=True
        )
        destination.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=destination.parent) as temporary:
            staged = Path(temporary) / f"{label}.3mf"
            with zipfile.ZipFile(staged, "w") as archive:
                for member in members:
                    if member.filename not in removed:
                        archive.writestr(
                            member, replacements.get(member.filename, data[member.filename])
                        )
            with zipfile.ZipFile(staged) as archive:
                if archive.testzip() is not None:
                    raise RuntimeError(f"Written {label} archive failed its CRC check")
                for name, value in data.items():
                    if (
                        name not in removed
                        and name not in replacements
                        and archive.read(name) != value
                    ):
                        raise RuntimeError(f"Unchanged archive member drifted: {name}")
            staged.replace(destination)
        report["path"] = str(destination)
    if template.read_bytes() != original:
        raise RuntimeError("Original template unexpectedly changed")
    return report
