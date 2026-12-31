import json
import zipfile
from hashlib import sha256

import pytest

from bambu_loop.experiment import Experiment


@pytest.fixture
def project(tmp_path):
    settings = {
        "printer_settings_id": "test-printer",
        "wall_loops": "2",
        "top_shell_layers": "5",
        "bottom_shell_layers": "3",
        "layer_height": "0.2",
        "sparse_infill_density": "15%",
        "enable_support": "0",
        "brim_type": "auto_brim",
        "different_settings_to_system": ["wall_loops;custom_setting", "filament_setting", ""],
        "custom_setting": ["preserve", "exactly"],
    }
    source = tmp_path / "source.3mf"
    with zipfile.ZipFile(source, "w", zipfile.ZIP_DEFLATED) as z:
        z.comment = b"archive note"
        z.writestr("Metadata/project_settings.config", json.dumps(settings))
        z.writestr("3D/3dmodel.model", b"layout and actual mesh bytes")
        z.writestr("Metadata/model_settings.config", b"object overrides")
        z.writestr("Metadata/plate_1.png", b"preview")
    original = source.read_bytes()
    return source, settings, original


def make_experiment(project):
    source, settings, original = project
    return Experiment(source, sha256(original).hexdigest(), settings)


def test_changes_only_project_config_keeps_slots_and_metadata(project, tmp_path):
    source, settings, original = project
    experiment = make_experiment(project)
    experiment.set_setting("wall_loops", "4")
    experiment.set_setting("layer_height", "0.16")
    result = experiment.save(tmp_path, "variant")
    assert result["unchanged"] and result["requires_reslice"]
    assert source.read_bytes() == original
    assert settings["wall_loops"] == "2"
    with zipfile.ZipFile(source) as a, zipfile.ZipFile(result["saved"]) as b:
        assert a.namelist() == b.namelist()
        assert a.comment == b.comment
        for old, new in zip(a.infolist(), b.infolist()):
            assert old.filename == new.filename
            assert old.date_time == new.date_time
            assert old.compress_type == new.compress_type
            assert old.external_attr == new.external_attr
            if old.filename != "Metadata/project_settings.config":
                assert a.read(old) == b.read(new)
        output = json.loads(b.read("Metadata/project_settings.config"))
    assert output["wall_loops"] == "4"
    assert output["layer_height"] == "0.16"
    assert output["different_settings_to_system"] == [
        "wall_loops;custom_setting;layer_height",
        "filament_setting",
        "",
    ]
    allowed = {"wall_loops", "layer_height", "different_settings_to_system"}
    assert {k: v for k, v in output.items() if k not in allowed} == {
        k: v for k, v in settings.items() if k not in allowed
    }


def test_output_conflicts_and_source_names_never_overwrite(project, tmp_path):
    experiment = make_experiment(project)
    first = experiment.save(tmp_path, "source")
    second = experiment.save(tmp_path, "source")
    assert first["saved"].endswith("source-2.3mf")
    assert second["saved"].endswith("source-3.3mf")
    assert project[0].read_bytes() == project[2]
    assert not first["requires_reslice"]


@pytest.mark.parametrize(
    "name", ["../escape", "/absolute", "with space", "model.3mf", "", "x" * 81]
)
def test_invalid_output_name(project, tmp_path, name):
    with pytest.raises(ValueError):
        make_experiment(project).save(tmp_path, name)


@pytest.mark.parametrize(
    "key,value",
    [
        ("wall_loops", "-1"),
        ("wall_loops", "1.5"),
        ("layer_height", "0"),
        ("layer_height", "nan"),
        ("layer_height", "inf"),
        ("sparse_infill_density", "101%"),
        ("sparse_infill_density", "-1%"),
        ("enable_support", "yes"),
        ("brim_type", "nonsense"),
        ("printer_settings_id", "replacement"),
        ("wall_loops", "2147483648"),
    ],
)
def test_invalid_setting_is_atomic(project, key, value):
    experiment = make_experiment(project)
    with pytest.raises(ValueError):
        experiment.set_setting(key, value)
    assert experiment.settings == project[1]


