import io
import math

import pytest
from PIL import Image

from bambu_loop.toolpaths import Segment, layer_paths, render_layer


def marked(body, height=0.2):
    return f"; CHANGE_LAYER\n; Z_HEIGHT: {height}\n; layer num/total_layer_count: 1/1\n{body}"


def test_relative_extrusion_ignores_startup_travel_and_retraction():
    text = "M83\nG1 X100 Y100 E5\n" + marked(
        "G1 X1 Y2 Z.2\nG1 X4 E.1\nG1 X5 E-.1\nG1 Y7\nG1 Y8 E.2\n"
    )
    segments, index, height, count = layer_paths(text)
    assert segments == [Segment((1, 2), (4, 2)), Segment((5, 7), (5, 8))]
    assert (index, height, count) == (1, 0.2, 1)


def test_absolute_extrusion_reset_and_relative_axis_modes():
    text = "M82\n" + marked(
        "G92 E12\nG1 X1 Y2 E12.1\nG1 X3 E12.05\nG92 E0\nG91\nG1 X2 Y1 E.3\nG90\nG1 X7 Y8 E.4\n"
    )
    segments, *_ = layer_paths(text)
    assert segments == [
        Segment((0, 0), (1, 2)),
        Segment((3, 2), (5, 3)),
        Segment((5, 3), (7, 8)),
    ]


def test_layer_numbers_height_selection_and_z_hop():
    text = "M83\n" + marked("G1 X1 E.1\nG1 Z5\nG1 Z.2\nG1 X2 E.1\n")
    text += "; CHANGE_LAYER\n; Z_HEIGHT: .4\n; layer num/total_layer_count: 2/2\nG1 X3 Z.4 E.2\n"
    segments, index, height, count = layer_paths(text, None, 0.35)
    assert segments == [Segment((2, 0), (3, 0))]
    assert (index, height, count) == (2, 0.4, 2)
    assert len(layer_paths(text, 1)[0]) == 2
    with pytest.raises(ValueError, match="between 1 and 2"):
        layer_paths(text, 3)


def test_bambu_layer_number_markers_without_change_layer():
    text = "M83\n; layer num/total_layer_count: 1/2\nG1 Z.2\nG1 X2 E.2\n"
    text += "; layer num/total_layer_count: 2/2\nG1 Z.4\nG1 X4 E.1\n"
    assert layer_paths(text, 2) == ([Segment((2, 0), (4, 0))], 2, 0.4, 2)


@pytest.mark.parametrize("code,side", [("G2", -1), ("G3", 1)])
def test_full_circle_and_arc_endpoints(code, side):
    text = "M83\nG1 X1 Y0\n" + marked(f"{code} X-1 Y0 I-1 J0 E1\n")
    segments, *_ = layer_paths(text)
    assert len(segments) > 3
    assert segments[0].start == (1, 0)
    assert segments[-1].end == (-1, 0)
    assert all(side * point[1] >= -1e-10 for s in segments for point in (s.start, s.end))
    assert all(math.hypot(*s.end) == pytest.approx(1) for s in segments)
    circle = "M83\nG1 X1\n" + marked(f"{code} I-1 J0 E1\n")
    segments, *_ = layer_paths(circle)
    assert segments[0].start == segments[-1].end == (1, 0)
    assert max(s.end[1] for s in segments) > 0.9
    assert min(s.end[1] for s in segments) < -0.9


def test_r_radius_minor_major_and_absolute_centres():
    prefix = "M83\nG1 X1\n"
    minor = layer_paths(prefix + marked("G3 X0 Y1 R1 E1\n"))[0]
    major = layer_paths(prefix + marked("G3 X0 Y1 R-1 E1\n"))[0]
    assert len(major) > len(minor) * 2
    absolute = layer_paths(prefix + marked("G90.1\nG3 X0 Y1 I0 J0 E1\n"))[0]
    assert len(absolute) == len(minor)
    assert all(math.hypot(*segment.end) == pytest.approx(1) for segment in absolute)


def test_bambu_rounded_arc_and_nonextruding_spiral_lift():
    text = "M83\nG1 X159.582 Y115.163\n" + marked(
        "G3 X160.203 Y114.997 I.94 J2.274 E.02403\nG17\nG3 Z1 I1.217 J0 P1 F42000\n"
    )
    segments, *_ = layer_paths(text)
    assert segments[0].start == (159.582, 115.163)
    assert segments[-1].end == (160.203, 114.997)
    assert 1 < len(segments) < 20


def test_custom_end_extrusion_is_excluded():
    text = "M83\n" + marked("G1 X1 E1\n; MACHINE_END_GCODE_START\nG1 X99 E12\n")
    assert layer_paths(text)[0] == [Segment((0, 0), (1, 0))]


def test_tool_changes_keep_absolute_extrusion_independent():
    text = "M82\n" + marked("T0\nG1 X1 E5\nT1\nG1 X2 E1\nT0\nG1 X3 E6\n")
    assert [s.tool for s in layer_paths(text)[0]] == [0, 1, 0]


def test_coordinate_reset_preserves_physical_path_and_absolute_arc_centres():
    text = "M83\nG1 X11 Y10\n" + marked("G92 X1 Y0\nG90.1\nG3 X0 Y1 I0 J0 E1\nG1 X-1 E1\n")
    segments, *_ = layer_paths(text)
    assert segments[0].start == (11, 10)
    assert segments[-2].end == (10, 11)
    assert segments[-1] == Segment((10, 11), (9, 11))


def test_inch_mode_and_numbered_compact_moves():
    text = "G20\nM83\n" + marked("N3 G1X1Y2E.1*55\n")
    assert layer_paths(text)[0] == [Segment((0, 0), (25.4, 50.8))]


@pytest.mark.parametrize(
    "layer,z",
    [
        (0, None),
        (-1, None),
        (1.5, None),
        (True, None),
        (float("inf"), None),
        (None, float("nan")),
        (None, -1),
    ],
)
def test_invalid_layer_selection(layer, z):
    with pytest.raises(ValueError):
        layer_paths(marked("M83\nG1 X1 E.1"), layer, z)


@pytest.mark.parametrize("body", ["G18\nG2 X2 I1 E1", "G2 X2 R.5 E1", "G3 X2 E1", "G3 X2 I1 P0 E1"])
def test_unsupported_or_invalid_extrusion_arcs_fail_explicitly(body):
    with pytest.raises(ValueError):
        layer_paths("M83\n" + marked(body))


def test_no_markers_does_not_infer_layers_from_startup():
    assert layer_paths("M83\nG1 X1 Y1 E2\nG1 Z.2\n") == ([], 1, 0.0, 0)


def test_layer_png_handles_vertical_and_empty_paths_at_both_scales():
    for segments in ([], [Segment((128, 128), (128, 148))]):
        for zoom in (False, True):
            data = render_layer(segments, title="Bambu layer 1", zoom=zoom)
            with Image.open(io.BytesIO(data)) as image:
                assert image.format == "PNG"
                assert image.size == (900, 900)
                assert len(image.getcolors(maxcolors=1_000_000)) > 2


def test_renderer_rejects_bad_coordinates_and_bed_size():
    with pytest.raises(ValueError):
        render_layer([Segment((float("inf"), 0), (2, 1))])
    with pytest.raises(ValueError):
        render_layer([], (0, 256))
