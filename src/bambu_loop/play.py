"""One trusted v12b source snapshot, assembly check and original-layout slicing."""

import base64
import fcntl
import json
import os
import subprocess
import sys
import tempfile
import time
import zipfile
from hashlib import sha256
from pathlib import Path

import numpy as np

from .fit_plate import NAMES, prepare_fit, prepare_stand
from .play_state import FIT, STAND, PlayState, digest, write_json
from .slicing import SliceTools
from .workspace import Workspace


def _generate(directory: Path) -> dict:
    # Never import project code into the MCP process. Only these two trusted files
    # are copied; use an isolated interpreter without inherited credentials.
    env = {k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR", "LANG") if k in os.environ}
    log = directory / "geometry.log"
    with log.open("wb") as stream:
        result = subprocess.run(
            [sys.executable, "-I", "-B", "-m", "bambu_loop.play_geometry"],
            cwd=directory,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=stream,
            stderr=subprocess.STDOUT,
            timeout=90,
        )
    if result.returncode:
        raise RuntimeError(f"Geometry generation failed. See {log}")
    return json.loads((directory / "geometry.json").read_bytes())


def _scene(directory: Path, geometry: dict, plate: dict) -> Path:
    meshes = {}
    for name in geometry["meshes"]:
        data = (directory / "stl" / f"{name}.stl").read_bytes()
        meshes[name] = {
            "sha256": sha256(data).hexdigest(),
            "stl": base64.b64encode(data).decode("ascii"),
        }
    fit = {}
    for name, vector in plate["translations_mm"].items():
        matrix = np.eye(4)
        matrix[:3, 3] = vector
        fit[name] = {"mesh": name, "matrix": matrix.flatten(order="F").tolist()}
    path = directory / "scene.json"
    write_json(path, {"meshes": meshes, "frames": geometry.pop("frames"), "fit": {"parts": fit}})
    return path


def verify_objects(objects: list, plate: dict, meshes: dict | None):
    """Studio can return success for a dropped mesh. Check its actual import."""
    expected = plate.get("instances") or [
        {"name": label, "mesh": mesh, "translation_mm": plate["translations_mm"][mesh]}
        for label, mesh in NAMES.items()
    ]
    remaining = list(objects)
    if len(remaining) != len(expected):
        raise ValueError("Sliced object count differs from the original layout")
    for instance in expected:
        name = instance["mesh"]
        bounds = instance["original_bounds_mm"] if meshes is None else meshes[name]["bounds_mm"]
        faces = instance["original_triangles"] if meshes is None else meshes[name]["triangles"]
        lo, hi = np.array(bounds) + instance["translation_mm"]
        # Two identical bearings on Stand have different placements. Match each once,
        # independently of the object order returned by Bambu Studio.
        for index, obj in enumerate(remaining):
            if obj["name"] != instance["name"] or obj["triangle_count"] != faces:
                continue
            measured = [obj["bbox"][k] for k in ("x", "y", "z", "width", "depth", "height")]
            if np.allclose(measured, np.r_[lo, hi - lo], atol=1e-4, rtol=0):
                remaining.pop(index)
                break
        else:
            raise ValueError(f"Sliced mesh or placement differs for {name}")


def _slice(slicer: SliceTools, plate: dict, meshes: dict | None, baseline: dict | None):
    result = slicer.slice_exact_3mf(plate["path"])
    if result["source_sha256"] != plate["sha256"]:
        raise ValueError("Plate changed before slicing")
    if len(result["plates"]) != 1 or not result["sliced_archive"]:
        raise ValueError("Expected one plate and a sliced archive")
    metrics = result["plates"][0]
    if not all(metrics.values()):
        raise ValueError("Missing G-code metrics")
    gcode = Path(metrics["gcode"])
    metadata = json.loads(gcode.with_name("result.json").read_bytes())
    (sliced,) = metadata["sliced_plates"]
    verify_objects(sliced["objects"], plate, meshes)
    data = gcode.read_bytes()
    with zipfile.ZipFile(result["sliced_archive"]) as archive:
        if archive.testzip() or archive.read("Metadata/plate_1.gcode") != data:
            raise ValueError("Sliced archive and G-code differ")
        profile = archive.read("Metadata/project_settings.config")
        if sha256(profile).hexdigest() != plate["profile_sha256"]:
            raise ValueError("Studio changed the embedded print profile")
    _, start, rest = data.partition(b"; CONFIG_BLOCK_START")
    config, end, _ = rest.partition(b"; CONFIG_BLOCK_END")
    if not start or not end or not config:
        raise ValueError("Missing Bambu G-code settings")
    config_hash = sha256(config).hexdigest()
    if baseline:
        if any(plate[key] != baseline["plate"][key] for key in ("profile_sha256", "layout_sha256")):
            raise ValueError("Profile or layout differs from the original baseline")
        if config_hash != baseline["slice"]["config_sha256"]:
            raise ValueError("Effective G-code settings differ from the original baseline")
    return {
        **metrics,
        "archive": result["sliced_archive"],
        "config_sha256": config_hash,
        "warning": sliced.get("warning_message", ""),
        "objects_verified": len(sliced["objects"]),
        "filament_g": sum(item["total_used_g"] for item in sliced["filaments"]),
        "wall_loops": result["wall_loops"],
        "infill_percent": result["sparse_infill_density"],
        "layer_height_mm": round(result["layer_height"], 5),
    }


SLICE_ERRORS = (
    OSError,
    ValueError,
    RuntimeError,
    KeyError,
    zipfile.BadZipFile,
    subprocess.TimeoutExpired,
)


def _track_slice(artifacts: dict, metrics: dict):
    for key in ("archive", "gcode"):
        artifacts[metrics[key]] = digest(Path(metrics[key]))


def _stand(slicer: SliceTools, template: Path, directory: Path, meshes: dict, report: dict):
    """Only slice Stand when the generated mechanism changes its actual print plate."""
    artifacts = report["artifacts"]
    plate = prepare_stand(template, directory / "stl", directory / "Stand.3mf")
    artifacts[str(template)] = plate["source_sha256"]
    if not plate["changed_parts"]:
        return
    plate["sha256"] = digest(Path(plate["path"]))
    artifacts[plate["path"]] = plate["sha256"]
    stand = report["stand"] = dict(plate=plate, baseline=None, slice=None, status="collision")
    if report["collisions"]:
        return
    # Establish the reference even if the first Stand build already includes the edit.
    original = {**plate, "path": str(template), "sha256": plate["source_sha256"]}
    reference = _slice(slicer, original, None, None)
    _track_slice(artifacts, reference)
    stand["baseline"] = reference
    metrics = _slice(slicer, plate, meshes, {"plate": original, "slice": reference})
    _track_slice(artifacts, metrics)
    stand.update(status="checked", slice=metrics)


class IterationTools:
    """Share revision publication and status semantics between opt-in source workflows."""

    def _primary_plate(self, directory, inputs, geometry, plate, baseline):
        """Publish geometry independently of slicing, but never reuse stale G-code."""
        plate["sha256"] = digest(Path(plate["path"]))
        scene = _scene(directory, geometry, plate)
        meshes = geometry.pop("meshes")
        geometry_hash = digest(scene)
        revision = sha256(json.dumps([inputs, geometry_hash], sort_keys=True).encode()).hexdigest()
        report = {
            **geometry,
            "run": directory.name,
            "revision": revision,
            "geometry_sha256": geometry_hash,
            "inputs": inputs,
            "plate": plate,
            "slice": None,
            "status": "collision",
            "artifacts": {str(scene): geometry_hash, plate["path"]: plate["sha256"]},
        }
        if not geometry["collisions"]:
            try:
                # CAD exporters can retessellate a planar face without
                # changing its surface. Check Studio against the mesh actually
                # supplied to it, including for an unchanged template.
                expected = None if plate.get("instances") and not plate["changed_parts"] else meshes
                metrics = _slice(self.slicer, plate, expected, baseline)
                _track_slice(report["artifacts"], metrics)
                report.update(status="checked", slice=metrics)
            except SLICE_ERRORS as exc:
                # The current geometry remains useful, but never attach an older slice.
                report.update(status="slice_error", error=str(exc))
        return report, meshes

    def _status(self):
        state = self.state.status()
        for key in ("previous", "baseline", "current"):
            report = state[key]
            if report:
                report.pop("artifacts")
                report.pop("sources")
                if key != "current":
                    for field in ("inputs", "check", "geometry_sha256"):
                        report.pop(field)
        return state

    def _rebuild(self):
        state = self.state
        state.root.mkdir(parents=True, exist_ok=True)
        with (state.root / "build.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            old = state.read()
            write_json(state.index, {**old, "build_state": "building", "reason": "Rebuilding."})
            try:
                report = self._build(old["baseline"])
                if state.stale_reason(report):
                    raise ValueError("Inputs changed during build. Rebuild again.")
                baseline = old["baseline"]
                if not baseline and report["slice"] and not report["plate"]["changed_parts"]:
                    baseline = report
                previous = old["current"]
                if previous and previous["revision"] == report["revision"]:
                    # A clean reslice of the same geometry should not erase the last design diff.
                    previous = old["previous"]
                write_json(
                    state.index,
                    {
                        "current": report,
                        "previous": previous,
                        "baseline": baseline,
                        "reason": None,
                    },
                )
            except Exception as exc:
                write_json(
                    state.index,
                    {**old, "build_state": "failed", "reason": f"Rebuild failed. {exc}"},
                )
                raise
            return self._status()


class PlayTools(IterationTools):
    def __init__(self, workspace: Workspace):
        self.state = PlayState(workspace.source, workspace.output / "play")
        self.slicer = SliceTools(workspace)

    def play_status(self) -> dict:
        """Read the point selected in the 3D viewer and the PLAY v12b comparison.

        For "here", "this part" or "здесь", use active_selection. It is null if
        cleared or stale. Never infer a selection from pins (historical user notes).
        The user specifies the edit in chat. After a requested Python source edit,
        call rebuild_play and compare the affected plate.
        """
        return self._status()

    def rebuild_play(self) -> dict:
        """Execute trusted v12b/design.py and test.py in a copy. Scan 111 samples, update
        the viewer and slice Fit with the original 3MF profile/layout if collision-free.
        With the Stand template present, also verify and slice changed Stand parts.
        Inspect current.stand for its own comparison, output path or slicing error.
        The initial unedited Fit is the reference. Never writes the source workspace.
        """
        return self._rebuild()

    def _build(self, baseline):
        started = time.monotonic()
        state = self.state
        inputs = state.hashes()
        directory = Path(tempfile.mkdtemp(prefix="run-", dir=state.root))
        for name in ("design.py", "test.py"):
            target = directory / name
            target.write_bytes(state.source(name).read_bytes())
            if digest(target) != inputs[name]:
                raise ValueError("Source changed during snapshot")
        geometry = _generate(directory)
        plate = prepare_fit(state.source(FIT), directory / "stl", directory / "Fit.3mf")
        if plate["source_sha256"] != inputs[FIT]:
            raise ValueError("Template changed during build")
        report, meshes = self._primary_plate(directory, inputs, geometry, plate, baseline)
        if (state.workspace / "v12b" / STAND).exists():
            try:
                _stand(self.slicer, state.source(STAND), directory, meshes, report)
            except SLICE_ERRORS as exc:
                stand = report.setdefault("stand", {"plate": None, "baseline": None})
                stand.update(status="slice_error", slice=None, error=str(exc))
        report["seconds"] = round(time.monotonic() - started, 3)
        write_json(directory / "report.json", report)
        return report
