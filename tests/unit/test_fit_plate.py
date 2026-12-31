import json
import xml.etree.ElementTree as ET
import zipfile
from hashlib import sha256

import numpy as np
import pytest
import trimesh

from bambu_loop.fit_plate import CORE, PRODUCTION, prepare_fit, prepare_stand


def tag(name):
    return f"{{{CORE}}}{name}"


def metadata(element, key, value):
    return ET.SubElement(element, "metadata", key=key, value=str(value))


def xml(element):
    return ET.tostring(element, encoding="utf-8", xml_declaration=True)


def make_plate(tmp_path, parts):
    stl = tmp_path / "stl"
    stl.mkdir()
    root = ET.Element(tag("model"), unit="millimeter")
    resources, build = ET.SubElement(root, tag("resources")), ET.SubElement(root, tag("build"))
    config, plate = ET.Element("config"), ET.Element("plate")
    settings = {"wall_loops": "3", "sparse_infill_density": "12%", "custom_key": ["keep"]}
    files = {"Metadata/project_settings.config": json.dumps(settings).encode()}
    meshes = {}
    for i, (name, label) in enumerate(parts, 1):
        if name in meshes:
            mesh = meshes[name].copy()
        else:
            mesh = trimesh.creation.box(extents=[10 + i, 8, 3])
            mesh.apply_translation([-4, 1, 1.5])
        mesh.export(stl / f"{name}.stl")
        meshes[name] = mesh
        offset = mesh.bounds.mean(axis=0)
        leaf, parent = str(2 * i - 1), str(2 * i)
        container = ET.SubElement(resources, tag("object"), id=parent)
        components = ET.SubElement(container, tag("components"))
        path = f"3D/Objects/object_{i}.model"
        ET.SubElement(
            components,
            tag("component"),
            {"objectid": leaf, f"{{{PRODUCTION}}}path": "/" + path},
        )
        ET.SubElement(
            build,
            tag("item"),
            objectid=parent,
            transform=f"1 0 0 0 1 0 0 0 1 {50 + i * 25} 128 1.5",
        )
        objconfig = ET.SubElement(config, "object", id=parent)
        metadata(objconfig, "name", label)
        metadata(objconfig, "extruder", 1)
        metadata(objconfig, "wall_loops", 4)
        ET.SubElement(objconfig, "metadata", face_count=str(len(mesh.faces)))
        part = ET.SubElement(objconfig, "part", id=leaf)
        for axis, value in zip("xyz", offset):
            metadata(part, "source_offset_" + axis, value)
        ET.SubElement(part, "mesh_stat", face_count=str(len(mesh.faces)))
        instance = ET.SubElement(plate, "model_instance")
        metadata(instance, "object_id", parent)
        leafroot = ET.Element(tag("model"), unit="millimeter")
        leafres = ET.SubElement(leafroot, tag("resources"))
        obj = ET.SubElement(leafres, tag("object"), id=leaf)
        geometry = ET.SubElement(obj, tag("mesh"))
        vertices, triangles = (
            ET.SubElement(geometry, tag("vertices")),
            ET.SubElement(geometry, tag("triangles")),
        )
        for vector in mesh.vertices - offset:
            ET.SubElement(vertices, tag("vertex"), dict(zip("xyz", map(str, vector))))
        for face in mesh.faces:
            ET.SubElement(
                triangles,
                tag("triangle"),
                {f"v{j + 1}": str(value) for j, value in enumerate(face)},
            )
        files[path] = xml(leafroot)
    metadata(plate, "thumbnail_file", "Metadata/plate_1.png")
    config.append(plate)
    files.update(
        {
            "3D/3dmodel.model": xml(root),
            "Metadata/model_settings.config": xml(config),
            "Metadata/plate_1.png": b"obsolete image",
            "Metadata/slice_info.config": b"obsolete slice",
            "unrelated-member.bin": b"preserve all unrelated entries",
        }
    )
    template = tmp_path / "template.3mf"
    with zipfile.ZipFile(template, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, value in files.items():
            archive.writestr(name, value)
    return template, stl, tmp_path / "new.3mf", files, meshes


@pytest.fixture
def plate(tmp_path):
    return make_plate(
        tmp_path, [("fit", "Образец посадок"), ("pin", "Пробная ось"), ("bearing", "Втулка")]
    )


@pytest.fixture
def stand(tmp_path):
    return make_plate(
        tmp_path,
        [
            ("base", "Основание"),
            ("key", "Клавиша"),
            ("inner", "Внутренняя рамка"),
            ("outer", "Наружная рамка"),
            ("bearing", "Втулка"),
            ("bearing", "Втулка"),
        ],
    )


def test_unchanged_geometry_reuses_exact_original_archive(plate):
    template, stl, destination, _, _ = plate
    before = template.read_bytes()
    result = prepare_fit(template, stl, destination)
    assert result["path"] == str(template)
    assert result["source_sha256"] == sha256(before).hexdigest()
    assert result["changed_parts"] == []
    assert not destination.exists()
    assert template.read_bytes() == before
    np.testing.assert_allclose(result["translations_mm"]["pin"], [104, 127, 0])


def test_replacement_retains_layout_profiles_and_other_meshes(plate):
    template, stl, destination, original, meshes = plate
    before = template.read_bytes()
    baseline = prepare_fit(template, stl, destination)
    modified = meshes["pin"].copy()
    modified.vertices[modified.vertices[:, 1] > 1, 1] += 0.02
    modified.export(stl / "pin.stl")
    result = prepare_fit(template, stl, destination)
    assert result["changed_parts"] == ["pin"]
    assert result["path"] == str(destination)
    assert result["profile_sha256"] == baseline["profile_sha256"]
    assert result["layout_sha256"] == baseline["layout_sha256"]
    assert result["translations_mm"] == baseline["translations_mm"]
    assert template.read_bytes() == before
    with zipfile.ZipFile(destination) as archive:
        assert (
            archive.read("Metadata/project_settings.config")
            == original["Metadata/project_settings.config"]
        )
        assert archive.read("3D/3dmodel.model") == original["3D/3dmodel.model"]
        assert archive.read("3D/Objects/object_1.model") == original["3D/Objects/object_1.model"]
        assert archive.read("3D/Objects/object_3.model") == original["3D/Objects/object_3.model"]
        changed_xml = archive.read("3D/Objects/object_2.model")
        assert f'xmlns="{CORE}"'.encode() in changed_xml
        assert b"ns0:" not in changed_xml
        assert archive.read("unrelated-member.bin") == original["unrelated-member.bin"]
        assert "Metadata/plate_1.png" not in archive.namelist()
        assert "Metadata/slice_info.config" not in archive.namelist()
        cfg = ET.fromstring(archive.read("Metadata/model_settings.config"))
        assert cfg.find("plate/metadata").get("value") == ""
        assert [
            o.find("metadata[@key='wall_loops']").get("value") for o in cfg.findall("object")
        ] == ["4", "4", "4"]
    repeated = prepare_fit(destination, stl, destination.with_stem("again"))
    assert repeated["changed_parts"] == []
    assert repeated["path"] == str(destination)
    assert repeated["layout_sha256"] == baseline["layout_sha256"]


def test_same_bounds_changed_interior_is_detected(plate):
    template, stl, destination, _, meshes = plate
    mesh = meshes["pin"].copy()
    # Subdividing and moving a face centre changes the surface with fixed bounds.
    mesh = mesh.subdivide()
    index = np.argmin(np.linalg.norm(mesh.vertices - [2.5, 1, 1.5], axis=1))
    mesh.vertices[index, 0] -= 0.1
    assert mesh.is_volume
    mesh.export(stl / "pin.stl")
    assert prepare_fit(template, stl, destination)["changed_parts"] == ["pin"]


def rewrite_template(plate, edit):
    template, _, _, files, _ = plate
    edit(files)
    with zipfile.ZipFile(template, "w") as archive:
        for name, value in files.items():
            archive.writestr(name, value)


def test_rejects_rotated_layout_without_creating_output(plate):
    def rotate(files):
        root = ET.fromstring(files["3D/3dmodel.model"])
        root.find(tag("build"))[0].set("transform", "0 1 0 -1 0 0 0 0 1 75 128 1.5")
        files["3D/3dmodel.model"] = xml(root)

    rewrite_template(plate, rotate)
    template, stl, destination, _, _ = plate
    with pytest.raises(ValueError, match="translation-only"):
        prepare_fit(template, stl, destination)
    assert not destination.exists()


def test_rejects_incorrect_part_mapping(plate):
    def rename(files):
        cfg = ET.fromstring(files["Metadata/model_settings.config"])
        cfg.find("object/metadata[@key='name']").set("value", "Different project")
        files["Metadata/model_settings.config"] = xml(cfg)

    rewrite_template(plate, rename)
    template, stl, destination, _, _ = plate
    with pytest.raises(ValueError, match="object names"):
        prepare_fit(template, stl, destination)


def test_rejects_changed_bed_contact(plate):
    template, stl, destination, _, meshes = plate
    changed = meshes["pin"].copy()
    changed.apply_translation([0, 0, 0.5])
    changed.export(stl / "pin.stl")
    with pytest.raises(ValueError, match="Z=0"):
        prepare_fit(template, stl, destination)
    assert not destination.exists()


def test_cannot_overwrite_template(plate):
    template, stl, _, _, _ = plate
    before = template.read_bytes()
    with pytest.raises(ValueError, match="separate"):
        prepare_fit(template, stl, template)
    assert template.read_bytes() == before


def test_float_export_noise_does_not_replace_geometry(plate):
    template, stl, destination, _, meshes = plate
    mesh = meshes["pin"].copy()
    mesh.vertices[:, 1] += 0.0000001
    mesh.export(stl / "pin.stl")
    assert prepare_fit(template, stl, destination)["changed_parts"] == []
    assert not destination.exists()


def test_rounding_boundary_noise_reuses_original_mesh(plate):
    template, stl, destination, _, meshes = plate
    mesh = meshes["pin"].copy()
    mesh.vertices[:, 1] += 0.000005
    mesh.export(stl / "pin.stl")

    def adjust_leaf(files):
        leaf = ET.fromstring(files["3D/Objects/object_2.model"])
        for vertex in leaf.findall(".//" + tag("vertex")):
            vertex.set("y", str(float(vertex.get("y")) + 0.000005))
        files["3D/Objects/object_2.model"] = xml(leaf)

    rewrite_template(plate, adjust_leaf)
    assert prepare_fit(template, stl, destination)["changed_parts"] == []
    assert not destination.exists()


def test_stand_reports_original_geometry_and_both_bearing_placements(stand):
    template, stl, destination, _, meshes = stand
    before = template.read_bytes()
    result = prepare_stand(template, stl, destination)
    assert result["path"] == str(template)
    assert result["changed_parts"] == []
    assert len(result["instances"]) == 6
    assert [i["name"] for i in result["instances"]] == [
        "Основание",
        "Клавиша",
        "Внутренняя рамка",
        "Наружная рамка",
        "Втулка",
        "Втулка",
    ]
    for instance in result["instances"]:
        mesh = meshes[instance["mesh"]]
        assert instance["original_triangles"] == len(mesh.faces)
        np.testing.assert_allclose(instance["original_bounds_mm"], mesh.bounds)
    bearing_instances = [i for i in result["instances"] if i["mesh"] == "bearing"]
    assert bearing_instances[0]["translation_mm"] != bearing_instances[1]["translation_mm"]
    assert result["translations_mm"]["bearing"] == bearing_instances[0]["translation_mm"]
    assert template.read_bytes() == before
    assert not destination.exists()


def test_stand_key_edit_keeps_other_five_meshes_and_original_instance_evidence(stand):
    template, stl, destination, original, meshes = stand
    baseline = prepare_stand(template, stl, destination)
    mesh = meshes["key"].copy()
    mesh.vertices[mesh.vertices[:, 1] > 1, 1] += 0.5
    mesh.export(stl / "key.stl")
    result = prepare_stand(template, stl, destination)
    assert result["changed_parts"] == ["key"]
    assert result["instances"] == baseline["instances"]
    assert result["layout_sha256"] == baseline["layout_sha256"]
    assert result["profile_sha256"] == baseline["profile_sha256"]
    with zipfile.ZipFile(destination) as archive:
        for number in [1, 3, 4, 5, 6]:
            name = f"3D/Objects/object_{number}.model"
            assert archive.read(name) == original[name]
        assert archive.read("3D/3dmodel.model") == original["3D/3dmodel.model"]
        assert (
            archive.read("Metadata/project_settings.config")
            == original["Metadata/project_settings.config"]
        )
    repeated = prepare_stand(destination, stl, destination.with_stem("again"))
    assert repeated["changed_parts"] == []
    assert repeated["path"] == str(destination)


def test_stand_checks_second_bearing_mesh_independently(stand):
    template, stl, destination, original, _ = stand

    def edit_second_bearing(files):
        leaf = ET.fromstring(files["3D/Objects/object_6.model"])
        for vertex in leaf.findall(".//" + tag("vertex")):
            if float(vertex.get("y")) > 0:
                vertex.set("y", str(float(vertex.get("y")) + 0.02))
        files["3D/Objects/object_6.model"] = xml(leaf)

    rewrite_template(stand, edit_second_bearing)
    result = prepare_stand(template, stl, destination)
    assert result["changed_parts"] == ["bearing"]
    with zipfile.ZipFile(destination) as archive:
        assert archive.read("3D/Objects/object_5.model") == original["3D/Objects/object_5.model"]
        assert archive.read("3D/Objects/object_6.model") != original["3D/Objects/object_6.model"]


def test_stand_replaces_both_bearings_when_shared_source_mesh_changes(stand):
    template, stl, destination, original, meshes = stand
    mesh = meshes["bearing"].copy()
    mesh.vertices[mesh.vertices[:, 1] > 1, 1] += 0.02
    mesh.export(stl / "bearing.stl")
    result = prepare_stand(template, stl, destination)
    assert result["changed_parts"] == ["bearing"]
    with zipfile.ZipFile(destination) as archive:
        for number in [5, 6]:
            name = f"3D/Objects/object_{number}.model"
            assert archive.read(name) != original[name]
    assert prepare_stand(destination, stl, destination.with_stem("again"))["changed_parts"] == []


def test_single_plate_without_instance_and_unrelated_names(tmp_path):
    from bambu_loop.fit_plate import prepare_single

    template, stl, destination, files, meshes = make_plate(tmp_path, [("door", "Component 9")])
    settings = ET.fromstring(files["Metadata/model_settings.config"])
    plate = settings.find("plate")
    plate.remove(plate.find("model_instance"))
    settings.find("object/part").set("subtype", "normal_part")
    files["Metadata/model_settings.config"] = xml(settings)
    with zipfile.ZipFile(template, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    mesh = meshes["door"].apply_translation([4, -1, 0])
    mesh.export(stl / "door.stl")
    before = prepare_single(template, stl, destination, "door")
    assert before["changed_parts"] == []
    assert before["translations_mm"] == {"door": [75, 128, 0]}
    cylinder = trimesh.creation.cylinder(radius=1.5, height=8)
    mesh.difference(cylinder, engine="manifold").export(stl / "door.stl")
    after = prepare_single(template, stl, destination, "door")
    assert after["changed_parts"] == ["door"]
    assert after["layout_sha256"] == before["layout_sha256"]
    with zipfile.ZipFile(destination) as changed:
        for key in ("Metadata/project_settings.config", "3D/3dmodel.model"):
            assert files[key] == changed.read(key)
        assert "Metadata/plate_1.png" not in changed.namelist()
    assert not prepare_single(destination, stl, tmp_path / "copy.3mf", "door")["changed_parts"]
