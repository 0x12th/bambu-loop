"""Standard mesh-only 3MFs can be inspected without fabricating a print profile."""

import json
import zipfile
from hashlib import sha256
from pathlib import Path

import pytest

from bambu_loop.archive import MAIN, MODEL_SETTINGS, PROJECT_SETTINGS, read_project
from bambu_loop.model_xml import CORE, PRODUCTION
from bambu_loop.project import ProjectTools
from bambu_loop.project_view import project_model
from bambu_loop.workspace import Workspace, WorkspaceInputError

MESH = """<mesh><vertices>
<vertex x="0" y="0" z="0"/><vertex x="2" y="0" z="0"/>
<vertex x="0" y="3" z="0"/><vertex x="0" y="0" z="4"/>
</vertices><triangles>
<triangle v1="0" v2="2" v3="1"/><triangle v1="0" v2="1" v3="3"/>
<triangle v1="0" v2="3" v3="2"/><triangle v1="1" v2="2" v3="3"/>
</triangles></mesh>"""


def archive(path, *, main=MAIN, extra=None, unit="millimeter", items=None, mesh=MESH):
    if items is None:
        items = '<item objectid="1" transform="1 0 0 0 1 0 0 0 1 10 20 0"/>'
    model = f"""<model xmlns="{CORE}" xmlns:p="{PRODUCTION}" unit="{unit}">
    <resources><object id="1" name="Tetrahedron">{mesh}</object></resources>
    <build>{items}</build></model>"""
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(main, model)
        for key, value in (extra or {}).items():
            z.writestr(key, value)
    return path


@pytest.mark.parametrize("main", [MAIN, "3D/3dModel.model"])
def test_geometry_only_has_no_fabricated_profile_and_retains_source_transform(tmp_path, main):
    path = archive(tmp_path / "shape.3mf", main=main)
    before = sha256(path.read_bytes()).hexdigest()
    project = read_project(path)
    assert project.settings == {} and project.plates == {1: ""}
    assert project.bed == (256, 256)
    assert project.digest == before
    assert project.objects[0].name == "Tetrahedron"
    assert project.objects[0].mesh.bounds.tolist() == [[10, 20, 0], [12, 23, 4]]
    assert any("No saved Bambu Studio print profile" in warning for warning in project.warnings)
    assert any("Geometry inspection only" in warning for warning in project.warnings)
    assert any("assumes a 256" in warning for warning in project.warnings)
    assert sha256(path.read_bytes()).hexdigest() == before


def test_geometry_only_works_with_inspection_png_measurement_and_live_scene(tmp_path):
    path = archive(tmp_path / "shape.3mf")
    output = tmp_path / "output"
    output.mkdir()
    tools = ProjectTools(Workspace(tmp_path, output, Path("/unused")))
    report = tools.inspect_project(str(path))
    assert report["summary"]["printer"] is None
    assert report["original_settings"]["wall_loops"] is None
    assert tools.preview_plate().data.startswith(b"\x89PNG")
    assert tools.measure_object("Tetrahedron")["size_mm"] == [2, 3, 4]
    payloads = []

    def store(value):
        payloads.append(value)
        return str(len(payloads))

    model = project_model(read_project(path), store)
    assert model["printer"] is None and model["process"] is None
    assert model["plates"][0]["scene"] == "1"
    assert payloads[0]["parts"]["1-1"]["name"] == "Tetrahedron"


@pytest.mark.parametrize(
    "extra",
    [
        {PROJECT_SETTINGS: "{}"},
        {MODEL_SETTINGS: "<config/>"},
        {PROJECT_SETTINGS: "not-json", MODEL_SETTINGS: "<config/>"},
        {PROJECT_SETTINGS: "[]", MODEL_SETTINGS: "<config/>"},
        {PROJECT_SETTINGS: "{}", MODEL_SETTINGS: "not-xml"},
    ],
)
def test_broken_or_partial_bambu_metadata_never_falls_back_to_geometry(tmp_path, extra):
    path = archive(tmp_path / "broken.3mf", extra=extra)
    with pytest.raises(WorkspaceInputError):
        read_project(path)


def test_complete_bambu_metadata_keeps_its_saved_profile(tmp_path):
    settings = {"printer_settings_id": "A1", "printable_area": ["0x0", "100x0", "100x80", "0x80"]}
    path = archive(
        tmp_path / "bambu.3mf",
        extra={PROJECT_SETTINGS: json.dumps(settings), MODEL_SETTINGS: "<config/>"},
    )
    project = read_project(path)
    assert project.settings == settings and project.bed == (100, 80)
    assert not any("Geometry inspection only" in warning for warning in project.warnings)


@pytest.mark.parametrize("unit", ["inch", "micron"])
def test_geometry_only_rejects_units_that_would_change_scale(tmp_path, unit):
    with pytest.raises(WorkspaceInputError, match="millimetres"):
        read_project(archive(tmp_path / "wrong-unit.3mf", unit=unit))


def test_geometry_only_rejects_invalid_mesh_indices_and_missing_build_targets(tmp_path):
    for options in (
        {"mesh": MESH.replace('v3="3"', 'v3="99"')},
        {"items": '<item objectid="2"/>'},
        {"items": ""},
    ):
        with pytest.raises(WorkspaceInputError):
            read_project(archive(tmp_path / "bad.3mf", **options))


def test_main_model_case_collision_is_rejected(tmp_path):
    path = archive(tmp_path / "collision.3mf", extra={"3D/3dModel.model": "not-xml"})
    with pytest.raises(WorkspaceInputError, match="ambiguous"):
        read_project(path)


def test_components_can_reference_the_standard_main_filename(tmp_path):
    main = "3D/3dModel.model"
    model = f"""<model xmlns="{CORE}" xmlns:p="{PRODUCTION}">
    <resources><object id="1">{MESH}</object><object id="2"><components>
    <component objectid="1" p:path="/{main}" transform="1 0 0 0 1 0 0 0 1 5 0 0"/>
    </components></object></resources><build><item objectid="2"/></build></model>"""
    path = tmp_path / "component.3mf"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(main, model)
    project = read_project(path)
    assert project.objects[0].mesh.bounds.tolist() == [[5, 0, 0], [7, 3, 4]]


def test_geometry_only_has_no_exact_slice(tmp_path):
    from bambu_loop.slicing import SliceTools

    path = archive(tmp_path / "shape.3mf")
    tools = SliceTools(Workspace(tmp_path, tmp_path, Path("/unused")))
    with pytest.raises(WorkspaceInputError, match="Geometry only"):
        tools.slice_exact_3mf(str(path))
