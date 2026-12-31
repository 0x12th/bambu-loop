"""Small generated Bambu archives exercise the same stateful tools as the plugin."""

import json
import zipfile
from hashlib import sha256
from pathlib import Path

import pytest
import trimesh

from bambu_loop.archive import MAIN, MODEL_SETTINGS, PROJECT_SETTINGS
from bambu_loop.model_xml import CORE, PRODUCTION
from bambu_loop.project import ProjectTools
from bambu_loop.workspace import Workspace, WorkspaceInputError


@pytest.fixture
def tools(tmp_path):
    output = tmp_path / "output"
    output.mkdir()
    return ProjectTools(Workspace(tmp_path, output, Path("/unused")))


def box():
    mesh = trimesh.creation.box(extents=[10, 10, 2])
    vertices = "".join(f'<vertex x="{x}" y="{y}" z="{z}"/>' for x, y, z in mesh.vertices)
    faces = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in mesh.faces)
    return f"<mesh><vertices>{vertices}</vertices><triangles>{faces}</triangles></mesh>"


def fixture(path, *, extra="", plates="<plate/>", items=None, first=None):
    if items is None:
        items = '<item objectid="11" transform="1 0 0 0 1 0 0 0 1 20 30 1"/>'
    if first is None:
        first = '<component objectid="1" p:path="/3D/Objects/part.model"/>'
    settings = {
        "printable_area": ["0x0", "100x0", "100x80", "0x80"],
        "filament_settings_id": ["White", "Blue"],
        "filament_colour": ["#FFFFFF", "#337799"],
        "wall_loops": "3",
        "different_settings_to_system": ["", "", "", ""],
        "line_width": "0.42",
    }
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(PROJECT_SETTINGS, json.dumps(settings))
        archive.writestr(
            MODEL_SETTINGS,
            f"""<config>
        <object id="11"><metadata key="name" value="Bracket"/>
        <part id="1"><metadata key="name" value="Left"/></part>
        <part id="2"><metadata key="name" value="Right"/><metadata key="extruder" value="2"/></part>
        </object>{plates}</config>""",
        )
        archive.writestr(
            MAIN,
            f"""<model xmlns="{CORE}" xmlns:p="{PRODUCTION}">
        <resources><object id="11"><components>{first}{extra}</components></object>
        <object id="2">{box()}</object></resources><build>{items}</build></model>""",
        )
        archive.writestr(
            "3D/Objects/part.model",
            f'<model xmlns="{CORE}"><resources><object id="1">{box()}</object></resources></model>',
        )
    return str(path)


def test_one_plate_cli_export_and_staged_setting(tmp_path, tools):
    path = tmp_path / "test.3mf"
    report = tools.inspect_project(fixture(path))
    assert report["sha256"] == sha256(path.read_bytes()).hexdigest()
    assert report["summary"]["bed_mm"] == [100, 80]
    assert report["summary"]["plates"][0]["objects"] == [
        dict(id=1, name="Bracket", size_mm=[10, 10, 2], center_xy=[20, 30], filaments=[1], parts=1)
    ]
    assert tools.measure_object("brack")["wall_check"]["threshold_mm"] == 0.42
    assert tools.check_print_risks()["objects"] == 1
    assert tools.preview_plate().data.startswith(b"\x89PNG")
    tools.set_experiment_setting("wall_loops", "4")
    saved = tools.save_experiment("walls")
    assert tools.inspect_project(saved["saved"])["original_settings"]["wall_loops"] == "4"
    assert tools.inspect_project(str(path)) == report
    assert tools.save_experiment("unchanged")["changed_settings"] == {}


def test_overlapping_parts_are_unioned_in_sections(tmp_path, tools):
    extra = '<component objectid="2" transform="1 0 0 0 1 0 0 0 1 5 0 0"/>'
    report = tools.inspect_project(fixture(tmp_path / "two.3mf", extra=extra))
    obj = report["summary"]["plates"][0]["objects"][0]
    assert obj["filaments"] == [1, 2]
    assert obj["parts"] == 2
    measured = tools.measure_object("1", z=1)
    assert measured["on_bed_mm2"] == 150
    assert [i["area_mm2"] for i in measured["section"]["islands"]] == [150]
    assert [p["name"] for p in measured["parts"]] == ["Left", "Right"]
    assert tools.measure_object("Bracket", part="Right")["from_xyz"] == [20, 25, 0]
    assert tools.measure_object("Bracket", part="1")["from_xyz"] == [15, 25, 0]


def test_rotated_instances_across_plates(tmp_path, tools):
    plates = "".join(
        f'<plate><model_instance><metadata key="object_id" value="11"/>'
        f'<metadata key="instance_id" value="{i}"/></model_instance></plate>'
        for i in range(3)
    )
    items = "".join(
        f'<item objectid="11" transform="0 1 0 -1 0 0 0 0 1 {x} {y} 1"/>'
        for x, y in [(20, 20), (140, 20), (20, -76)]
    )
    first = '<component objectid="2" transform="1 0 0 0 1 0 0 0 1 0 3 0"/>'
    report = tools.inspect_project(
        fixture(tmp_path / "multi.3mf", plates=plates, items=items, first=first)
    )
    for number, plate in enumerate(report["summary"]["plates"], 1):
        obj = plate["objects"][0]
        assert obj["id"] == number and obj["center_xy"] == [17, 20]
    assert tools.measure_object("3")["from_xyz"] == [12, 15, 0]
    with pytest.raises(WorkspaceInputError, match="ambiguous"):
        tools.measure_object("Bracket")
    with pytest.raises(WorkspaceInputError):
        tools.preview_plate(plate=4)


def test_failed_inspection_clears_session_and_edits(tmp_path, tools):
    with pytest.raises(WorkspaceInputError):
        tools.measure_object("1")
    path = tmp_path / "model.3mf"
    tools.inspect_project(fixture(path))
    tools.set_experiment_setting("wall_loops", "4")
    path.write_bytes(b"invalid")
    for action in (
        tools.preview_plate,
        tools.check_print_risks,
        lambda: tools.save_experiment("bad"),
    ):
        with pytest.raises(WorkspaceInputError, match="changed"):
            action()
    with pytest.raises(WorkspaceInputError, match="Invalid"):
        tools.inspect_project(str(path))
    with pytest.raises(WorkspaceInputError, match="inspect_project"):
        tools.save_experiment("stale")


@pytest.mark.parametrize(
    "first",
    [
        '<component objectid="11"/>',
        '<component objectid="1" p:path="/3D/../private.model"/>',
        '<component objectid="2" transform="1 0 0"/>',
        '<component objectid="73"/>',
    ],
)
def test_bad_references_do_not_produce_a_partial_preview(tmp_path, tools, first):
    with pytest.raises(WorkspaceInputError):
        tools.inspect_project(fixture(tmp_path / "bad.3mf", first=first))
