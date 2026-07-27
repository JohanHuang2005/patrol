#!/usr/bin/env bash
# Backward-compatible alias → scripts/run.sh（唯一入口）
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
echo "NOTE: pi_patrol.sh 已弃用，请改用 ./scripts/run.sh <campaign.yaml>" >&2
ARGS=()
for a in "$@"; do
  [[ "$a" == "--screen" ]] && continue
  ARGS+=("$a")
done
exec "$ROOT/scripts/run.sh" "${ARGS[@]}"
