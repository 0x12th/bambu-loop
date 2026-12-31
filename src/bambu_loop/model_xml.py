"""Common geometry primitives for reading 3MF and checking replacement plates."""

import xml.etree.ElementTree as ET

import numpy as np
import trimesh

CORE = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
PRODUCTION = "http://schemas.microsoft.com/3dmanufacturing/production/2015/06"


def tag(name: str) -> str:
    return f"{{{CORE}}}{name}"


def metadata(element: ET.Element) -> dict[str, str]:
    return {
        e.attrib["key"]: e.get("value", "")
        for e in element.findall("metadata")
        if "key" in e.attrib
    }


def triangle_mesh(element: ET.Element) -> trimesh.Trimesh:
    vertices = element.find(tag("vertices"))
    triangles = element.find(tag("triangles"))
    if vertices is None or triangles is None:
        raise ValueError("Missing mesh vertices or triangles")
    vv = [[float(v.attrib[k]) for k in ("x", "y", "z")] for v in vertices]
    ff = [[int(v.attrib[k]) for k in ("v1", "v2", "v3")] for v in triangles]
    if not vv or not ff:
        raise ValueError("Empty mesh")
    if not np.isfinite(vv).all() or np.min(ff) < 0 or np.max(ff) >= len(vv):
        raise ValueError("Invalid 3MF coordinates or triangle indices")
    return trimesh.Trimesh(vertices=vv, faces=ff, process=False)
