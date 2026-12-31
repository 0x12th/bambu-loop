#!/bin/bash
set -euo pipefail
exec uvx --no-config --python 3.13 --from 'git+https://github.com/0x12th/bambu-loop.git@d996e2a59c35684eb0ea14293dabe8b600d1d34a' bambu-loop "$@"
