"""One session owns its viewer and publishes only snapshots of successful operations."""

import json
from pathlib import Path

import pytest
from test_project import fixture

from bambu_loop.live_view import LiveView
from bambu_loop.project import ProjectTools
from bambu_loop.slicing import SliceTools
from bambu_loop.viewer_bridge import ProjectProxy
from bambu_loop.workspace import Workspace, WorkspaceInputError


@pytest.fixture
def live(tmp_path):
    output = tmp_path / "output"
    output.mkdir()
    viewer = LiveView("project")
    viewer.link.url = "http://127.0.0.1:1234/private/"
    project = ProjectTools(Workspace(tmp_path, output, Path("/unused")), viewer)
    model = fixture(tmp_path / "model.3mf")
    return viewer, project, model


def read(viewer):
    return json.loads(viewer.read("state"))


def test_inspection_is_enough_to_request_visible_browser(live, monkeypatch):
    viewer, project, path = live
    started = []

    def start(snapshot):
        started.append(snapshot)
        return viewer.link.url

    monkeypatch.setattr(viewer.link, "start", start)
    inspect = viewer.tool(project.inspect_project)
    assert not started
    result = inspect(path)
    assert started == [viewer.read]
    assert result["viewer_action"]["tool"] == "open_in_codex"
    assert result["viewer_action"]["arguments"] == {
        "placement": "right",
        "target": {"type": "browser", "url": result["viewer_url"]},
    }
    assert viewer.open_viewer()["viewer_url"] == result["viewer_url"]
    state = read(viewer)
    assert state["current"]["sha256"] == result["sha256"]
    assert path not in str(state) and state["baseline"] is None
    assert "meshes" in json.loads(viewer.read(state["current"]["plates"][0]["scene"]))
    assert b"" == viewer.read(path)
    project.preview_plate()
    assert read(viewer)["focus"] == {"plate": 1}


def test_published_revisions_are_isolated_and_invalidated(live):
    viewer, project, path = live
    result = viewer.tool(project.inspect_project)(path)
    digest = result["sha256"]
    original = read(viewer)
    source = Path(path)
    viewer.start_slice(source, digest)
    assert read(viewer)["status"] == "slicing"
    plate = project.workspace.output / "plate_1.gcode"
    plate.write_text("M83\n; CHANGE_LAYER\n; Z_HEIGHT: .2\nG1 X8 Y3 E1\n")
    viewer.finish_slice(source, digest, [{"gcode": str(plate)}])
    sliced = read(viewer)
    assert sliced["status"] == "sliced"
    assert original["current"]["plates"][0]["heights"] == []
    assert sliced["current"]["plates"][0]["heights"] == [0.2]
    asset = sliced["current"]["plates"][0]["paths"]
    viewer.tool(project.inspect_project)(path)
    assert read(viewer)["status"] == "sliced"
    project.set_experiment_setting("wall_loops", "4")
    assert read(viewer)["pending"] == {"wall_loops": "4"}
    saved = project.save_experiment("variant")
    state = read(viewer)
    assert state["current"]["name"] == Path(saved["saved"]).name
    assert state["baseline"] == sliced["current"]
    assert state["current"]["plates"][0]["paths"] is None
    assert viewer.read(asset)
    Path(saved["saved"]).write_bytes(b"edited")
    assert read(viewer)["status"] == "stale"
    assert read(viewer)["current"] is None
    assert viewer.read(asset) == b""
    viewer.open_viewer(reset=True)
    assert read(viewer)["status"] == "waiting"
    assert read(viewer)["baseline"] is None
    assert not viewer.read(asset)


def test_failed_inspection_cannot_display_previous_current(live):
    viewer, project, path = live
    inspect = viewer.tool(project.inspect_project)
    inspect(path)
    with pytest.raises(WorkspaceInputError):
        inspect(str(Path(path).with_name("missing.3mf")))
    assert read(viewer)["status"] == "error"
    assert read(viewer)["current"] is None


def test_headless_mode_keeps_inspection_available(live):
    viewer, project, path = live
    viewer.link.url = None
    result = viewer.tool(project.inspect_project)(path)
    assert result["summary"]["plates"]
    assert result["viewer_url"] is None


def test_project_proxy_rejects_non_asset_requests_before_ipc():
    for key in ["../secret", "", "a" * 65, "a" * 63, "/state", "g" * 64]:
        with pytest.raises(ValueError):
            ProjectProxy(None, None).read(key)


def test_stale_slice_cannot_be_served(live):
    viewer, project, path = live
    digest = viewer.tool(project.inspect_project)(path)["sha256"]
    plate = project.workspace.output / "plate_1.gcode"
    plate.write_text("M83\n; CHANGE_LAYER\n; Z_HEIGHT: .2\nG1 X8 Y3 E1\n")
    viewer.finish_slice(Path(path), digest, [{"gcode": str(plate)}])
    tool = viewer.tool(SliceTools(project.workspace, viewer).preview_exact_layer)
    assert tool(str(plate)).data.startswith(b"\x89PNG")
    assert read(viewer)["focus"] == {"plate": 1, "layer": 1}
    plate.unlink()
    assert read(viewer)["status"] == "stale"


def test_original_layer_preview_keeps_both_models_and_their_paths(live):
    viewer, project, path = live
    viewer.tool(project.inspect_project)(path)

    def sliced(source, run):
        plate = project.workspace.output / run / "plate_1.gcode"
        plate.parent.mkdir()
        plate.write_text("M83\n; CHANGE_LAYER\n; Z_HEIGHT: .2\nG1 X8 Y3 E1\n")
        digest = viewer.current.model["sha256"]
        viewer.start_slice(source, digest)
        viewer.finish_slice(source, digest, [{"gcode": str(plate)}])
        return plate

    original = sliced(Path(path), "original")
    project.set_experiment_setting("wall_loops", "4")
    variant = Path(project.save_experiment("variant")["saved"])
    changed = sliced(variant, "changed")
    comparison = read(viewer)
    viewer.layer(original, 1)
    state = read(viewer)
    assert state["current"] == comparison["current"]
    assert state["baseline"] == comparison["baseline"]
    assert state["focus"] == {"variant": "baseline", "plate": 1, "layer": 1}
    viewer.layer(changed, 1)
    assert read(viewer)["current"] == comparison["current"]
    assert read(viewer)["focus"] == {"plate": 1, "layer": 1}
    project.preview_plate()
    assert read(viewer)["focus"] == {"plate": 1, "variant": "baseline"}
    assert read(viewer)["current"] == comparison["current"]


def test_replacement_during_inspection_never_marks_old_geometry_ready(live):
    from bambu_loop.archive import read_project

    viewer, _, path = live
    original = read_project(Path(path))
    replacement = Path(path).with_name("replacement.3mf")
    fixture(replacement, items='<item objectid="11" transform="1 0 0 0 1 0 0 0 1 80 30 1"/>')
    replacement.replace(path)
    viewer.show(original)
    assert read(viewer)["status"] == "stale"
    assert read(viewer)["current"] is None
    viewer.show(read_project(Path(path)))
    assert read(viewer)["status"] == "ready"
    assert read(viewer)["current"]["sha256"] != original.digest


def test_plate_preview_does_not_clear_staged_changes(live):
    viewer, project, path = live
    viewer.tool(project.inspect_project)(path)
    project.set_experiment_setting("wall_loops", "4")
    project.preview_plate()
    assert read(viewer)["status"] == "pending"
    assert read(viewer)["pending"] == {"wall_loops": "4"}
