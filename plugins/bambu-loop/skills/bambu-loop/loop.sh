#!/bin/bash
set -euo pipefail
exec uvx --no-config --python 3.13 --from 'git+https://github.com/0x12th/bambu-loop.git@2cb941c605c0f8b0fdcf0fa215d3d36c674f90c6' bambu-loop "$@"
