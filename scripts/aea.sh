#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# Prefer installed package; fall back to src/ (and legacy python/src symlink)
export PYTHONPATH="${ROOT}/src${PYTHONPATH:+:$PYTHONPATH}"
export GTT_WORKSPACE="${GTT_WORKSPACE:-$HOME/projects/GTTworkspace}"
exec python3 -m aea.cli "$@"
