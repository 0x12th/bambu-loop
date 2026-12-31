import base64
import struct
from hashlib import sha256
from pathlib import Path

import numpy as np
import pytest

from bambu_loop.play import PlayTools, verify_objects
from bambu_loop.play_state import INPUTS, PlayState, digest, write_json
from bambu_loop.workspace import Workspace


@pytest.fixture
def state(tmp_path):
    project, output = tmp_path / "source", tmp_path / "output" / "play"
    (project / "v12b").mkdir(parents=True)
    (output / "run").mkdir(parents=True)
    for name in INPUTS:
        (project / "v12b" / name).write_bytes(b"fixture")
    state = PlayState(project, output)
    mesh = bytes(80) + struct.pack("<I12fH", 1, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0)
    matrix = [0, 1, 0, 0, -1, 0, 0, 0, 0, 0, 1, 0, 3, 5, 7, 1]
    frame = {"stroke_mm": 1.25, "parts": {"key": {"mesh": "surface", "matrix": matrix}}}
    scene = output / "run" / "scene.json"
    write_json(
        scene,
        {
            "meshes": {
                "surface": {
                    "stl": base64.b64encode(mesh).decode(),
                    "sha256": sha256(mesh).hexdigest(),
                }
            },
            "frames": [frame],
        },
    )
    gcode = output / "plate.gcode"
    gcode.write_bytes(b"fresh")
    report = {
        "inputs": state.hashes(),
        "revision": "new",
        "run": "run",
        "sources": {"key": "design.py:13"},
        "slice": {"gcode": str(gcode)},
        "geometry_sha256": digest(scene),
        "artifacts": {str(scene): digest(scene), str(gcode): digest(gcode)},
    }
    write_json(state.index, {"reason": None, "current": report, "previous": None, "baseline": None})
    return state


PIN = {
    "revision": "new",
    "scene": "assembly",
    "part_id": "key",
    "stroke_mm": 1.25,
    "local_mm": [0.2, 0.3, 0],
    "triangle": 0,
    "note": "Сдвинуть упор",
}


def test_pin_recomputed_against_current_frame_and_validated(state):
    pin = state.save_pin({**PIN, "world_mm": [0, 0, 0], "source": "spoof.py"})
    assert pin["world_mm"] == pytest.approx([2.7, 5.2, 7])
    assert pin["source"] == str(state.workspace / "v12b" / "design.py:13")
    assert pin["source_sha256"] == state.hashes()
    assert state.status()["pins"] == [pin]
    assert not pin["stale"]
    assert pin["geometry_sha256"] and pin["mesh_sha256"]


@pytest.mark.parametrize(
    "bad",
    [
        {"revision": "old"},
        {"triangle": -1},
        {"triangle": 1},
        {"stroke_mm": 1.251},
        {"local_mm": [0, 0, 0.01]},
        {"local_mm": [1, 1, 0]},
        {"local_mm": [0, np.nan, 0]},
        {"local_mm": [0, 0]},
        {"note": "  "},
        {"scene": "fit"},
    ],
)
def test_invalid_pin_is_not_saved(state, bad):
    with pytest.raises(ValueError):
        state.save_pin({**PIN, **bad})
    assert not state.status()["pins"]


@pytest.mark.parametrize("change", [*INPUTS, "gcode", "delete", "symlink"])
def test_inputs_and_outputs_invalidate_slice_and_pin(state, change):
    state.save_pin(PIN)
    if change == "delete":
        state.source("test.py").unlink()
    elif change == "symlink":
        outside = state.root / "other"
        outside.write_bytes(b"fixture")
        test = state.source("test.py")
        test.unlink()
        test.symlink_to(outside)
    elif change == "gcode":
        (state.root / "plate.gcode").write_bytes(b"tampered")
    else:
        state.source(change).write_bytes(b"edit")
    status = state.status()
    assert status["stale"] and status["current"]["slice"]["stale"] and status["pins"][0]["stale"]
    with pytest.raises(ValueError):
        state.save_pin(PIN)


