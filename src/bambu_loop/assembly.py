"""One trusted CadQuery assembly, one selected solid, one calibrated print plate."""

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import manifold3d as mf
import numpy as np
import trimesh

from .fit_plate import _validate_mesh, prepare_single
from .play import IterationTools
from .play_geometry import THRESHOLD_MM3, _collisions, _matrix_list, _mesh_metadata, _summary
from .play_state import PlayState, digest, write_json
from .slicing import SliceTools
from .workspace import Workspace


class AssemblyState(PlayState):
    source_prefix = ""
    plate_names = ("Plate",)
    rebuild_command = "rebuild_assembly"

    def source(self, name):
        if Path(name).is_absolute():
            raise ValueError(f"Expected a relative workspace path: {name}")
        path = self.workspace / name
        if not path.is_relative_to(self.workspace) or path.resolve() != path or not path.is_file():
            raise ValueError(f"Expected a regular workspace file: {name}")
        return path

    def config(self):
        config = json.loads(self.source("loop.json").read_bytes())
        if not isinstance(config, dict) or not all(
            isinstance(config.get(field), str) and config[field].strip()
            for field in ("part", "source", "template", "factory", "title")
        ):
            raise ValueError("Missing assembly fields in loop.json")
        if not config["source"].endswith(".py") or not config["template"].endswith(".3mf"):
            raise ValueError("Expected a Python source and a Bambu project")
        labels = config.get("labels", {})
        if not isinstance(labels, dict) or not all(isinstance(v, str) for v in labels.values()):
            raise ValueError("Invalid labels")
        colors = config.get("colors", {})
        if not isinstance(colors, dict) or not all(
            isinstance(v, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", v) for v in colors.values()
        ):
            raise ValueError("Expected display colors keyed by part ID in #RRGGBB format")
        travel = config.get("lift_mm")
        if (
            type(travel) not in (int, float)
            or not 0 < travel <= 50
            or abs(travel * 20 - round(travel * 20)) > 1e-8
        ):
            raise ValueError("Specify a vertical lift of 0.05 to 50 mm in 0.05 mm steps")
        return config

    def hashes(self):
        config = self.config()
        return {
            k: digest(self.source(k)) for k in ("loop.json", config["source"], config["template"])
        }


def _generate(directory):
    python = os.environ.get("BAMBU_LOOP_CAD_PYTHON", sys.executable)
    env = {k: os.environ[k] for k in ("HOME", "LANG", "TMPDIR", "PATH") if k in os.environ}
    log = directory / "geometry.log"
    with log.open("wb") as stream:
        result = subprocess.run(
            [python, "-IB", str(Path(__file__).with_name("cad_worker.py"))],
            cwd=directory,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=stream,
            stderr=subprocess.STDOUT,
            timeout=180,
        )
    if result.returncode:
        raise RuntimeError(f"CadQuery failed. Check BAMBU_LOOP_CAD_PYTHON and {log}")
    return json.loads((directory / "solids.json").read_bytes())


def _geometry(directory, config, data):
    moving = config["part"]
    if moving not in data["parts"] or len(data["parts"]) < 2:
        raise ValueError("Expected a named assembly including the target part")
    meshes, dimensions, solids, placement, sources = {}, {}, {}, {}, {}
    for name, info in data["parts"].items():
        mesh = trimesh.load(directory / "stl" / f"{name}.stl", force="mesh")
        _validate_mesh(mesh)
        meshes[name] = _mesh_metadata(mesh)
        dimensions[name] = mesh.extents.tolist()
        origin = info["origin"]
        matrix = np.eye(4)
        matrix[:3, 3] = origin
        placement[name] = {"mesh": name, "matrix": _matrix_list(matrix)}
        solid = mf.Manifold(
            mf.Mesh64(
                vert_properties=np.array(mesh.vertices, dtype=np.float64),
                tri_verts=np.array(mesh.faces, dtype=np.uint64),
            )
        ).translate(origin)
        if solid.status() != mf.Error.NoError or solid.is_empty():
            raise ValueError(f"Invalid solid for collision checks: {name}")
        solids[name] = solid
        sources[name] = f"{config['source']}:{data['line']}"

    # Pairs of stationary solids have exactly the same intersection in every frame.
    static = {k: v for k, v in solids.items() if k != moving}
    fixed_hits, _ = _collisions(static, exclude=None)
    frames = []
    for i in range(round(config["lift_mm"] * 20) + 1):
        lift = i / 20
        transform = placement[moving]["matrix"].copy()
        transform[14] += lift
        moved = solids[moving].translate((0, 0, lift))
        hits, _ = _collisions({**static, moving: moved}, exclude=None, moving=moving)
        frames.append(
            dict(
                stroke_mm=lift,
                hits=fixed_hits + hits,
                parts={**placement, moving: dict(mesh=moving, matrix=transform)},
            )
        )
    return dict(
        assembly=dict(
            title=config["title"],
            part=moving,
            labels=config.get("labels", {}),
            colors=config.get("colors", {}),
        ),
        meshes=meshes,
        sources=sources,
        dimensions_mm=dimensions,
        frames=frames,
        cad_volumes_mm3={k: v["volume_mm3"] for k, v in data["parts"].items()},
        collisions=_summary(frames),
        check=dict(
            kind="discrete_geometry",
            axis="+Z",
            moving_part=moving,
            stroke_mm=[0, config["lift_mm"]],
            samples=len(frames),
            step_mm=0.05,
            threshold_mm3=THRESHOLD_MM3,
            excluded_pairs=[],
        ),
    )


class AssemblyTools(IterationTools):
    def __init__(self, workspace: Workspace):
        self.state = AssemblyState(workspace.source, workspace.output / "assembly")
        self.slicer = SliceTools(workspace)

    def assembly_status(self) -> dict:
        """Read the current 3D click, its source file, and the assembly comparison.
        Use active_selection only for 'here'. In the assembly, local_mm is relative
        to the centre of the bottom of the part's bounding box. world_mm includes
        the lift in +Z. Only current.assembly.part has a configured print plate.
        """
        return self._status()

    def rebuild_assembly(self) -> dict:
        """Rebuild the trusted CadQuery factory from loop.json, scan vertical lift,
        refresh the scene, and slice the original layout if checks pass.
        Build the unedited reference first. Results are geometric checks only.
        """
        return self._rebuild()

    def _build(self, baseline):
        started = time.monotonic()
        state = self.state
        config = state.config()
        inputs = state.hashes()
        directory = Path(tempfile.mkdtemp(prefix="run-", dir=state.root))
        for name, target in (("loop.json", "loop.json"), (config["source"], "source.py")):
            path = directory / target
            path.write_bytes(state.source(name).read_bytes())
            if digest(path) != inputs[name]:
                raise ValueError("Source changed during snapshot")
        if json.loads((directory / "loop.json").read_bytes()) != config:
            raise ValueError("Configuration changed during snapshot")
        if baseline and any(
            inputs[k] != baseline["inputs"].get(k) for k in ("loop.json", config["template"])
        ):
            raise ValueError("Use a new workspace for a different plate or assembly definition")
        geometry = _geometry(directory, config, _generate(directory))
        plate = prepare_single(
            state.source(config["template"]),
            directory / "stl",
            directory / "Plate.3mf",
            config["part"],
        )
        if inputs[config["template"]] != plate["source_sha256"]:
            raise ValueError("Template changed during build")
        if not baseline and plate["changed_parts"]:
            raise ValueError("The initial solid must match the template. Rebuild before editing.")
        report, _ = self._primary_plate(directory, inputs, geometry, plate, baseline)
        report["seconds"] = round(time.monotonic() - started, 3)
        write_json(directory / "report.json", report)
        return report
