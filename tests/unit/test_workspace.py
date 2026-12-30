from pathlib import Path

import pytest

from bambu_loop.workspace import Workspace


@pytest.fixture
def workspace(tmp_path):
    source = tmp_path / "source"
    output = tmp_path / "output"
    source.mkdir()
    output.mkdir()
    return Workspace(source, output, Path("/unused/slicer"))


def test_allows_source_and_output_model(workspace):
    for root in (workspace.source, workspace.output):
        model = root / "part.3mf"
        model.touch()
        assert workspace.input_file(str(model), ".3mf") == model


def test_rejects_outside_path_and_symlink(workspace, tmp_path):
    outside = tmp_path / "private.3mf"
    outside.touch()
    link = workspace.source / "link.3mf"
    link.symlink_to(outside)
    for target in (outside, link):
        with pytest.raises(ValueError):
            workspace.input_file(str(target), ".3mf")


def test_gcode_preview_accepts_generated_output_only(workspace):
    for folder in (workspace.source, workspace.output):
        (folder / "test.gcode").touch()
    with pytest.raises(ValueError):
        workspace.input_file(str(workspace.source / "test.gcode"), ".gcode", output_only=True)
    assert (
        workspace.input_file(str(workspace.output / "test.gcode"), ".gcode", output_only=True)
        == workspace.output / "test.gcode"
    )


def test_rejects_missing_or_unsupported_file(workspace):
    missing = workspace.source / "missing.3mf"
    unsupported = workspace.source / "part.stl"
    unsupported.touch()
    for path in (missing, unsupported):
        with pytest.raises(ValueError):
            workspace.input_file(str(path), ".3mf")
