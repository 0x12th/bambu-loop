"""Viewer payloads retain source geometry and the actual numbered slice outputs."""

import base64
import io
import json
import struct
from pathlib import Path

import pytest
import trimesh

from bambu_loop.archive import Instance, Part, Project
from bambu_loop.project_view import add_slice, plate_number, project_model
from bambu_loop.toolpaths import Segment, all_layer_paths, layer_paths


@pytest.fixture
def store():
    payloads = {}

    def save(value):
        # Match the JSON boundary used by the local server.
        key = str(len(payloads) + 1)
        payloads[key] = json.loads(json.dumps(value, allow_nan=False))
        return key

    save.payloads = payloads
    return save


def project():
    first = trimesh.creation.box(extents=[10, 4, 2]).apply_translation([20, 30, 1])
    second = first.copy().apply_translation([15, 0, 0])
    return Project(
        Path("test.3mf"),
        "sha256",
        {
            "filament_colour": ["#Ff0000FF", "bad"],
            "printer_settings_id": "A1",
            "print_settings_id": "Fine",
        },
        (100, 80),
        {1: "First", 3: "Empty", 7: "Second"},
        [
            Instance(1, "Pair", 1, [Part("Red", 1, first), Part("Fallback", 2, second)]),
            Instance(2, "Copy", 7, [Part("Copy", 1, first.copy())]),
        ],
        ["Omitted modifier"],
    )


def output(tmp_path, number, body=None):
    path = tmp_path / f"plate_{number}.gcode"
    if body is None:
        body = (
            "M83\nG1 X80 Y70 E5\n"
            "; CHANGE_LAYER\n; Z_HEIGHT: .2\n"
            "; layer num/total_layer_count: 1/2\nG1 X1 Y2\nG1 X4 E.1\n"
            "G1 Z5\nG1 Z.2\nG1 X6 E-.1\n"
            "; CHANGE_LAYER\n; Z_HEIGHT: .4\n"
            "; layer num/total_layer_count: 2/2\nG1 X9 Z.4 E.2\n"
            "; MACHINE_END_GCODE_START\nG1 X99 E12\n"
        )
    path.write_text(body)
    return {"gcode": str(path), "estimated_time": "4m", "grams": "1.23", "layers": "2"}


def unpack(text):
    data = base64.b64decode(text)
    return struct.unpack(f"<{len(data) // 4}f", data)


def test_geometry_keeps_all_plates_part_colors_and_transformed_meshes(store):
    source = project()
    model = project_model(source, store)
    assert model["bed_mm"] == [100, 80]
    assert [plate["plate"] for plate in model["plates"]] == [1, 3, 7]
    assert model["plates"][1]["scene"] is None
    scene = store.payloads[model["plates"][0]["scene"]]
    assert [part["color"] for part in scene["parts"].values()] == ["#ff0000", "#00873c"]
    assert [part["name"] for part in scene["parts"].values()] == ["Red", "Fallback"]
    for key, part in scene["parts"].items():
        mesh = trimesh.load(
            io.BytesIO(base64.b64decode(scene["meshes"][part["mesh"]]["stl"])),
            file_type="stl",
        )
        index = int(key.split("-")[1]) - 1
        assert mesh.bounds == pytest.approx(source.objects[0].parts[index].mesh.bounds)
        assert part["matrix"] == [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
    assert model["warnings"] == ["Omitted modifier"]
    model["warnings"].append("Viewer only")
    assert source.warnings == ["Omitted modifier"]


def test_sliced_plate_ids_and_packed_paths_do_not_depend_on_list_order(tmp_path, store):
    model = project_model(project(), store)
    add_slice(model, [output(tmp_path, 7), output(tmp_path, 1)], store)
    assert model["plates"][1]["paths"] is None
    for plate in (model["plates"][0], model["plates"][2]):
        assert plate["estimated_time"] == "4m" and plate["grams"] == "1.23"
        assert plate["heights"] == [0.2, 0.4]
        packed = store.payloads[plate["paths"]]
        assert unpack(packed[0]) == pytest.approx([1, 2, 4, 2])
        assert unpack(packed[1]) == pytest.approx([6, 2, 9, 2])


def test_sliced_output_without_a_matching_geometry_plate_is_still_available(tmp_path, store):
    model = {"plates": []}
    add_slice(model, [output(tmp_path, 12)], store)
    plate = model["plates"][0]
    assert plate["plate"] == 12 and plate["scene"] is None
    assert len(store.payloads[plate["paths"]]) == 2


def test_all_layers_preserve_modes_arcs_heights_and_tool_ids():
    text = (
        "M83\nG1 X1\n; CHANGE_LAYER\n; Z_HEIGHT: .2\nG3 X0 Y1 I-1 J0 E1\n"
        "; CHANGE_LAYER\n; Z_HEIGHT: .4\nT1\nG91\nG1 X1 Y2 E1\n"
    )
    layers = all_layer_paths(text)
    assert [layer.height for layer in layers] == [0.2, 0.4]
    assert len(layers[0].segments) > 1
    assert layers[1].segments == [Segment((0, 1), (1, 3), 1)]
    for index, layer in enumerate(layers, 1):
        assert layer_paths(text, index)[0] == layer.segments


def test_explicit_layer_markers_discard_ordinal_preamble():
    text = (
        "M83\n; layer num/total_layer_count: 1/1\nG1 X99 E1\n"
        "; CHANGE_LAYER\n; Z_HEIGHT: .2\n; layer num/total_layer_count: 1/1\nG1 X1 E1\n"
    )
    layers = all_layer_paths(text)
    assert len(layers) == 1
    assert layers[0].segments == [Segment((99, 0), (1, 0))]


@pytest.mark.parametrize("name", ["model.gcode", "plate_0.gcode", "plate_1.gcode.txt"])
def test_ambiguous_plate_names_are_rejected(name):
    with pytest.raises(ValueError, match="plate_N"):
        plate_number(Path(name))


def test_failed_parse_does_not_publish_partial_plate_updates(tmp_path, store):
    model = {"plates": []}
    bad = output(tmp_path, 2, "M83\n; CHANGE_LAYER\nG2 X2 R.5 E1\n")
    with pytest.raises(ValueError):
        add_slice(model, [output(tmp_path, 1), bad], store)
    assert model == {"plates": []}
    assert store.payloads == {}


def test_coordinate_float32_overflow_does_not_reach_browser(tmp_path, store):
    huge = "1" + "0" * 50
    model = {"plates": []}
    bad = output(tmp_path, 1, f"M83\n; CHANGE_LAYER\nG1 X{huge} E1\n")
    with pytest.raises(ValueError, match="preview range"):
        add_slice(model, [bad], store)
    assert model == {"plates": []}


def test_duplicate_plate_outputs_are_rejected_without_mutating_the_model(tmp_path, store):
    plate = output(tmp_path, 1)
    model = {"plates": []}
    with pytest.raises(ValueError, match="Repeated"):
        add_slice(model, [plate, plate], store)
    assert model == {"plates": []}


def test_no_markers_and_empty_layers_stay_empty(tmp_path, store):
    model = {"plates": []}
    add_slice(model, [output(tmp_path, 1, "M83\nG1 X1 E5\n")], store)
    assert model["plates"][0]["heights"] == []
    assert store.payloads[model["plates"][0]["paths"]] == []
    add_slice(model, [output(tmp_path, 1, "; CHANGE_LAYER\n; Z_HEIGHT: .2\n")], store)
    assert model["plates"][0]["heights"] == [0.2]
    assert store.payloads[model["plates"][0]["paths"]] == [""]
