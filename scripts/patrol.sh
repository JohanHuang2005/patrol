#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# Prefer installed package; fall back to src/ (and legacy python/src symlink)
export PYTHONPATH="${ROOT}/src${PYTHONPATH:+:$PYTHONPATH}"
# Optional legacy path expansion only — do not default to a machine-specific GTT tree.
# Set GTT_WORKSPACE explicitly if a campaign yaml still references ${GTT_WORKSPACE}.
exec python3 -m patrol.cli "$@"
