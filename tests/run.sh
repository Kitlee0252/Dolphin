#!/usr/bin/env bash
# Run all Dolphin behavior tests.
set -euo pipefail
cd "$(dirname "$0")/.."
exec python3 -I -m unittest discover -s tests -v
