"""Publish the first and current 3MF revisions, never the workspace itself."""

import json
from copy import deepcopy
from dataclasses import dataclass, field
from functools import wraps
from hashlib import sha256
from pathlib import Path
from threading import RLock
from uuid import uuid4

from .archive import Project, read_project
from .project_view import add_slice, plate_number, project_model
from .slicing import gcode_metrics
from .viewer_bridge import ViewerLink
from .workspace import file_stamp


def _json(value):
    return json.dumps(value, allow_nan=False, separators=(",", ":")).encode()


@dataclass
class Revision:
    model: dict
    files: dict
    assets: dict[str, bytes] = field(default_factory=dict)

    def store(self, value):
        raw = _json(value)
        key = sha256(raw).hexdigest()
        self.assets[key] = raw
        return key

    def valid(self):
        try:
            return all(file_stamp(path) == stamp for path, stamp in self.files.items())
        except OSError:
            return False

    @classmethod
    def from_project(cls, project):
        revision = cls({}, {project.path: project.source_stamp or file_stamp(project.path)})
        revision.model = project_model(project, revision.store)
        return revision

    def sliced(self, plates):
        files = {Path(p["gcode"]): file_stamp(Path(p["gcode"])) for p in plates}
        result = Revision(deepcopy(self.model), self.files | files, self.assets.copy())
        add_slice(result.model, plates, result.store)
        return result


class LiveView:
    def __init__(self, mode: str):
        self.mode = mode
        self.link = ViewerLink()
        self.lock = RLock()
        self.baseline: Revision | None = None
        self.current: Revision | None = None
        self.publish("waiting")

    def publish(self, status, current=None, *, focus=None, pending=None):
        self.current = current
        if current and current.valid() and status in {"ready", "sliced"}:
            if not self.baseline or (
                self.baseline.model["sha256"] == current.model["sha256"] and status == "sliced"
            ):
                self.baseline = current
        baseline = self.baseline if self.baseline is not current else None
        public = {
            "status": status,
            "revision": uuid4().hex,
            "current": current.model if current else None,
            "baseline": baseline.model if baseline else None,
            "focus": focus,
            "pending": pending or {},
        }
        if baseline and current and baseline.model["sha256"] == current.model["sha256"]:
            public["baseline"] = None
            baseline = None
        # Swap the complete snapshot at once. Polling remains responsive while Studio runs.
        self.snapshot = (public, current, baseline)

    def inspecting(self):
        # Keep the last snapshot on screen while parsing the next archive.
        self.publish("inspecting", self.current)

    def read(self, key: str) -> bytes:
        public, current, baseline = self.snapshot
        if current and not current.valid():
            if key != "state":
                return b""
            public = dict(
                public,
                status="stale",
                current=None,
                focus=None,
                revision=public["revision"] + "-stale",
            )
        if key == "state":
            return _json(public)
        for version in (current, baseline):
            if version and key in version.assets:
                return version.assets[key]
        return b""

    def open_viewer(self, reset: bool = False) -> dict:
        """Call first. Use open_in_codex to display viewer_url in the right browser panel once.
        Reset only when starting an unrelated 3MF comparison. Never prints or executes CAD code.
        """
        with self.lock:
            if reset and self.mode == "project":
                self.baseline = None
                self.publish("waiting")
            url = self.link.start(self.read)
            return {
                "viewer_url": url,
                "mode": self.mode,
                "action": self._action(url),
            }

    @staticmethod
    def _action(url):
        if not url:
            return "Loopback viewer unavailable. Use image previews."
        return {
            "tool": "open_in_codex",
            "arguments": {"placement": "right", "target": {"type": "browser", "url": url}},
            "when": "Show now unless this viewer is already open. Reuse the same tab.",
        }

    def tool(self, method):
        """Keep the original MCP parameter/image schemas and serialize workspace updates."""

        @wraps(method)
        def run(*args, **kwargs):
            with self.lock:
                url = self.link.start(self.read)
                try:
                    result = method(*args, **kwargs)
                except Exception:
                    if method.__name__ in {"inspect_project", "slice_exact_3mf"}:
                        self.publish("error")
                    raise
                if isinstance(result, dict):
                    return {**result, "viewer_url": url, "viewer_action": self._action(url)}
                return result

        return run

    def _focus(self, path: Path, focus: dict) -> bool:
        # A preview changes the view, never which two revisions are being compared.
        public, current, baseline = self.snapshot
        if not current or not current.valid():
            return False
        if path not in current.files:
            if not baseline or path not in baseline.files or not baseline.valid():
                return False
            focus = {**focus, "variant": "baseline"}
        self.snapshot = (dict(public, revision=uuid4().hex, focus=focus), current, baseline)
        return True

    def show(self, project: Project, status="ready", *, focus=None, pending=None):
        if not self.link.url or (focus and self._focus(project.path, focus)):
            return
        current = self.current
        if (
            status != "ready"
            or not current
            or project.path not in current.files
            or project.digest != current.model["sha256"]
            or not current.valid()
        ):
            current = Revision.from_project(project)
        if status == "ready" and any(p["paths"] for p in current.model["plates"]):
            status = "sliced"
        self.publish(status, current, focus=focus, pending=pending)

    def start_slice(self, path: Path, digest: str):
        if (
            self.current
            and path in self.current.files
            and self.current.valid()
            and self.current.model["sha256"] == digest
            and not any(p["paths"] for p in self.current.model["plates"])
        ):
            self.publish("slicing", self.current)
            return
        try:
            project = read_project(path)
            if project.digest == digest:
                self.show(project, "slicing")
                return
        except (ValueError, OSError):
            # Studio can slice files beyond the geometry reader's supported subset.
            pass
        self.publish("slicing")

    def finish_slice(self, path: Path, digest: str, plates: list[dict]):
        source = self.current or Revision(
            dict(name=path.name, sha256=digest, printer=None, process=None, warnings=[], plates=[]),
            {path: file_stamp(path)},
        )
        self.publish("sliced", source.sliced(plates))

    def layer(self, path: Path, index: int):
        focus = {"plate": plate_number(path), "layer": index}
        if self._focus(path, focus):
            return
        if any(v and path in v.files for v in (self.current, self.baseline)):
            # An outdated known result cannot become a fresh standalone slice.
            self.publish("stale")
            return
        revision = Revision(
            dict(
                name=path.name,
                sha256=sha256(path.read_bytes()).hexdigest(),
                printer=None,
                process=None,
                warnings=[],
                plates=[],
            ),
            {},
        ).sliced([gcode_metrics(path)])
        self.publish("sliced", revision, focus=focus)
