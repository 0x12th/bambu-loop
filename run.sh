#!/bin/bash
# Compatibility entrypoint for existing project MCP configurations.
set -euo pipefail
D=$(cd "$(dirname "$0")" && pwd -P)
export BAMBU_LOOP_RUNTIME_DIR="${BAMBU_LOOP_RUNTIME_DIR:-$D/.runtime}"
exec "$D/.venv/bin/bambu-loop" "$@"