@pytest.mark.parametrize(
    "key,value,expected",
    [
        ("wall_loops", "0", "0"),
        ("top_shell_layers", "4", "4"),
        ("bottom_shell_layers", "0", "0"),
        ("layer_height", "0.12", "0.12"),
        ("sparse_infill_density", "50", "50%"),
        ("enable_support", "true", "1"),
        ("brim_type", "outer_only", "outer_only"),
    ],
)
def test_supported_changes(project, key, value, expected):
    result = make_experiment(project).set_setting(key, value)
    assert result["value"] == expected
    assert result["pending_settings"] == {key: expected}


def test_numeric_json_types_are_retained(project):
    source, settings, _ = project
    settings.update(wall_loops=2, layer_height=0.2, enable_support=False)
    with zipfile.ZipFile(source) as z:
        files = [(item, z.read(item)) for item in z.infolist()]
    with zipfile.ZipFile(source, "w") as z:
        for item, data in files:
            z.writestr(
                item,
                json.dumps(settings) if item.filename.endswith("project_settings.config") else data,
            )
    experiment = Experiment(source, sha256(source.read_bytes()).hexdigest(), settings)
    assert type(experiment.set_setting("wall_loops", "4")["value"]) is int
    assert type(experiment.set_setting("layer_height", "0.16")["value"]) is float
    assert type(experiment.set_setting("enable_support", "true")["value"]) is bool


def test_reverting_setting_restores_exact_archive(project, tmp_path):
    experiment = make_experiment(project)
    experiment.set_setting("wall_loops", "4")
    experiment.set_setting("wall_loops", "2")
    result = experiment.save(tmp_path, "identical")
    assert result["changed_settings"] == {}
    assert (tmp_path / "identical.3mf").read_bytes() == project[2]


def test_rejects_changed_source_before_setting_or_saving(project, tmp_path):
    experiment = make_experiment(project)
    project[0].write_bytes(b"new geometry revision")
    with pytest.raises(ValueError, match="source changed"):
        experiment.set_setting("wall_loops", "4")
    with pytest.raises(ValueError, match="source changed"):
        experiment.save(tmp_path, "bad")
    assert not (tmp_path / "bad.3mf").exists()


def test_rejects_settings_from_another_source(project):
    source, settings, original = project
    settings["wall_loops"] = "7"
    with pytest.raises(ValueError, match="do not match"):
        Experiment(source, sha256(original).hexdigest(), settings)


def test_symlink_output_collision_is_not_followed(project, tmp_path):
    outside = tmp_path / "private.bin"
    outside.write_bytes(b"preserve")
    (tmp_path / "experiment.3mf").symlink_to(outside)
    result = make_experiment(project).save(tmp_path, "experiment")
    assert result["saved"].endswith("experiment-2.3mf")
    assert outside.read_bytes() == b"preserve"


def test_missing_override_slots_decline_changed_export(project, tmp_path):
    source, settings, _ = project
    del settings["different_settings_to_system"]
    with zipfile.ZipFile(source, "w") as z:
        z.writestr("Metadata/project_settings.config", json.dumps(settings))
    experiment = Experiment(source, sha256(source.read_bytes()).hexdigest(), settings)
    experiment.set_setting("wall_loops", "4")
    with pytest.raises(ValueError, match="Missing Bambu override slots"):
        experiment.save(tmp_path, "unsafe")
    assert not (tmp_path / "unsafe.3mf").exists()


def test_never_carries_old_gcode_into_an_experiment(project):
    source, settings, _ = project
    with zipfile.ZipFile(source, "a") as archive:
        archive.writestr("Metadata/plate_1.gcode", b"old slice")
    with pytest.raises(ValueError, match="unsliced"):
        Experiment(source, sha256(source.read_bytes()).hexdigest(), settings)
