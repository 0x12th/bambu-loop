"""Synthetic solids verify source transforms, sampled collisions and end measurements."""

import json

import numpy as np
import pytest
from manifold3d import Manifold

from bambu_loop import play_geometry
from bambu_loop.play_geometry import _collisions, _Placed, _rotation, build

DESIGN = """from pathlib import Path
import numpy as np
import trimesh as tr
from manifold3d import Manifold as M
class Shape:
 def __init__(self,m): self.m=m
def base(): return Shape(M.cube((1,1,1)))
def sample():
 left=M.cylinder(1,8.16/2,8.16/2,48).rotate((0,90,0)).translate((-5,0,5))
 right=M.cylinder(1,4,4,48).rotate((0,90,0)).translate((4,0,5))
 bridge=M.cube((8.2,2,2)).translate((-4.1,-1,4))
 return Shape(left+right+bridge)
def mesh(solid):
 m=solid.to_mesh64()
 return tr.Trimesh(m.vert_properties[:,:3],m.tri_verts,process=False)
pieces={'base':base(),'key':base(),'pin':sample()}
"""
ASSEMBLY = """from design import *
from functools import lru_cache
@lru_cache(None)
def part(n):
 f=tr.load('stl/'+n+'.stl')
 return M(__import__('manifold3d').Mesh64(vert_properties=np.ascontiguousarray(f.vertices),tri_verts=np.array(f.faces,dtype=np.uint64)))
def assembly(s):
 return {'base':part('base'), 'key':part('key').rotate((0,180,0)).translate((1,0,7.5-s))}
"""


def test_transform_matches_manifold_rotation():
    original = Manifold.cube((1, 2, 3))
    placed = _Placed("block", original).translate((4, 5, 6)).rotate((13, 27, -31))
    placed = placed.translate((-2, 0, 3))
    mesh = original.to_mesh64()
    v = np.asarray(mesh.vert_properties[:, :3])
    transformed = v @ placed.matrix[:3, :3].T + placed.matrix[:3, 3]
    actual = np.asarray(placed.solid.bounding_box()).reshape(2, 3)
    assert np.allclose([transformed.min(axis=0), transformed.max(axis=0)], actual)
    assert np.allclose(np.linalg.det(_rotation((13, 27, -31))[:3, :3]), 1)


def test_collision_volume_and_explicit_exclusion():
    a = Manifold.cube((1, 2, 3))
    b = a.translate((0.5, 0, 0))
    hits, exclusions = _collisions({"base": a, "key": b})
    assert len(hits) == 1 and not exclusions
    assert hits[0]["volume_mm3"] == pytest.approx(3)
    hits, exclusions = _collisions({"play": a, "tip": b})
    assert not hits and exclusions[0]["volume_mm3"] == pytest.approx(3)
    assert _collisions({"base": a, "key": a.translate((1, 0, 0))}) == ([], [])


def test_rebuild_uses_edited_source_and_does_not_move_other_end(tmp_path, monkeypatch):
    (tmp_path / "design.py").write_text(DESIGN)
    (tmp_path / "test.py").write_text(ASSEMBLY)
    monkeypatch.chdir(tmp_path)
    before = build(tmp_path)
    assert len(before["frames"]) == 111
    assert before["diameters_mm"] == pytest.approx({"left": 8.16, "right": 8})
    assert before["collisions"] == []
    assert before["frames"][-1]["parts"]["key"]["matrix"][14] == 2
    (tmp_path / "design.py").write_text(DESIGN.replace("8.16/2", "8.18/2"))
    (tmp_path / "test.py").write_text(ASSEMBLY.replace("7.5-s", "7.0-s"))
    after = build(tmp_path)
    assert after["diameters_mm"] == pytest.approx({"left": 8.18, "right": 8})
    assert after["frames"][-1]["parts"]["key"]["matrix"][14] == 1.5
    assert after["collisions"][0]["pair"] == ["base", "key"]
    assert after["collisions"][0]["first_mm"] == 5.05
    assert after["collisions"][0]["max_mm3"] == pytest.approx(0.5)
    assert after["collisions"][0]["onset_bracket_mm"] == [5, 5.05]
    assert after["sources"]["key"].startswith("design.py:")
    assert after["check"]["kind"] == "discrete_geometry"
    # The worker result is JSON-safe. Mesh bytes stay in the local build folder.
    json.dumps(after, allow_nan=False)
    assert set(p.name for p in (tmp_path / "stl").iterdir()) == {"pin.stl", "base.stl", "key.stl"}


def test_build_requires_copied_working_directory(tmp_path):
    with pytest.raises(ValueError, match="copied source directory"):
        build(tmp_path)


@pytest.mark.parametrize("changed_on_call", [1, 2])
def test_part_geometry_must_match_exported_stl(tmp_path, monkeypatch, changed_on_call):
    (tmp_path / "design.py").write_text(DESIGN)
    changed_part = f"""original_part = part
calls = {{}}
def part(n):
 solid = original_part(n)
 calls[n] = calls.get(n, 0) + 1
 if n == 'key' and calls[n] >= {changed_on_call}:
  return solid - M.cube((0.2,0.2,2)).translate((0.4,0.4,-0.5))
 return solid
"""
    (tmp_path / "test.py").write_text(
        ASSEMBLY.replace("def assembly(s):", changed_part + "def assembly(s):")
    )
    monkeypatch.chdir(tmp_path)
    # The hole changes collision geometry while retaining every bounding-box extent.
    with pytest.raises(ValueError, match="Assembly geometry differs from exported STL for key"):
        build(tmp_path)


def test_immutable_part_geometry_is_checked_once(tmp_path, monkeypatch):
    (tmp_path / "design.py").write_text(DESIGN)
    (tmp_path / "test.py").write_text(ASSEMBLY)
    monkeypatch.chdir(tmp_path)
    checked = []
    check = play_geometry._check_part_geometry

    def record_check(name, solid, reference):
        checked.append(name)
        check(name, solid, reference)

    monkeypatch.setattr(play_geometry, "_check_part_geometry", record_check)
    result = build(tmp_path)
    assert len(result["frames"]) == 111
    assert checked == ["base", "key"]


def test_source_auxiliary_solid_is_shared_and_rechecked(tmp_path, monkeypatch):
    (tmp_path / "design.py").write_text(DESIGN)
    code = ASSEMBLY.replace(
        "return {'base'", "p={'play':M.cube((1,1,2+s)).translate((10,0,s))}\n p.update({'base'"
    ).replace("7.5-s))}", "7.5-s))})\n return p")
    (tmp_path / "test.py").write_text(code)
    monkeypatch.chdir(tmp_path)
    result = build(tmp_path)
    assert result["frames"][-1]["parts"]["play"]["mesh"] == "aux-play"
    matrix = result["frames"][-1]["parts"]["play"]["matrix"]
    assert matrix[10] == pytest.approx(7.5 / 2)
    assert matrix[14] == pytest.approx(5.5)
    assert len(list((tmp_path / "stl").glob("aux-play*"))) == 1
