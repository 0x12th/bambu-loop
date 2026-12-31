import json

import pytest

from bambu_loop.presets import overrides


@pytest.fixture
def system(tmp_path, monkeypatch):
    root = tmp_path / "profiles/BBL"
    root.mkdir(parents=True)
    profiles = {
        "process_base": {
            "type": "process",
            "wall_loops": "2",
            "top_shell_layers": "5",
            "bottom_shell_layers": "3",
            "sparse_infill_density": "15%",
            "outer_wall_speed": ["200"],
            "seam_embedded_headroom": "1",
        },
        "process_extra": {"layer_height": "0.16"},
        "Print": {
            "inherits": "process_base",
            "include": ["process_extra"],
            "description": "system",
            "compatible_printers": ["system"],
        },
        "filament_base": {
            "type": "filament",
            "eng_plate_temp": ["55"],
            "eng_plate_temp_initial_layer": ["55"],
        },
        "PLA": {"inherits": "filament_base", "filament_id": "system-id"},
    }
    index = {"process_list": [], "filament_list": []}
    for name, profile in profiles.items():
        filename = name + ".json"
        (root / filename).write_text(json.dumps(profile))
        category = "filament" if name in {"filament_base", "PLA"} else "process"
        index[category + "_list"].append({"name": name, "sub_path": filename})
    root.with_suffix(".json").write_text(json.dumps(index))
    monkeypatch.setenv("BAMBU_STUDIO_RESOURCES", str(tmp_path))
    return root


def sample():
    return {
        "print_settings_id": "Print",
        "filament_settings_id": ["PLA", "PLA"],
        "wall_loops": "3",
        "top_shell_layers": "4",
        "bottom_shell_layers": "4",
        "sparse_infill_density": "12%",
        "outer_wall_speed": ["75"],
        "seam_embedded_headroom": "0",
        "layer_height": "0.16",
        "eng_plate_temp": ["0", "0"],
        "eng_plate_temp_initial_layer": ["0", "0"],
        "different_settings_to_system": ["explicit;wall_loops", "", ""],
        "explicit": "preserve",
        "curr_bed_type": "Textured PEI Plate",
        "description": "project metadata",
        "filament_id": ["custom", "custom"],
        "compatible_printers": ["project"],
        "custom": "unclassified",
    }


def test_system_differences_include_inheritance_and_slot_values(system):
    result = overrides(sample())
    assert result == {
        key: sample()[key]
        for key in (
            "curr_bed_type",
            "explicit",
            "wall_loops",
            "top_shell_layers",
            "bottom_shell_layers",
            "sparse_infill_density",
            "outer_wall_speed",
            "seam_embedded_headroom",
            "eng_plate_temp",
            "eng_plate_temp_initial_layer",
        )
    }


def test_matching_values_and_metadata_do_not_add_noise(system):
    settings = sample()
    settings.update(
        wall_loops="2",
        top_shell_layers="5",
        bottom_shell_layers="3",
        sparse_infill_density="15%",
        outer_wall_speed=["200"],
        seam_embedded_headroom="1",
        eng_plate_temp=["55", "55"],
        eng_plate_temp_initial_layer=["55", "55"],
    )
    assert overrides(settings) == {
        key: settings[key] for key in ("curr_bed_type", "explicit", "wall_loops")
    }


@pytest.mark.parametrize("name", ["unknown", "../../private", "Print.json"])
def test_unknown_names_only_keep_explicit_settings(system, name):
    settings = sample()
    settings["print_settings_id"] = name
    assert overrides(settings) == {
        key: settings[key] for key in ("curr_bed_type", "explicit", "wall_loops")
    }


def test_absent_system_install_keeps_explicit_settings(monkeypatch):
    monkeypatch.delenv("BAMBU_STUDIO_RESOURCES", raising=False)
    assert overrides(sample()) == {
        key: sample()[key] for key in ("curr_bed_type", "explicit", "wall_loops")
    }


@pytest.mark.parametrize("case", ["cycle", "missing", "external", "invalid"])
def test_broken_system_profiles_fall_back_without_reading_user_files(system, case):
    if case == "cycle":
        (system / "process_base.json").write_text('{"inherits":"Print"}')
    elif case == "missing":
        (system / "process_base.json").unlink()
    elif case == "invalid":
        (system / "process_base.json").write_text("invalid json")
    else:
        (system.parent / "outside.json").write_text('{"wall_loops":"80"}')
        index = json.loads(system.with_suffix(".json").read_text())
        index["process_list"][0]["sub_path"] = "../outside.json"
        system.with_suffix(".json").write_text(json.dumps(index))
    assert overrides(sample()) == {
        key: sample()[key] for key in ("curr_bed_type", "explicit", "wall_loops")
    }


def test_result_does_not_mutate_source_lists(system):
    settings = sample()
    result = overrides(settings)
    result["eng_plate_temp"].append("private mutation")
    assert settings["eng_plate_temp"] == ["0", "0"]


def test_numeric_spelling_and_percent_defaults_do_not_add_noise(system):
    profile = system / "process_base.json"
    data = json.loads(profile.read_text())
    data.update(skin_infill_depth="2.0", bottom_surface_density="100", enable_prime_tower="1")
    profile.write_text(json.dumps(data))
    settings = sample()
    settings.update(skin_infill_depth="2", bottom_surface_density="100%", enable_prime_tower="0")
    assert overrides(settings)["enable_prime_tower"] == "0"
    assert not {"skin_infill_depth", "bottom_surface_density"} & set(overrides(settings))


@pytest.mark.parametrize("markers", [None, "wall_loops", 4])
def test_malformed_change_markers_use_no_guessed_keys(monkeypatch, markers):
    monkeypatch.delenv("BAMBU_STUDIO_RESOURCES", raising=False)
    settings = sample()
    settings["different_settings_to_system"] = markers
    assert overrides(settings) == {"curr_bed_type": "Textured PEI Plate"}


def test_non_mapping_profile_falls_back(system):
    (system / "process_base.json").write_text("null")
    assert overrides(sample()) == {
        key: sample()[key] for key in ("curr_bed_type", "explicit", "wall_loops")
    }
