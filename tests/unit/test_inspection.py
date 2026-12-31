import io

import numpy as np
import pytest
import trimesh
from PIL import Image

from bambu_loop.inspection import measure_mesh, print_risks
from bambu_loop.plate_preview import render_plate


def box(size=(10, 20, 4), position=(10, 20, 2)):
    mesh = trimesh.creation.box(extents=size)
    mesh.apply_translation(position)
    return mesh


def obj(mesh=None, **kw):
    return {
        "id": 1,
        "name": "Body",
        "mesh": mesh if mesh is not None else box(),
        "plate": 1,
        "color": "#00873c",
        **kw,
    }


def test_measure_transform_volume_and_bed_section():
    measured = measure_mesh(box(), object_id=7, name="Body", z=2)
    assert measured["size_mm"] == [10, 20, 4]
    assert measured["from_xyz"] == [5, 10, 0]
    assert measured["to_xyz"] == [15, 30, 4]
    assert measured["parts"][0]["volume_mm3"] == 800
    assert measured["on_bed_mm2"] == 200
    island = measured["section"]["islands"][0]
    assert island["area_mm2"] == 200
    assert island["width_mm"] == 10
    assert island["length_mm"] == 20
    assert island["thickest_mm"] == pytest.approx(10, abs=0.1)
    assert island["holes"] == []
    assert measured["section"]["complete"] is True


def test_ring_section_preserves_hole_and_detects_wall_ligament():
    ring = trimesh.creation.annulus(r_min=4.5, r_max=5, height=3, sections=64)
    ring.apply_translation([10, 10, 1.5])
    measured = measure_mesh(ring, z=1, min_wall=0.8)
    islands = measured["section"]["islands"]
    assert len(islands) == 1
    assert len(islands[0]["holes"]) == 1
    assert islands[0]["holes"][0]["round_diameter_mm"] == pytest.approx(9, abs=0.02)
    assert measured["on_bed_mm2"] == pytest.approx(np.pi * (25 - 4.5**2), rel=0.005)
    assert measured["wall_check"]["smallest_boundary_gap_mm"] == pytest.approx(0.5, abs=0.002)
    assert len(measured["wall_check"]["below_threshold"]) >= 9


def test_non_circular_hole_has_no_round_diameter():
    # Four boxes form a rectangular tube with a known 8 by 18 mm opening.
    boxes = []
    for size, position in [
        ((1, 20, 3), (0.5, 10, 1.5)),
        ((1, 20, 3), (9.5, 10, 1.5)),
        ((8, 1, 3), (5, 0.5, 1.5)),
        ((8, 1, 3), (5, 19.5, 1.5)),
    ]:
        boxes.append(box(size, position))
    mesh = trimesh.util.concatenate(boxes)
    measured = measure_mesh(mesh, z=1)
    assert sum(i["area_mm2"] for i in measured["section"]["islands"]) == pytest.approx(56)
    hole = measured["section"]["islands"][0]["holes"][0]
    assert "round_diameter_mm" not in hole
    assert hole["length_mm"] == pytest.approx(18)
    assert hole["width_mm"] == pytest.approx(8)


def test_separate_islands_and_outside_section():
    mesh = trimesh.util.concatenate([box(), box(position=(50, 20, 2))])
    assert len(measure_mesh(mesh, z=2)["section"]["islands"]) == 2
    assert measure_mesh(mesh, z=10)["section"]["islands"] == []
    assert measure_mesh(box(position=(10, 20, 10)))["on_bed_mm2"] == 0


def test_open_mesh_reports_unverified_volume_and_incomplete_section():
    mesh = box()
    mesh.update_faces(np.arange(len(mesh.faces)) != 0)
    measured = measure_mesh(mesh, z=2)
    assert measured["parts"][0]["watertight"] is False
    assert measured["parts"][0]["volume_mm3"] is None
    assert measured["section"]["complete"] is False


def test_wall_scan_has_explicit_scope_and_rejects_bad_threshold():
    measured = measure_mesh(box(), min_wall=0.8)
    assert measured["wall_check"]["below_threshold"] == []
    assert "Unsampled walls" in measured["thin_walls"]
    for value in [-1, float("nan"), float("inf")]:
        with pytest.raises(ValueError):
            measure_mesh(box(), min_wall=value)


def test_risks_aggregate_by_plate_and_retain_object_identity():
    tall = box(size=(2, 2, 25), position=(255, 255, 12.5))
    floating = box(position=(20, 20, 7))
    reports = print_risks([obj(), obj(tall, id=2), obj(floating, plate=2, id=3)])
    assert len(reports) == 2
    assert reports[0]["objects"] == 2
    assert len(reports[0]["risks"]) >= 2
    assert all(r["id"] == 2 for r in reports[0]["risks"])
    assert "above the bed" in reports[1]["risks"][0]["risk"]
    assert print_risks([obj()])[0]["risks"] == "none found"


@pytest.mark.parametrize("view", ["iso", "top", "front", "side", "left", "right", "back", "bottom"])
def test_render_views_and_labels_as_png(view):
    raw = render_plate([obj(name="Корпус")], view=view)
    image = Image.open(io.BytesIO(raw))
    assert image.format == "PNG"
    assert image.size == (900, 900)
    assert len(image.getcolors(maxcolors=100000)) > 10


def test_zoom_changes_frame_without_repositioning_source():
    mesh = box()
    before = mesh.vertices.copy()
    a = render_plate([obj(mesh)], view="top", zoom=True, labels=False)
    b = render_plate([obj(mesh)], view="top", zoom=False, labels=False)
    assert a != b
    np.testing.assert_array_equal(mesh.vertices, before)
    with pytest.raises(ValueError):
        render_plate([obj()], view="perspective")
    with pytest.raises(ValueError):
        render_plate([])


def test_contact_heuristic_also_flags_a_short_part():
    short = box(size=(8, 8, 2), position=(10, 10, 1))
    risk = print_risks([obj(short)])[0]["risks"][0]
    assert "64.0 mm²" in risk["risk"]
    assert "heuristic" in risk["risk"]
    assert "Review" in risk["advice"]


def test_clipped_geometry_uses_the_plane_of_the_bed():
    part = box(size=(10, 10, 2), position=(24, 14, 0.9))
    assert measure_mesh(part)["on_bed_mm2"] == 100
    risks = print_risks([obj(part)])[0]["risks"]
    assert len(risks) == 1 and "below the bed" in risks[0]["risk"]


def test_depth_test_shows_upper_part_regardless_of_input_order():
    lower = obj(box(), color="#FF0000")
    upper = obj(box(position=(10, 20, 6)), color="#0000FF")
    for objects in ([lower, upper], [upper, lower]):
        png = render_plate(objects, view="top", labels=False)
        image = Image.open(io.BytesIO(png))
        red, _, blue = image.getpixel((450, 470))
        assert blue > 100 and red == 0
        # A zoomed-in bed should never obscure the title.
        assert len(image.crop((25, 16, 300, 75)).getcolors(maxcolors=65536)) > 1
