"""Create the original Pocket Control reference using installed Bambu presets.

Run with a Python environment containing CadQuery. Output contains generated
geometry and local system presets and should stay outside the Git checkout.
"""

import argparse
import json
import os
import runpy
import shutil
import struct
import subprocess
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    root = args.destination.expanduser().resolve()
    if root.exists():
        parser.error("Choose a new destination directory")
    root.mkdir(parents=True)
    (root / ".gitignore").write_text(".prepare/\n*.3mf\n")
    here = Path(__file__).resolve().parent
    # Keep only original source and declarative display settings beside the plate.
    shutil.copyfile(here / "model.py", root / "model.py")
    shutil.copyfile(here / "loop.example.json", root / "loop.json")
    import cadquery as cq

    shape = dict(runpy.run_path(str(root / "model.py"))["assembly"]())["faceplate"]
    b = shape.BoundingBox()
    shape = shape.translate((-(b.xmin + b.xmax) / 2, -(b.ymin + b.ymax) / 2, -b.zmin))
    prep = root / ".prepare"
    prep.mkdir()
    cq.exporters.export(shape, str(prep / "faceplate.stl"), tolerance=0.035, angularTolerance=0.12)
    data = (prep / "faceplate.stl").read_bytes()
    (count,) = struct.unpack_from("<I", data, 80)
    vertices = {}
    faces = []
    for i in range(count):
        xyz = struct.unpack_from("<9f", data, 96 + i * 50)
        tri = []
        for j in range(0, 9, 3):
            v = xyz[j : j + 3]
            if v not in vertices:
                vertices[v] = len(vertices)
            tri.append(vertices[v])
        faces.append(tri)
    ns = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
    ET.register_namespace("", ns)

    def node(parent, name, **attrs):
        return ET.SubElement(parent, "{" + ns + "}" + name, attrs)

    model = ET.Element("{" + ns + "}model", unit="millimeter")
    obj = node(node(model, "resources"), "object", id="1", type="model")
    mesh = node(obj, "mesh")
    vs = node(mesh, "vertices")
    for v in vertices:
        node(vs, "vertex", **dict(zip(("x", "y", "z"), map(str, v))))
    ts = node(mesh, "triangles")
    for tri in faces:
        node(ts, "triangle", **dict(zip(("v1", "v2", "v3"), map(str, tri))))
    node(node(model, "build"), "item", objectid="1", transform="1 0 0 0 1 0 0 0 1 128 128 0")
    with zipfile.ZipFile(prep / "geometry.3mf", "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("3D/3dmodel.model", ET.tostring(model, encoding="utf-8", xml_declaration=True))
        z.writestr(
            "[Content_Types].xml",
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>',
        )
        z.writestr(
            "_rels/.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>',
        )
    app = Path("/Applications/BambuStudio.app/Contents")
    profiles = app / "Resources/profiles/BBL"
    index = {}
    for path in profiles.rglob("*.json"):
        preset = json.loads(path.read_text())
        if "name" in preset:
            index[preset["name"]] = preset

    def resolve(name, chain=()):
        if name in chain:
            raise ValueError("Preset inheritance cycle")
        preset = index[name]
        result = resolve(preset["inherits"], chain + (name,)) if preset.get("inherits") else {}
        for child in preset.get("include", []):
            result.update(resolve(child, chain + (name,)))
        result.update(preset)
        for key in ("inherits", "include"):
            result.pop(key, None)
        return result

    for kind, name in {
        "machine": "Bambu Lab A1 0.4 nozzle",
        "process": "0.20mm Standard @BBL A1",
        "filament": "Generic PLA @BBL A1",
    }.items():
        preset = resolve(name)
        if kind == "process":
            preset["curr_bed_type"] = "Textured PEI Plate"
        (prep / (kind + ".json")).write_text(json.dumps(preset))
    for folder in ("home", "tmp", "bambu-data"):
        (prep / folder).mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("BAMBU_", "UBMCP_"))}
    env.update(
        HOME=str(prep / "home"),
        TMPDIR=str(prep / "tmp") + "/",
        BAMBU_STUDIO_DATA=str(prep / "bambu-data"),
        XDG_CONFIG_HOME=str(prep / "home/.config"),
    )
    command = [
        "/usr/bin/sandbox-exec",
        "-p",
        "(version 1)(allow default)(deny network*)",
        str(app / "MacOS/BambuStudio"),
        "--datadir",
        str(prep / "bambu-data"),
        "--load-settings",
        str(prep / "machine.json") + ";" + str(prep / "process.json"),
        "--load-filaments",
        str(prep / "filament.json"),
        "--orient",
        "0",
        "--arrange",
        "0",
        "--ensure-on-bed",
        "--outputdir",
        str(root),
        "--export-3mf",
        "faceplate.3mf",
        str(prep / "geometry.3mf"),
    ]
    result = subprocess.run(command, cwd=root, env=env, capture_output=True, timeout=180)
    (prep / "studio.log").write_bytes(result.stdout + result.stderr)
    if result.returncode or not (root / "faceplate.3mf").exists():
        raise RuntimeError(
            "Bambu Studio export failed. Check .prepare/studio.log in the destination."
        )
    print(root)
    print(
        "Prepared with installed Bambu Studio system presets for A1, a 0.4 mm nozzle, 0.20 mm Standard, Generic PLA and Textured PEI."
    )


if __name__ == "__main__":
    main()
