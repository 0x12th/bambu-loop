"""Filesystem scope shared by the inspection and slicing tools."""

import os
from dataclasses import dataclass
from pathlib import Path

from mcp.server.mcpserver.exceptions import ToolError


def file_stamp(path: Path) -> tuple[int, ...]:
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


class WorkspaceInputError(ToolError, ValueError):
    """A validation error safe to report to both MCP and Python callers."""


@dataclass(frozen=True)
class Workspace:
    source: Path
    output: Path
    slicer: Path

    @classmethod
    def from_env(cls) -> "Workspace":
        return cls(
            source=Path(os.environ["BAMBU_LOOP_WORKSPACE"]).resolve(strict=True),
            output=Path(os.environ["BAMBU_LOOP_OUTPUT"]).resolve(strict=True),
            slicer=Path(os.environ["BAMBU_STUDIO_EXE"]),
        )

    def input_file(self, path: str, suffix: str, *, output_only: bool = False) -> Path:
        candidate = Path(path).expanduser().resolve()
        roots = (self.output,) if output_only else (self.source, self.output)
        if (
            candidate.suffix.lower() != suffix
            or not any(candidate.is_relative_to(root) for root in roots)
            or not candidate.is_file()
        ):
            raise WorkspaceInputError(
                "Input must be an existing supported file within the configured workspace or output."
            )
        return candidate
