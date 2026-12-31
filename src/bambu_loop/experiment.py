"""Keep mechanical setting experiments separate from the original Bambu archive."""

import copy
import io
import json
import math
import re
import zipfile
from hashlib import sha256 as digest
from pathlib import Path

from .workspace import WorkspaceInputError

MECHANICAL_SETTINGS = {
    "wall_loops",
    "sparse_infill_density",
    "bottom_shell_layers",
    "top_shell_layers",
    "layer_height",
    "enable_support",
    "brim_type",
}
_COUNTS = {"wall_loops", "bottom_shell_layers", "top_shell_layers"}
_BRIMS = {
    "auto_brim",
    "brim_ears",
    "outer_only",
    "inner_only",
    "outer_and_inner",
    "no_brim",
}
_SETTINGS = "Metadata/project_settings.config"
_MARKER = "different_settings_to_system"


def _convert(key: str, value: str, original):
    """Validate the setting's meaning before retaining its JSON scalar type."""
    if not isinstance(value, str):
        raise WorkspaceInputError("Setting values must be strings.")
    value = value.strip()
    if key in _COUNTS:
        if not re.fullmatch(r"\d+", value) or int(value) > 2**31 - 1:
            raise WorkspaceInputError("Shell and wall counts must be nonnegative integers.")
        number = int(value)
        text = str(number)
    elif key in {"layer_height", "sparse_infill_density"}:
        numeric = value.removesuffix("%") if key == "sparse_infill_density" else value
        try:
            number = float(numeric)
        except ValueError:
            raise WorkspaceInputError("A finite numeric value is required.") from None
        if not math.isfinite(number):
            raise WorkspaceInputError("A finite numeric value is required.")
        if key == "layer_height" and number <= 0:
            raise WorkspaceInputError("Layer height must be positive.")
        if key == "sparse_infill_density" and not 0 <= number <= 100:
            raise WorkspaceInputError("Infill density must be between 0 and 100 percent.")
        text = format(number, ".15g") + ("%" if key == "sparse_infill_density" else "")
    elif key == "enable_support":
        choices = {"0": 0, "1": 1, "false": 0, "true": 1}
        if value.lower() not in choices:
            raise WorkspaceInputError("Enable support must be 0, 1, false or true.")
        number = choices[value.lower()]
        text = str(number)
    elif key == "brim_type":
        if value not in _BRIMS:
            raise WorkspaceInputError("Unsupported Bambu Studio brim type.")
        if not isinstance(original, str):
            raise WorkspaceInputError("The source brim type must be a string.")
        return value
    else:
        raise WorkspaceInputError("Only mechanical slicing settings allowed.")
    if isinstance(original, str):
        return text
    if type(original) is bool and key == "enable_support":
        return bool(number)
    if type(original) is int and int(number) == number:
        return int(number)
    if type(original) is float:
        return float(number)
    raise WorkspaceInputError("The source setting type cannot represent this value.")


class Experiment:
    def __init__(self, source: Path, sha256: str, settings: dict):
        try:
            self.source = Path(source).resolve(strict=True)
        except OSError:
            raise WorkspaceInputError(
                "The inspected source is unavailable. Inspect it again."
            ) from None
        self.sha256 = sha256
        self.settings = copy.deepcopy(settings)
        self._original = copy.deepcopy(settings)
        self._changes = {}
        with zipfile.ZipFile(io.BytesIO(self._source_bytes())) as archive:
            if any(n.lower().endswith(".gcode") for n in archive.namelist()):
                raise WorkspaceInputError("Use an unsliced project to avoid stale embedded G-code.")
            if archive.namelist().count(_SETTINGS) != 1:
                raise WorkspaceInputError("Expected one Bambu Studio project settings file.")
            if json.loads(archive.read(_SETTINGS)) != self._original:
                raise WorkspaceInputError("Settings do not match the inspected source.")

    def _source_bytes(self) -> bytes:
        try:
            data = self.source.read_bytes()
        except OSError:
            raise WorkspaceInputError(
                "The inspected source is unavailable. Inspect it again."
            ) from None
        if digest(data).hexdigest() != self.sha256:
            raise WorkspaceInputError("The source changed. Inspect it again before experimenting.")
        return data

    def set_setting(self, key: str, value: str) -> dict:
        if key not in MECHANICAL_SETTINGS:
            raise WorkspaceInputError("Only mechanical slicing settings allowed.")
        self._source_bytes()
        if key not in self._original:
            raise WorkspaceInputError(
                "This setting is absent. Save a complete Bambu Studio project first."
            )
        current = self.settings[key]
        converted = _convert(key, value, self._original[key])
        self.settings[key] = converted
        if converted == self._original[key]:
            self._changes.pop(key, None)
        else:
            self._changes[key] = converted
        return {
            "key": key,
            "kind": "process",
            "previous": current,
            "value": converted,
            "pending_settings": copy.deepcopy(self._changes),
            "source_sha256": self.sha256,
            "unchanged": True,
        }

    def _export_settings(self) -> dict:
        settings = copy.deepcopy(self._original)
        settings.update(self._changes)
        # Bambu stores process, per-filament and printer override lists in order.
        # Record process changes in the first slot and retain the other slots.
        markers = settings.get(_MARKER)
        if not (
            isinstance(markers, list)
            and len(markers) >= 2
            and all(isinstance(item, str) for item in markers)
        ):
            raise WorkspaceInputError(
                "Missing Bambu override slots. Save the source in Bambu Studio first."
            )
        existing = markers[0].split(";") if markers[0] else []
        for key in self._changes:
            if key not in existing:
                existing.append(key)
        markers[0] = ";".join(existing)
        return settings

    def save(self, output: Path, name: str) -> dict:
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", name):
            raise WorkspaceInputError("Use a simple filename without extension.")
        try:
            output = Path(output).resolve(strict=True)
        except OSError:
            raise WorkspaceInputError("Output must be an existing runtime directory.") from None
        if not output.is_dir():
            raise WorkspaceInputError("Output must be an existing runtime directory.")
        source_data = self._source_bytes()
        updated = self._export_settings() if self._changes else None
        target = output / (name + ".3mf")
        number = 2
        while True:
            try:
                stream = target.open("xb")
                break
            except FileExistsError:
                target = output / f"{name}-{number}.3mf"
                number += 1
        try:
            with stream:
                if updated is None:
                    stream.write(source_data)
                else:
                    payload = json.dumps(updated, ensure_ascii=False, indent=2, allow_nan=False)
                    with (
                        zipfile.ZipFile(io.BytesIO(source_data)) as original,
                        zipfile.ZipFile(stream, "w") as archive,
                    ):
                        archive.comment = original.comment
                        for item in original.infolist():
                            archive.writestr(
                                copy.copy(item),
                                payload.encode()
                                if item.filename == _SETTINGS
                                else original.read(item),
                            )
            self._source_bytes()
        except BaseException:
            target.unlink(missing_ok=True)
            raise
        return {
            "saved": str(target),
            "source_sha256": self.sha256,
            "unchanged": True,
            "changed_settings": copy.deepcopy(self._changes),
            "requires_reslice": bool(self._changes),
            "warnings": [
                "Object and part overrides remain unchanged and may override these process settings.",
                "Slice the saved experiment before using print estimates or embedded previews.",
            ],
        }
