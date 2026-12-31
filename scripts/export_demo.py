"""Export public Pocket Control serviceability recordings for the static demo.

Run with the checkout Python environment. The recording directory contains
stock.json, jam.json, fixed.json and runtime/ from three actual assembly builds.
Only public sample meshes, prescribed motion, collision surfaces and selected
slice measurements leave the recording directory.
"""

from __future__ import annotations

import argparse
import ast
import base64
import hashlib
import json
import math
import re
import struct
import zipfile
from pathlib import Path

from bambu_loop.toolpaths import layer_paths

ROOT = Path(__file__).resolve().parents[1]
PARTS = {
    "case",
    "faceplate",
    "display",
    "knob",
    "indicator",
    "button one",
    "button two",
    "foot 1",
    "foot 2",
    "foot 3",
    "foot 4",
}
FLAGS = {"stock": (False, False), "jam": (True, False), "fixed": (True, True)}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_json(path):
    return json.loads(path.read_text())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def public_source(text, expected):
    """Verify the complete source against the public model with two flag changes."""
    tree = ast.parse(text)
    actual = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            name = getattr(node.targets[0], "id", None)
            if name in {"WIDE_KNOB", "SERVICE_PANEL"}:
                require(
                    isinstance(node.value, ast.Constant) and type(node.value.value) is bool,
                    f"Invalid public flag {name}",
                )
                actual[name] = node.value.value
                node.value = ast.Constant(value=False)
    require(actual == dict(zip(("WIDE_KNOB", "SERVICE_PANEL"), expected)), "Unexpected model flags")
    return ast.dump(tree)


def clean_stl(encoded):
    data = base64.b64decode(encoded, validate=True)
    require(len(data) >= 84, "Incomplete mesh")
    count = struct.unpack_from("<I", data, 80)[0]
    require(len(data) == 84 + 50 * count and count > 0, "Invalid mesh size")
    # The binary header is arbitrary metadata, so omit it from the public sample.
    return base64.b64encode(bytes(80) + data[80:]).decode("ascii")


def checked_matrix(matrix):
    require(isinstance(matrix, list) and len(matrix) == 16, "Invalid part matrix")
    require(
        all(isinstance(value, (int, float)) and math.isfinite(value) for value in matrix),
        "Nonfinite part placement",
    )
    # The sample uses translation only. Keep the world transform from the rebuild.
    require(
        matrix[:12] == [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0] and matrix[15] == 1,
        "Unexpected sample transform",
    )
    return matrix


