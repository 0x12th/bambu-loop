"""Assemble the public site from an explicit list of checked-in assets."""

import argparse
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = {
    ROOT / "demo": ("index.html", "demo.css", "demo.js", "pocket.json"),
    ROOT / "src/bambu_loop/web": ("geometry.js", "renderer.js", "loop.svg"),
}


def build(destination: Path):
    destination.mkdir(parents=True, exist_ok=True)
    allowed = {name for names in ASSETS.values() for name in names} | {".nojekyll"}
    for entry in destination.iterdir():
        if entry.name == ".git":
            continue
        if entry.name not in allowed or entry.is_symlink() or not entry.is_file():
            raise ValueError(f"Unexpected file in site directory: {entry.name}")
    for directory, names in ASSETS.items():
        for name in names:
            shutil.copyfile(directory / name, destination / name)
    (destination / ".nojekyll").touch()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, nargs="?", default=ROOT / "dist/site")
    build(parser.parse_args().destination)
