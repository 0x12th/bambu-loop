"""Summarize differences from installed system presets without resolving user presets."""

import copy
import json
import os
from pathlib import Path

_METADATA = set(
    "name type from setting_id instantiation inherits include description version "
    "filament_id filament_settings_id print_settings_id printer_settings_id "
    "different_settings_to_system".split()
)


def _value(value):
    if isinstance(value, list):
        return [_value(item) for item in value]
    try:
        return float(value.removesuffix("%")) if isinstance(value, str) else value
    except ValueError:
        return value


def overrides(settings: dict) -> dict:
    markers = settings.get("different_settings_to_system", [])
    markers = markers if isinstance(markers, list) else []
    marked = {key for group in markers if isinstance(group, str) for key in group.split(";")}
    result = {key: copy.deepcopy(settings[key]) for key in marked if key in settings}
    if "curr_bed_type" in settings:
        result["curr_bed_type"] = copy.deepcopy(settings["curr_bed_type"])
    try:
        resource = os.environ.get("BAMBU_STUDIO_RESOURCES")
        if not resource:
            return result
        profiles = Path(resource) / "profiles"
        root = (profiles / "BBL").resolve(strict=True)
        index = json.loads((profiles / "BBL.json").read_text())
        paths = {
            entry["name"]: entry["sub_path"]
            for kind in ("process", "filament")
            for entry in index[kind + "_list"]
        }
        cache = {}

        def resolve(name, visited=()):
            if not isinstance(name, str) or name in visited or len(visited) >= 32:
                raise ValueError("Unsupported system preset inheritance.")
            if name in cache:
                return cache[name]
            path = (root / paths[name]).resolve(strict=True)
            if not path.is_relative_to(root):
                raise ValueError("System preset path is outside the profile directory.")
            profile = json.loads(path.read_text())
            if not isinstance(profile, dict):
                raise ValueError("Unsupported system preset.")
            includes = profile.get("include", [])
            includes = [includes] if isinstance(includes, str) else includes
            merged = {}
            parents = ([profile["inherits"]] if profile.get("inherits") else []) + includes
            for parent in parents:
                merged.update(resolve(parent, (*visited, name)))
            merged.update(profile)
            cache[name] = merged
            return merged

        process = resolve(settings["print_settings_id"])
        filaments = [resolve(name) for name in settings["filament_settings_id"]]
        if (
            not filaments
            or process.get("type") != "process"
            or any(item.get("type") != "filament" for item in filaments)
        ):
            return result
        baseline = {key: value for key, value in process.items() if key not in _METADATA}
        for key in set.intersection(*(set(item) for item in filaments)):
            values = [item[key] for item in filaments]
            if (
                isinstance(settings.get(key), list)
                and len(settings[key]) == len(filaments)
                and all(isinstance(value, list) and len(value) == 1 for value in values)
            ):
                baseline[key] = [value[0] for value in values]
        for key, standard in baseline.items():
            if key in _METADATA or key.startswith(("compatible_", "default_")):
                continue
            if key in settings and _value(settings[key]) != _value(standard):
                result[key] = copy.deepcopy(settings[key])
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return {key: copy.deepcopy(settings[key]) for key in result}
    return result