def test_failed_build_never_claims_old_slice_as_fresh(state, monkeypatch):
    tools = PlayTools(Workspace(state.workspace, state.root.parent, Path("unused")))

    def fail(_baseline):
        raise ValueError("Invalid mesh")

    monkeypatch.setattr(tools, "_build", fail)
    with pytest.raises(ValueError, match="Invalid mesh"):
        tools.rebuild_play()
    assert tools.play_status()["current"]["slice"]["stale"]


def test_source_changed_during_build_cannot_publish(state, monkeypatch):
    tools = PlayTools(Workspace(state.workspace, state.root.parent, Path("unused")))

    def mutate(_baseline):
        report = state.read()["current"]
        state.source("design.py").write_text("new")
        return report

    monkeypatch.setattr(tools, "_build", mutate)
    with pytest.raises(ValueError, match="changed during build"):
        tools.rebuild_play()
    assert tools.play_status()["stale"]


def test_cli_success_with_missing_or_moved_part_is_rejected():
    meshes = {
        name: {"triangles": 12, "bounds_mm": [[0, 0, 0], [1, 1, 1]]}
        for name in ("fit", "pin", "bearing")
    }
    plate = {"translations_mm": {name: [3, 5, 0] for name in meshes}}
    box = dict(x=3, y=5, z=0, width=1, depth=1, height=1)
    objects = [
        dict(name=n, triangle_count=12, bbox=box.copy())
        for n in ("Образец посадок", "Пробная ось", "Втулка")
    ]
    verify_objects(objects, plate, meshes)
    objects[1]["triangle_count"] = 0
    with pytest.raises(ValueError, match="pin"):
        verify_objects(objects, plate, meshes)
    objects[1]["triangle_count"] = 12
    objects[1]["bbox"]["x"] += 0.02
    with pytest.raises(ValueError, match="pin"):
        verify_objects(objects, plate, meshes)


def test_edit_while_picking_cannot_publish_current_pin(state, monkeypatch):
    from bambu_loop import play_state

    verify = play_state._verify_point

    def change(*args):
        verify(*args)
        state.source("design.py").write_text("edited while picking")

    monkeypatch.setattr(play_state, "_verify_point", change)
    with pytest.raises(ValueError, match="Ревизия изменилась"):
        state.save_pin(PIN)
    assert not state.status()["pins"]


def test_only_new_verified_fit_downloads_and_invalidates_on_edit(state):
    data = state.read()
    path = state.root / "run" / "Fit.3mf"
    path.write_bytes(b"fresh Fit")
    data["current"].update(
        status="checked", plate={"changed_parts": ["pin"], "sha256": digest(path)}
    )
    write_json(state.index, data)
    assert state.fit_download("new") == b"fresh Fit"
    with pytest.raises(ValueError):
        state.fit_download("old")
    state.source("design.py").write_text("edit")
    with pytest.raises(ValueError):
        state.fit_download("new")


def test_stand_bearings_must_match_two_distinct_positions():
    instances = [
        dict(
            name="Втулка",
            mesh="bearing",
            translation_mm=[x, 20, 0],
            original_triangles=12,
            original_bounds_mm=[[0, 0, 0], [1, 1, 1]],
        )
        for x in (11, 25)
    ]
    objects = [
        dict(
            name="Втулка",
            triangle_count=12,
            bbox=dict(x=x, y=20, z=0, width=1, depth=1, height=1),
        )
        for x in (25, 11)
    ]
    verify_objects(objects, {"instances": instances}, None)
    with pytest.raises(ValueError, match="bearing"):
        verify_objects([objects[0], objects[0]], {"instances": instances}, None)


