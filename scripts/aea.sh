#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export PYTHONPATH="${ROOT}/python/src${PYTHONPATH:+:$PYTHONPATH}"
export GTT_WORKSPACE="${GTT_WORKSPACE:-/home/huangyouhan/projects/GTTworkspace}"
exec python3 -m aea.cli "$@"
