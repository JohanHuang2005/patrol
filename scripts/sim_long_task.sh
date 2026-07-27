#!/usr/bin/env bash
# Long-task supervision simulation (ops + busy-skip + enqueue).
# Docs: docs/LONG_TASK_SIM.md
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
export PYTHONPATH="$ROOT/python/src"
export GTT_WORKSPACE="${GTT_WORKSPACE:-/home/huangyouhan/projects/GTTworkspace}"

CAMP="$ROOT/campaigns/examples/long_task_sim.yaml"
REC="$ROOT/records/long_task_sim"
RUN_PI="${RUN_PI:-0}"

rm -rf "$REC"
mkdir -p "$REC"

log() { echo ""; echo "======== $* ========"; }

log "T0 reset records/long_task_sim"
./scripts/aea.sh status --campaign "$CAMP" >/dev/null 2>&1 || true

log "T1 tick① launch long baseline"
./scripts/aea.sh tick --campaign "$CAMP"
RUN_DIR="$(python3 -c "import json;d=json.load(open('$REC/state.json'));print(next(r['run_dir'] for r in d['runs'].values() if r.get('run_dir')))")"
PARENT="$(python3 -c "import json;d=json.load(open('$REC/state.json'));print(next(r['run_id'] for r in d['runs'].values() if r.get('run_dir')))")"
echo "run_dir=$RUN_DIR"
echo "parent=$PARENT"

log "T2 wait until training done (mid-ticks)"
for i in $(seq 1 90); do
  if [[ -f "$RUN_DIR/status.json" ]] && grep -q '"status": "done"' "$RUN_DIR/status.json" 2>/dev/null; then
    echo "baseline done at poll=$i"
    break
  fi
  if (( i % 10 == 0 )); then
    ./scripts/aea.sh tick --campaign "$CAMP" >/dev/null || true
    echo "  poll=$i metrics_lines=$(wc -l < "$RUN_DIR/metrics.jsonl" 2>/dev/null || echo 0)"
  fi
  sleep 1
done
./scripts/aea.sh tick --campaign "$CAMP" >/dev/null

log "T3 hold live busy lock (simulate Pi still thinking)"
# lock PID must stay alive — dead PID is treated as stale and cleared
sleep 3600 &
LOCK_PID=$!
python3 - <<PY
import json
from pathlib import Path
p = Path("$REC") / "pi_agent.lock"
p.write_text(json.dumps({"pid": $LOCK_PID, "started_at": "sim-busy"}, indent=2))
print("wrote", p, "pid=$LOCK_PID")
PY

log "T4 patrol-once expects SKIPPED (no real Pi)"
OUT="$(./scripts/aea.sh patrol-once --campaign "$CAMP" 2>&1 || true)"
echo "$OUT"
echo "$OUT" | grep -q skipped_busy
grep -E "SKIPPED|skip_busy" "$REC/llm_chat.log" | tail -3

log "T5 release lock → enqueue explore → tick"
kill "$LOCK_PID" 2>/dev/null || true
wait "$LOCK_PID" 2>/dev/null || true
rm -f "$REC/pi_agent.lock"
./scripts/aea.sh enqueue \
  --campaign "$CAMP" \
  --from-run "$PARENT" \
  --override "width=16" \
  --override "steps=80" \
  --hypothesis "long_task_sim: wider model"
./scripts/aea.sh tick --campaign "$CAMP"

CHILD_DIR="$(python3 -c "import json;d=json.load(open('$REC/state.json'));
print(next(r['run_dir'] for r in d['runs'].values() if r.get('explored_from') and r.get('run_dir')))")"
echo "child_dir=$CHILD_DIR"

log "T6 wait child done"
for i in $(seq 1 90); do
  if [[ -f "$CHILD_DIR/status.json" ]] && grep -q '"status": "done"' "$CHILD_DIR/status.json" 2>/dev/null; then
    echo "child done at poll=$i"
    break
  fi
  sleep 1
done
./scripts/aea.sh tick --campaign "$CAMP" >/dev/null

if [[ "$RUN_PI" == "1" ]]; then
  log "T7 optional real Pi patrol-once (RUN_PI=1)"
  ./scripts/aea.sh patrol-once --campaign "$CAMP" || true
fi

log "write SIMULATION.md"
python3 - <<'PY'
import json, time
from pathlib import Path
from datetime import datetime
rec = Path("records/long_task_sim")
state = json.loads((rec / "state.json").read_text())
summary = json.loads((rec / "experiment_summary.json").read_text()) if (rec / "experiment_summary.json").exists() else {}
lines = [
    "# long_task_sim — 模拟报告",
    "",
    f"- generated: `{datetime.now().isoformat(timespec='seconds')}`",
    f"- docs: `docs/LONG_TASK_SIM.md`",
    f"- launched_runs: {state.get('launched_runs')}",
    f"- llm_calls (enqueue count): {state.get('llm_calls')}",
    "",
    "## Runs",
    "",
]
for r in sorted(state["runs"].values(), key=lambda x: x["created_at"]):
    m = r.get("metric") or {}
    lines.append(
        f"- `{r['run_id']}` **{r['status']}** best={m.get('best')} final={m.get('final')} "
        f"explored_from={r.get('explored_from')}"
    )
lines.extend(
    [
        "",
        "## Best",
        "",
        f"```json\n{json.dumps(summary.get('best_run'), indent=2, ensure_ascii=False)}\n```",
        "",
        "## Artifacts",
        "",
        "- `status.md` / `ticks.jsonl` / `decisions.jsonl` / `llm_chat.log`",
        "- busy-skip 证据：检索 `llm_chat.log` 中的 `SKIPPED`",
        "",
    ]
)
(rec / "SIMULATION.md").write_text("\n".join(lines), encoding="utf-8")
print("wrote", rec / "SIMULATION.md")
PY

log "done"
./scripts/aea.sh status --campaign "$CAMP" | head -25
echo ""
echo "See: $REC/SIMULATION.md  and  docs/LONG_TASK_SIM.md"
