"""Original pocket control enclosure for the Bambu Loop public demo.

All lengths are millimetres. Designed for demonstrating source-backed edits.
The display and controls are geometric envelopes for this digital example.
"""

from math import cos, radians, sin

import cadquery as cq

# Rebuild in order: stock (False, False), retrofit (True, False), service (True, True).
WIDE_KNOB = False
SERVICE_PANEL = False
RIM_RADIUS = 11.0
RADIAL_CLEARANCE = 0.6


def rounded_box(width, depth, height, radius, z=0):
    return (
        cq.Workplane("XY")
        .box(width, depth, height, centered=(True, True, False))
        .edges("|Z")
        .fillet(radius)
        .translate((0, 0, z))
    )


def cut_vents(plate):
    if not SERVICE_PANEL:
        for y in (11, 14, 17):
            plate = plate.cut(
                cq.Workplane("XY").center(16, y).slot2D(15, 1.2).extrude(6).translate((0, 0, 11))
            )
        return plate
    # Keep a solid web around the opening and reuse the space below the dial.
    for angle in range(54, 127, 12):
        x = 17 + 15.5 * cos(radians(angle))
        y = 15.5 * sin(radians(angle))
        for side in (-1, 1):
            vent = cq.Workplane("XY").center(x, side * y).slot2D(4.8, 1.35, side * angle)
            plate = plate.cut(vent.extrude(6).translate((0, 0, 11)))
    return plate


def wide_knob():
    # The grip overhangs its hub. The panel sits 1 mm below the grip at rest.
    hub = cq.Workplane("XY").circle(7.5).extrude(3)
    rim = cq.Workplane("XY").circle(RIM_RADIUS).extrude(1.6).edges(">Z").fillet(0.25)
    grooves = cq.Workplane("XY").polarArray(11.25, 0, 360, 24).circle(0.8).extrude(2)
    return hub.union(rim.cut(grooves).translate((0, 0, 2.9))).translate((17, 0, 13))


def assembly():
    body = rounded_box(62, 42, 12, 4)
    cavity = rounded_box(57, 37, 11, 2.5, 2)
    body = body.cut(cavity)
    plate = rounded_box(64, 44, 2.4, 4.5, 12.5).edges(">Z").chamfer(0.35)
    # Windows leave space around the separate electronic envelopes.
    display_hole = rounded_box(24, 11, 5, 1.6, 11).translate((-12, 6, 0))
    plate = plate.cut(display_hole)
    radius = RIM_RADIUS + RADIAL_CLEARANCE if SERVICE_PANEL else 8.7
    plate = plate.cut(
        cq.Workplane("XY").center(17, 0).circle(radius).extrude(6).translate((0, 0, 11))
    )
    for x in (-17, -8):
        plate = plate.cut(
            cq.Workplane("XY").center(x, -6.5).circle(2.6).extrude(6).translate((0, 0, 11))
        )
    plate = cut_vents(plate)
    display = rounded_box(22.8, 9.8, 0.8, 1.1, 12.8).translate((-12, 6, 0))
    knob = (
        wide_knob()
        if WIDE_KNOB
        else (
            cq.Workplane("XY")
            .center(17, 0)
            .circle(7.5)
            .extrude(4.5)
            .edges(">Z")
            .fillet(0.7)
            .translate((0, 0, 13))
        )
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
