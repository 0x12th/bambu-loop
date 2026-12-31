#!/bin/bash
set -euo pipefail
exec uvx --no-config --python 3.13 --from 'git+https://github.com/0x12th/bambu-loop.git@ea50f093800bb5da652ebb0adf710ab7a609ccf3' bambu-loop "$@"
