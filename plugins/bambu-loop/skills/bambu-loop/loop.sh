#!/bin/bash
set -euo pipefail
exec uvx --no-config --python 3.13 --from 'git+https://github.com/0x12th/bambu-loop.git@8453bd3c9def291d1be5749e0b259f974e5f61b2' bambu-loop "$@"