def export(recording: Path, destination: Path):
    reference = public_source(
        (ROOT / "examples/pocket-control/model.py").read_text(), FLAGS["stock"]
    )
    reports, scenes = {}, {}
    for revision, flags in FLAGS.items():
        report = read_json(recording / (revision + ".json"))["current"]
        require(not report["stale"], f"Stale {revision} recording")
        require(report["assembly"]["title"] == "Pocket Control", "Unexpected sample title")
        require(report["check"]["kind"] == "discrete_geometry", "Unexpected check")
        require(report["check"]["stroke_mm"] == [0, 5.5], "Unexpected check range")
        require(report["check"]["samples"] == 111, "Unexpected sample count")
        locations = list((recording / "runtime").rglob(report["run"] + "/scene.json"))
        require(len(locations) == 1, f"Missing or ambiguous {revision} scene")
        scene_path = locations[0]
        require(digest(scene_path) == report["geometry_sha256"], "Scene hash mismatch")
        source = scene_path.parent / "source.py"
        require(digest(source) == report["inputs"]["model.py"], "Source hash mismatch")
        require(
            public_source(source.read_text(), flags) == reference,
            "Source differs from public model",
        )
        scene = read_json(scene_path)
        require(set(scene["meshes"]) == PARTS, "Unexpected sample meshes")
        require(len(scene["frames"]) == 111, "Unexpected scene sample count")
        for index, frame in enumerate(scene["frames"]):
            require(frame["stroke_mm"] == index / 20, "Unexpected lift sample")
            require(set(frame["parts"]) == PARTS, "Unexpected scene parts")
            for name, placement in frame["parts"].items():
                require(placement["mesh"] == name, "Unexpected part mesh")
                checked_matrix(placement["matrix"])
            if revision != "jam":
                require(not frame["hits"], "Unexpected collision in clean scene")
        reports[revision], scenes[revision] = report, scene

    stock, jam, fixed = (reports[key] for key in FLAGS)
    for key in ("loop.json", "faceplate.3mf"):
        require(
            digest(recording / "project" / key) == stock["inputs"][key],
            "Original input changed since recording",
        )
        require(
            len({report["inputs"][key] for report in reports.values()}) == 1,
            "Input profile or template changed",
        )
    for key in ("source_sha256", "profile_sha256", "layout_sha256"):
        require(
            len({report["plate"][key] for report in reports.values()}) == 1, f"Plate {key} changed"
        )
    require(stock["plate"]["changed_parts"] == [], "Initial template mismatch")
    require(jam["plate"]["changed_parts"] == [], "Retrofit must keep the original panel")
    require(fixed["plate"]["changed_parts"] == ["faceplate"], "Expected a new panel")
    require(jam["slice"] is None and jam["status"] == "collision", "Jam must block slicing")
    require(bool(jam["collisions"]), "No geometric problem in jam recording")
    for report in (stock, fixed):
        require(
            report["status"] == "checked" and not report["collisions"], "Unexpected clean revision"
        )
        require(report["slice"] and not report["slice"]["stale"], "Missing fresh slice")
    require(
        stock["slice"]["config_sha256"] == fixed["slice"]["config_sha256"],
        "Effective slice settings changed",
    )

    meshes, deduplicated = {}, {}

    def part(revision, name):
        scene = scenes[revision]
        placement = scene["frames"][0]["parts"][name]
        encoded = clean_stl(scene["meshes"][placement["mesh"]]["stl"])
        key = deduplicated.get(encoded)
        if key is None:
            key = name if revision == "stock" else name + "-" + revision
            deduplicated[encoded] = key
            meshes[key] = encoded
        return {
            "mesh": key,
            "matrix": checked_matrix(placement["matrix"]),
            "color": reports[revision]["assembly"]["colors"][name],
        }

    parts = {name: part("stock", name) for name in sorted(PARTS)}
    replacements = {}
    for revision in ("jam", "fixed"):
        replacement = {name: part(revision, name) for name in sorted(PARTS)}
        replacements[revision] = {
            name: value for name, value in replacement.items() if value != parts[name]
        }
        allowed = {"knob"} if revision == "jam" else {"knob", "faceplate"}
        require(set(replacements[revision]) == allowed, "Unexpected changed geometry")

    contacts = []
    for frame in scenes["jam"]["frames"]:
        for hit in frame["hits"]:
            require(set(hit["pair"]) == {"faceplate", "knob"}, "Unexpected collision pair")
        contacts.append(sum(hit["volume_mm3"] for hit in frame["hits"]))
    peak = max(range(len(contacts)), key=contacts.__getitem__)
    require(contacts[0] == contacts[-1] == 0 and contacts[peak] > 0, "Expected a mid-lift jam")
    require(
        replacements["jam"]["knob"] == replacements["fixed"]["knob"],
        "The panel redesign must keep the replacement knob",
    )
    triangles = b"".join(
        base64.b64decode(hit["triangles_f32"], validate=True)
        for hit in scenes["jam"]["frames"][peak]["hits"]
    )
    require(len(triangles) > 0 and len(triangles) % 36 == 0, "Invalid collision mesh")
    lift = [
        [frame["stroke_mm"], frame["parts"]["faceplate"]["matrix"]]
        for frame in scenes["stock"]["frames"]
    ]
    for scene in scenes.values():
        require(
            [
                [frame["stroke_mm"], frame["parts"]["faceplate"]["matrix"]]
                for frame in scene["frames"]
            ]
            == lift,
            "Movement changed between revisions",
        )

    data = {
        "meshes": meshes,
        "parts": parts,
        "replacements": replacements,
        "lift": lift,
        "contacts": contacts,
        "contactMesh": {
            "index": peak,
            "triangles_f32": base64.b64encode(triangles).decode("ascii"),
        },
        "pathLayer": 2,
    }
    for revision in ("stock", "fixed"):
        report = reports[revision]
        sliced = report["slice"]
        gcode = Path(sliced["gcode"]).read_bytes()
        with zipfile.ZipFile(sliced["archive"]) as archive:
            require(
                archive.read("Metadata/plate_1.gcode") == gcode, "Slice archive and paths differ"
            )
            require(
                hashlib.sha256(archive.read("Metadata/project_settings.config")).hexdigest()
                == report["plate"]["profile_sha256"],
                "Embedded slice profile changed",
            )
        _, start, rest = gcode.partition(b"; CONFIG_BLOCK_START")
        config, end, _ = rest.partition(b"; CONFIG_BLOCK_END")
        require(
            start and end and hashlib.sha256(config).hexdigest() == sliced["config_sha256"],
            "G-code settings changed after slicing",
        )
        segments, ordinal, height, count = layer_paths(gcode.decode(), layer=2)
        require(ordinal == 2 and count == int(sliced["layers"]), "Layer metadata mismatch")
        require(segments and count == 12 and math.isclose(height, 0.4), "Unexpected layer data")
        duration = re.fullmatch(r"(?:(\d+)h )?(?:(\d+)m )?(\d+)s", sliced["estimated_time"])
        require(duration is not None, "Unsupported print duration")
        hours, minutes, seconds = (int(value or 0) for value in duration.groups())
        data[revision] = {
            "seconds": hours * 3600 + minutes * 60 + seconds,
            "grams": float(sliced["grams"]),
            "layers": count,
            "overlaps": len(report["collisions"]),
            "volume": report["cad_volumes_mm3"]["faceplate"],
            "paths": [
                [round(coordinate - 128, 5) for coordinate in (*segment.start, *segment.end)]
                for segment in segments
            ],
        }
    serialized = json.dumps(data, separators=(",", ":"), allow_nan=False) + "\n"
    require(
        all(
            marker not in serialized for marker in ("/Users/", "/private/", "@", "token", "printer")
        ),
        "Private metadata in public data",
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(serialized)
    print(
        f"Exported {len(parts)} parts, {len(meshes)} meshes and {len(lift)} motion samples ({len(serialized):,} bytes)"
    )
    print(
        f"Interference starts at {lift[next(i for i, v in enumerate(contacts) if v)][0]} mm, "
        f"peaks at {contacts[peak]:.4f} mm3 at {lift[peak][0]} mm"
    )
    print(
        f"Slice {data['stock']['seconds']} s -> {data['fixed']['seconds']} s, "
        f"{data['stock']['grams']} g -> {data['fixed']['grams']} g"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recording", type=Path)
    parser.add_argument("--output", type=Path, default=ROOT / "demo/pocket.json")
    args = parser.parse_args()
    export(args.recording.resolve(), args.output)
