#!/usr/bin/env bash
# Launch project-local Pi (fused with pi-autoresearch + patrol lab backend).
# This is the primary entrypoint for the lab. patrol Python remains the backend
# behind patrol_* tools and ./scripts/patrol.sh.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

export PI_CODING_AGENT_DIR="${PI_CODING_AGENT_DIR:-$ROOT/.pi/agent}"
export PI_TELEMETRY="${PI_TELEMETRY:-0}"
export PI_SKIP_VERSION_CHECK="${PI_SKIP_VERSION_CHECK:-1}"
# Local LLM (127.0.0.1) should not go through HTTP proxy
export no_proxy="${no_proxy:-127.0.0.1,localhost}"
export NO_PROXY="$no_proxy"

PI_BIN="$ROOT/pi/node_modules/.bin/pi"
if [[ ! -x "$PI_BIN" ]]; then
  echo "pi not found. Run: cd $ROOT/pi && npm install --ignore-scripts" >&2
  exit 1
fi

NODE_BIN="${PATROL_NODE_BIN:-}"
if [[ -z "$NODE_BIN" ]]; then
  NODE_BIN="$(command -v node || true)"
fi
if [[ -z "$NODE_BIN" || ! -x "$NODE_BIN" ]]; then
  echo "node not found; set PATROL_NODE_BIN to an executable Node.js binary" >&2
  exit 1
fi

# Subcommands must come first; --approve belongs after them.
case "${1:-}" in
  install|remove|uninstall|update|list|config)
    exec "$NODE_BIN" "$PI_BIN" "$@" --approve
    ;;
  *)
    exec "$NODE_BIN" "$PI_BIN" --approve "$@"
    ;;
esac
