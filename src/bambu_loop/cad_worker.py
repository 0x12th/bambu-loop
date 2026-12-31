"""Run a trusted CadQuery factory with the project's Python, outside the MCP process."""

import inspect
import json
import re
import runpy
from pathlib import Path


def main():
    import cadquery as cq

    config = json.loads(Path("loop.json").read_bytes())
    factory = runpy.run_path("source.py")[config["factory"]]
    result = {"line": inspect.getsourcelines(factory)[1], "parts": {}}
    Path("stl").mkdir(exist_ok=True)
    for name, shape in factory():
        if (
            not isinstance(name, str)
            or not re.fullmatch(r"[\w -]{1,80}", name)
            or name in {"__proto__", "constructor", "prototype"}
            or (Path("stl") / f"{name}.stl").exists()
        ):
            raise ValueError(f"Expected a unique, safe part name, got {name!r}")
        if not shape.isValid() or len(shape.Solids()) != 1:
            raise ValueError(f"Expected one valid solid for {name}")
        # A shape may have its placement baked into its vertices. Use a
        # reproducible local frame and keep the original world transform.
        b = shape.BoundingBox()
        origin = [round(v, 8) for v in ((b.xmin + b.xmax) / 2, (b.ymin + b.ymax) / 2, b.zmin)]
        local = shape.translate(tuple(-v for v in origin))
        cq.exporters.export(
            local, str(Path("stl") / f"{name}.stl"), tolerance=0.035, angularTolerance=0.12
        )
        result["parts"][name] = {"origin": origin, "volume_mm3": shape.Volume()}
    Path("solids.json").write_text(json.dumps(result, allow_nan=False))


if __name__ == "__main__":
    main()