def test_stand_download_requires_own_fresh_slice_and_template(state):
    from bambu_loop.play_state import STAND

    data = state.read()
    plate = state.root / "run" / "Stand.3mf"
    plate.write_bytes(b"fresh Stand")
    template = state.workspace / "v12b" / STAND
    template.write_bytes(b"original")
    current = data["current"]
    current["status"] = "checked"
    current["artifacts"][str(template)] = digest(template)
    current["stand"] = {
        "status": "slice_error",
        "slice": None,
        "plate": {"changed_parts": ["key"], "sha256": digest(plate)},
    }
    write_json(state.index, data)
    with pytest.raises(ValueError):
        state.plate_download("new", "Stand")
    current["stand"].update(status="checked", slice={"grams": "34.15"})
    write_json(state.index, data)
    assert state.plate_download("new", "Stand") == plate.read_bytes()
    with pytest.raises(ValueError):
        state.plate_download("old", "Stand")
    template.write_bytes(b"changed")
    assert state.status()["current"]["stand"]["slice"]["stale"]
    with pytest.raises(ValueError):
        state.plate_download("new", "Stand")


def click(**changes):
    return {**{k: v for k, v in PIN.items() if k != "note"}, "expected_id": None, **changes}


def test_click_is_not_a_comment_and_old_pins_are_never_active(state):
    tools = PlayTools(Workspace(state.workspace, state.root.parent, Path("unused")))
    historical = state.save_pin(PIN)
    assert tools.play_status()["active_selection"] is None
    point = state.select(click(world_mm=[0, 0, 0], source="fake", note="ignored"))
    assert point == tools.play_status()["active_selection"]
    assert point["world_mm"] == pytest.approx([2.7, 5.2, 7])
    assert point["local_mm"] == PIN["local_mm"]
    assert point["source"].endswith("v12b/design.py:13")
    assert point["source_sha256"] == state.hashes()
    assert point["revision"] == "new" and not point["stale"]
    assert "note" not in point and point["mesh_sha256"]
    other = state.select(click(expected_id=point["id"], local_mm=[0.1, 0.1, 0]))
    assert tools.play_status()["active_selection"] == other
    assert point["id"] != other["id"]
    for change in ({"clear": True}, {"local_mm": [0.5, 0, 0]}):
        with pytest.raises(ValueError, match="другом окне"):
            state.select(click(expected_id=point["id"], **change))
    assert tools.play_status()["active_selection"] == other
    state.select({"clear": True, "revision": "new", "expected_id": other["id"]})
    status = tools.play_status()
    assert status["active_selection"] is None and status["selection"] is None
    assert status["pins"] == [historical]


@pytest.mark.parametrize(
    "bad",
    [
        {"revision": "old"},
        {"local_mm": [0, 0, 0.3]},
        {"part_id": "missing"},
        {"stroke_mm": 1.26},
        {"triangle": -1},
        {"local_mm": [0, float("inf"), 0]},
    ],
)
def test_bad_click_cannot_replace_real_point(state, bad):
    current = state.select(click())
    with pytest.raises((KeyError, ValueError)):
        state.select(click(expected_id=current["id"], **bad))
    assert state.status()["active_selection"] == current


def test_active_selection_invalidated_on_edit_and_not_projected_to_new_revision(state):
    point = state.select(click())
    source = state.source("design.py")
    source.write_text("changed")
    assert state.status()["active_selection"] is None
    assert state.status()["selection"]["stale"]
    data = state.read()
    data["current"].update(inputs=state.hashes(), revision="rebuilt")
    write_json(state.index, data)
    assert not state.status()["stale"]
    assert state.status()["active_selection"] is None
    assert state.status()["selection"] == {**point, "stale": True}
    new = state.select(click(revision="rebuilt", expected_id=point["id"]))
    assert state.status()["active_selection"] == new


def test_selection_rechecks_inputs_before_publication(state, monkeypatch):
    from bambu_loop import play_state

    verify = play_state._verify_point

    def change(*args):
        verify(*args)
        state.source("design.py").write_text("changed after validation")

    monkeypatch.setattr(play_state, "_verify_point", change)
    with pytest.raises(ValueError, match="Ревизия изменилась"):
        state.select(click())
    assert state.status()["selection"] is None
