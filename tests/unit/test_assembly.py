"""Non-PLAY coverage without installing CadQuery or starting Bambu Studio."""

import json
import sys
from pathlib import Path

import numpy as np
import pytest
import trimesh

from bambu_loop.assembly import AssemblyState, AssemblyTools, _geometry
from bambu_loop.cli import main
from bambu_loop.play_state import write_json
from bambu_loop.workspace import Workspace


@pytest.fixture
def workspace(tmp_path):
    project, output = tmp_path / "source", tmp_path / "output"
    project.mkdir()
    (project / "factory.py").write_text("def objects(): pass")
    (project / "reference.3mf").write_bytes(b"fixture")
    write_json(
        project / "loop.json",
        dict(
            title="Рама",
            source="factory.py",
            factory="objects",
            part="slide",
            template="reference.3mf",
            lift_mm=0.30,
        ),
    )
    return Workspace(project, output, Path("unused"))


def geometry(directory, config):
    (directory / "stl").mkdir(parents=True)
    data = {"line": 1, "parts": {}}
    # All bodies use their own local reference. Names must not activate any
    # pair exclusions from a different project's collision rules.
    for name, pos in (
        ("slide", [5, 7, 0]),
        ("roof", [5, 7, 1.1]),
        ("play", [15, 0, 0]),
        ("tip", [15, 0, 0.5]),
    ):
        mesh = trimesh.creation.box(extents=[1, 1, 1])
        mesh.apply_translation([0, 0, 0.5])
        mesh.export(directory / "stl" / f"{name}.stl")
        data["parts"][name] = dict(origin=pos, volume_mm3=1.0)
    return _geometry(directory, config, data)


def test_absolute_source_inside_workspace_is_not_a_portable_reference(workspace):
    state = AssemblyState(workspace.source, workspace.output)
    with pytest.raises(ValueError, match="relative"):
        state.source(str(workspace.source / "factory.py"))


def test_one_shot_build_requires_explicit_assembly_mode(workspace, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["bambu-loop", str(workspace.source), "--rebuild"])
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 2
    assert "--rebuild requires --assembly" in capsys.readouterr().err
    assert not workspace.output.exists()


def test_display_colors_leave_meshes_and_motion_unchanged(workspace):
    state = AssemblyState(workspace.source, workspace.output)
    original = geometry(workspace.output / "before", state.config())
    colors = {"slide": "#F06a30"}
    write_json(workspace.source / "loop.json", dict(state.config(), colors=colors))
    colored = geometry(workspace.output / "after", state.config())
    assert colored["assembly"].pop("colors") == colors
    assert original["assembly"].pop("colors") == {}
    assert colored == original


@pytest.mark.parametrize("colors", [None, [], {"slide": "blue"}, {"slide": 0}])
def test_invalid_display_colors(workspace, colors):
    state = AssemblyState(workspace.source, workspace.output)
    write_json(workspace.source / "loop.json", dict(state.config(), colors=colors))
    with pytest.raises(ValueError, match="RRGGBB"):
        state.config()


def test_lift_has_no_play_specific_exclusions(workspace):
    state = AssemblyState(workspace.source, workspace.output)
    report = geometry(workspace.output, state.config())
    assert len(report["frames"]) == 7
    assert report["check"]["excluded_pairs"] == []
    fixed, moving = report["collisions"]
    assert fixed["pair"] == ["play", "tip"] and fixed["first_mm"] == 0
    assert fixed["max_mm3"] == pytest.approx(0.5)
    assert moving["pair"] == ["roof", "slide"]
    assert moving["onset_bracket_mm"] == [0.1, 0.15]
    assert moving["max_mm3"] == pytest.approx(0.2)
    assert report["frames"][-1]["parts"]["slide"]["matrix"][12:15] == [5, 7, 0.3]


def test_assembly_click_and_source_invalidation(workspace, monkeypatch):
    from bambu_loop import assembly

    tools = AssemblyTools(workspace)

    def generate(directory):
        report = geometry(directory, tools.state.config())
        return report

    monkeypatch.setattr(assembly, "_generate", generate)
    monkeypatch.setattr(assembly, "_geometry", lambda _d, _c, data: data)
    monkeypatch.setattr(
        assembly,
        "prepare_single",
        lambda template, *args: dict(
            path=str(template),
            source_sha256=tools.state.hashes()["reference.3mf"],
            translations_mm={"slide": [120, 135, 0]},
            changed_parts=[],
        ),
    )
    returned = tools.rebuild_assembly()
    assert returned["current"]["status"] == "collision" and not returned["current"]["slice"]
    state = tools.state
    scene = json.loads(state.scene(returned["revision"]))
    current = state.read()["current"]
    stl = state.root / current["run"] / "stl" / "slide.stl"
    local = np.frombuffer(stl.read_bytes(), "<f4", 9, 96).reshape(3, 3).mean(axis=0).tolist()
    assert scene["fit"]["parts"]["slide"]["matrix"][12:15] == [120, 135, 0]
    selection = state.select(
        dict(
            scene="assembly",
            part_id="slide",
            revision=returned["revision"],
            expected_id=None,
            triangle=0,
            local_mm=local,
            stroke_mm=0.2,
        )
    )
    assert selection["world_mm"] == pytest.approx(np.array(local) + [5, 7, 0.2])
    assert selection["source"] == str(workspace.source / "factory.py:1")
    state.source("factory.py").write_text("# new")
    status = tools.assembly_status()
    assert status["active_selection"] is None and status["selection"]["stale"]
    assert "rebuild_assembly" in status["reason"]


@pytest.mark.parametrize(
    "field,bad",
    [
        ("lift_mm", 0.035),
        ("lift_mm", 0),
        ("source", "../escape.py"),
        ("source", "bad.txt"),
        ("template", "dir/missing.3mf"),
        ("labels", {"id": True}),
    ],
)
def test_bad_input_rejected_before_cad(workspace, field, bad):
    state = AssemblyState(workspace.source, workspace.output)
    write_json(workspace.source / "loop.json", {**state.config(), field: bad})
    with pytest.raises(ValueError):
        state.hashes()
