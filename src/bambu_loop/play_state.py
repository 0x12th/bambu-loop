"""Persistent handoff between the read-only MCP workspace and the local viewer."""

import base64
import fcntl
import json
import struct
import tempfile
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from time import time_ns
from uuid import uuid4

import numpy as np

FIT = "PLAY_v12b_01_Fit.3mf"
STAND = "PLAY_v12b_02_Stand.3mf"
INPUTS = ("design.py", "test.py", FIT)


class SelectionConflict(ValueError):
    """The viewer tried to change a selection or revision it no longer owns."""


def digest(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, data: dict | None):
    raw = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as file:
        file.write(raw)
    Path(file.name).replace(path)


def _verify_point(stl: bytes, triangle: int, point: np.ndarray):
    """Check barycentric coordinates on the exact binary STL triangle picked by the UI."""
    if type(triangle) is not int or not 0 <= triangle < struct.unpack_from("<I", stl, 80)[0]:
        raise ValueError("Invalid triangle")
    vertices = np.frombuffer(stl, "<f4", 9, 84 + 50 * triangle + 12).reshape(3, 3).astype(float)
    edges = (vertices[1:] - vertices[0]).T
    uv, _, rank, _ = np.linalg.lstsq(edges, point - vertices[0], rcond=None)
    distance = np.linalg.norm(point - vertices[0] - edges @ uv)
    if rank != 2 or distance > 1e-5 or min(*uv, 1 - sum(uv)) < -1e-5:
        raise ValueError("Point outside selected triangle")


