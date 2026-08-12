#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# Prefer installed package; fall back to src/ (and legacy python/src symlink)
export PYTHONPATH="${ROOT}/src${PYTHONPATH:+:$PYTHONPATH}"

PYTHON_BIN="${PATROL_PYTHON_BIN:-}"
if [[ -z "$PYTHON_BIN" ]]; then
  PYTHON_BIN="$(command -v python3 || true)"
fi
if [[ -z "$PYTHON_BIN" || ! -x "$PYTHON_BIN" ]]; then
  echo "patrol Python not found; set PATROL_PYTHON_BIN to an executable Python" >&2
  exit 1
fi
if [[ "$("$PYTHON_BIN" -c "import yaml; print('patrol-python-ok')" 2>/dev/null || true)" != "patrol-python-ok" ]]; then
  echo "patrol Python cannot import yaml: $PYTHON_BIN" >&2
  echo "Install Patrol with this interpreter or set PATROL_PYTHON_BIN correctly." >&2
  exit 1
fi

exec "$PYTHON_BIN" -m patrol.cli "$@"
