#!/usr/bin/env bash
# Scripted multi-round toy supervision (no Pi LLM) — finishes many explore rounds quickly.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
export PYTHONPATH="${ROOT}/src${PYTHONPATH:+:$PYTHONPATH}"
SID="${1:?session id}"

aea() { python3 -m aea.cli "$@"; }

echo "[toy-1h] session=$SID"
aea run tick --session "$SID" || true
sleep 2

# Explore sequence toward toy optimum ~ lr=0.05, width=16
ROUNDS=(
  "lr=0.02|width toward peak lr"
  "lr=0.05|target lr"
  "width=12|raise width"
  "width=16|target width"
  "lr=0.04|fine-tune lr down"
  "lr=0.06|fine-tune lr up"
  "width=14|width nearby"
  "width=18|width nearby high"
  "lr=0.05|confirm peak lr again"
  "lr=0.03|alt lr"
  "width=20|wide"
  "lr=0.08|higher lr"
)

round=0
for spec in "${ROUNDS[@]}"; do
  round=$((round + 1))
  IFS='|' read -r -a parts <<< "$spec"
  hyp="${parts[-1]}"
  overrides=()
  for ((i=0; i<${#parts[@]}-1; i++)); do
    overrides+=(--override "${parts[$i]}")
  done

  aea run tick --session "$SID" >"/tmp/aea_tick_${SID}_r${round}.json" || true
  sleep 1

  parent="$(python3 - <<PY
import json
from pathlib import Path
state = json.loads(Path("records/$SID/state.json").read_text())
await_pi = [r for r in state["runs"].values() if r.get("next_action")=="await_pi"]
done = [r for r in state["runs"].values() if r.get("status")=="done"]
cands = await_pi or done
if not cands:
    print("")
else:
    cands.sort(key=lambda r: float(r.get("finished_at") or r.get("updated_at") or 0), reverse=True)
    print(cands[0]["run_id"])
PY
)"
  if [[ -z "$parent" ]]; then
    echo "[toy-1h] round $round: no parent yet; tick again"
    sleep 2
    continue
  fi
  echo "[toy-1h] round $round: enqueue from $parent — ${overrides[*]} ($hyp)"
  aea enqueue --session "$SID" --from-run "$parent" "${overrides[@]}" --hypothesis "$hyp" || true
  aea run tick --session "$SID" >"/tmp/aea_tick_${SID}_r${round}b.json" || true
  sleep 2
done

aea run tick --session "$SID" || true
aea report --session "$SID"
echo "[toy-1h] done. See records/$SID/status.md and report.md"