@dataclass(frozen=True)
class PlayState:
    workspace: Path
    root: Path

    rebuild_command = "rebuild_play"
    source_prefix = "v12b"
    plate_names = ("Fit", "Stand")

    @property
    def index(self):
        return self.root / "state.json"

    def source(self, name: str) -> Path:
        path = self.workspace / self.source_prefix / name
        if path.resolve() != path or not path.is_file():
            raise ValueError(f"Expected a regular file at v12b/{name}")
        return path

    def hashes(self):
        return {name: digest(self.source(name)) for name in INPUTS}

    def read(self):
        if self.index.is_file():
            return json.loads(self.index.read_bytes())
        return dict(
            current=None,
            previous=None,
            baseline=None,
            reason=f"No build yet. Run {self.rebuild_command}.",
        )

    def stale_reason(self, current: dict):
        try:
            if current["inputs"] != self.hashes():
                return f"Source or original 3MF changed. Run {self.rebuild_command}."
            for file, expected in current["artifacts"].items():
                if digest(Path(file)) != expected:
                    return f"An output file changed. Run {self.rebuild_command}."
        except (OSError, ValueError):
            return f"Input or output file unavailable. Run {self.rebuild_command}."
        return None

    def status(self):
        state = self.read()
        state["rebuild_command"] = self.rebuild_command
        current = state["current"]
        state["reason"] = state["reason"] or self.stale_reason(current)
        stale = state["stale"] = bool(state["reason"])
        revision = state["revision"] = current["revision"] if current else None
        for key in ("current", "baseline", "previous"):
            report = state[key]
            if report:
                report["stale"] = stale or key != "current" and report["run"] != current["run"]
                if report["slice"]:
                    report["slice"]["stale"] = report["stale"]
                if stand := report.get("stand"):
                    stand["stale"] = report["stale"]
                    if stand.get("slice"):
                        stand["slice"]["stale"] = report["stale"]
        pins = []
        for file in sorted((self.root / "pins").glob("*.json")):
            pin = json.loads(file.read_bytes())
            pin["stale"] = stale or pin["revision"] != revision
            pins.append(pin)
        # A click selects one point for chat. Historical annotations never
        # become an implicit selection, even if they refer to the current mesh.
        path = self.root / "selection.json"
        selection = json.loads(path.read_bytes()) if path.is_file() else None
        if selection:
            selection["stale"] = stale or selection["revision"] != revision
        active = selection if selection and not selection["stale"] else None
        return {"active_selection": active, "selection": selection, **state, "pins": pins}

    def scene(self, revision: str) -> bytes:
        current = self.read()["current"]
        if not current or revision != current["revision"]:
            raise ValueError("Ревизия устарела. Обновите страницу.")
        raw = (self.root / current["run"] / "scene.json").read_bytes()
        if sha256(raw).hexdigest() != current["geometry_sha256"]:
            raise ValueError(f"Повреждена геометрия. Запустите {self.rebuild_command}.")
        return raw

    def fit_download(self, revision: str) -> bytes:
        return self.plate_download(revision, "Fit")

    def plate_download(self, revision: str, name: str) -> bytes:
        if name not in self.plate_names:
            raise ValueError("Unknown plate")
        state = self.status()
        current = state["current"]
        if state["stale"] or not current or revision != current["revision"]:
            raise ValueError("Устаревшая ревизия.")
        result = current if name != "Stand" else current.get("stand")
        if (
            not result
            or result.get("status") != "checked"
            or not result.get("slice")
            or not result["plate"]["changed_parts"]
        ):
            raise ValueError(f"Нет проверенного нового {name} для этой ревизии.")
        path = self.root / current["run"] / f"{name}.3mf"
        if not path.resolve().is_relative_to(self.root):
            raise ValueError("Invalid plate path")
        raw = path.read_bytes()
        if sha256(raw).hexdigest() != result["plate"]["sha256"]:
            raise ValueError("Plate changed during download")
        return raw

    def _point(self, data: dict) -> dict:
        state = self.status()
        if state["stale"] or data["revision"] != state["revision"]:
            raise SelectionConflict("Ревизия устарела. Нужна актуальная сборка.")
        scene = json.loads(self.scene(state["revision"]))
        stroke = data["stroke_mm"]
        if data["scene"] == "fit" and stroke is None:
            frame = scene["fit"]
        elif data["scene"] == "assembly" and type(stroke) in (float, int):
            frame = next((f for f in scene["frames"] if f["stroke_mm"] == stroke), None)
        else:
            frame = None
        if not frame:
            raise ValueError("Нет такого положения механизма.")
        part_id = data["part_id"]
        part = frame["parts"][part_id]
        mesh = scene["meshes"][part["mesh"]]
        point = np.asarray(data["local_mm"], dtype=float)
        if point.shape != (3,) or not np.isfinite(point).all():
            raise ValueError("Invalid coordinates")
        _verify_point(base64.b64decode(mesh["stl"]), data["triangle"], point)
        world = np.reshape(part["matrix"], (4, 4), order="F") @ np.append(point, 1)
        report = state["current"]
        return {
            "id": uuid4().hex,
            "revision": report["revision"],
            "geometry_sha256": report["geometry_sha256"],
            "mesh_sha256": mesh["sha256"],
            "source": str(self.workspace / self.source_prefix / report["sources"][part_id]),
            "source_sha256": report["inputs"],
            "scene": data["scene"],
            "stroke_mm": stroke,
            "part_id": part_id,
            "local_mm": point.tolist(),
            "world_mm": world[:3].tolist(),
            "triangle": data["triangle"],
        }

    def select(self, data: dict) -> dict | None:
        """Replace one workspace selection, without collecting comments or chat text."""
        expected = data["expected_id"]
        point = None if data.get("clear") is True else self._point(data)
        # Serialize writes across viewer tabs, and never publish a point
        # from a revision that changed while we were checking its triangle.
        with (self.root / "build.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise SelectionConflict("Выбор или сборка обновляются. Повторите клик.") from exc
            latest = self.status()
            previous = latest["selection"]
            if expected != (previous["id"] if previous else None):
                raise SelectionConflict("Выбор изменился в другом окне. Проверьте точку.")
            if latest["revision"] != data["revision"] or (point and latest["stale"]):
                raise SelectionConflict("Ревизия изменилась во время выбора.")
            write_json(self.root / "selection.json", point)
            return {**point, "stale": False} if point else None

    def save_pin(self, data: dict) -> dict:
        note = data["note"]
        if not isinstance(note, str) or not 1 <= len(note.strip()) <= 2000:
            raise ValueError("Добавьте комментарий до 2000 символов.")
        pin = {**self._point(data), "note": note.strip()}
        # A rebuild can start while the selected triangle is being validated.
        with (self.root / "build.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise ValueError("Выполняется пересборка. Проверьте ревизию.") from exc
            latest = self.status()
            if latest["stale"] or latest["revision"] != pin["revision"]:
                raise ValueError("Ревизия изменилась во время сохранения Pin.")
            directory = self.root / "pins"
            directory.mkdir(exist_ok=True)
            write_json(directory / f"{time_ns()}-{pin['id']}.json", pin)
            return {**pin, "stale": self.hashes() != pin["source_sha256"]}
