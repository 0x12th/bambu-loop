from bambu_loop.slicing import gcode_metrics


def test_metrics_from_actual_gcode_header_format(tmp_path):
    gcode = tmp_path / "plate_1.gcode"
    gcode.write_text(
        "; total estimated time: 27m 20s\n"
        "; total filament weight [g] : 4.29\n"
        "; total layer number: 87\n"
        "G1 X12.3 Y4.56 E0.01\n"
    )
    assert gcode_metrics(gcode) == {
        "gcode": str(gcode),
        "estimated_time": "27m 20s",
        "grams": "4.29",
        "layers": "87",
    }


def test_missing_metrics_are_not_invented(tmp_path):
    gcode = tmp_path / "plate_1.gcode"
    gcode.write_text("G28\n")
    assert gcode_metrics(gcode) == {
        "gcode": str(gcode),
        "estimated_time": None,
        "grams": None,
        "layers": None,
    }
