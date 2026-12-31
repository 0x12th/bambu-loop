"""Original pocket control enclosure for the Bambu Loop public demo.

All lengths are millimetres. Designed for demonstrating source-backed edits.
The display and controls are geometric envelopes for this digital example.
"""

import cadquery as cq


def rounded_box(width, depth, height, radius, z=0):
    return (
        cq.Workplane("XY")
        .box(width, depth, height, centered=(True, True, False))
        .edges("|Z")
        .fillet(radius)
        .translate((0, 0, z))
    )


def assembly():
    body = rounded_box(62, 42, 12, 4)
    cavity = rounded_box(57, 37, 11, 2.5, 2)
    body = body.cut(cavity)
    plate = rounded_box(64, 44, 2.4, 4.5, 12.5).edges(">Z").chamfer(0.35)
    # Windows leave space around the separate electronic envelopes.
    display_hole = rounded_box(24, 11, 5, 1.6, 11).translate((-12, 6, 0))
    plate = plate.cut(display_hole)
    plate = plate.cut(cq.Workplane("XY").center(17, 0).circle(8.7).extrude(6).translate((0, 0, 11)))
    for x in (-17, -8):
        plate = plate.cut(
            cq.Workplane("XY").center(x, -6.5).circle(2.6).extrude(6).translate((0, 0, 11))
        )
    for y in (11, 14, 17):
        plate = plate.cut(
            cq.Workplane("XY").center(16, y).slot2D(15, 1.2).extrude(6).translate((0, 0, 11))
        )
    display = rounded_box(22.8, 9.8, 0.8, 1.1, 12.8).translate((-12, 6, 0))
    knob = (
        cq.Workplane("XY")
        .center(17, 0)
        .circle(7.5)
        .extrude(4.5)
        .edges(">Z")
        .fillet(0.7)
        .translate((0, 0, 13))
    )
    # A thin indicator sits above the knob without a volume intersection.
    pointer = rounded_box(1.0, 4, 0.25, 0.3, 17.6).translate((17, 2.7, 0))
    buttons = [
        cq.Workplane("XY")
        .center(x, -6.5)
        .circle(2.2)
        .extrude(2.8)
        .edges(">Z")
        .fillet(0.4)
        .translate((0, 0, 13))
        for x in (-17, -8)
    ]
    feet = [
        rounded_box(8, 6, 1.5, 1.7, -1.6).translate((x, y, 0))
        for x, y in ((-21, -13), (21, -13), (-21, 13), (21, 13))
    ]
    return [
        ("case", body.val()),
        ("faceplate", plate.val()),
        ("display", display.val()),
        ("knob", knob.val()),
        ("indicator", pointer.val()),
        ("button one", buttons[0].val()),
        ("button two", buttons[1].val()),
        *[("foot " + str(i + 1), f.val()) for i, f in enumerate(feet)],
    ]
