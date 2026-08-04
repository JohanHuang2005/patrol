#!/usr/bin/env bash
# Launch cifar / etth1 / pendulum overnight supervision (shared idle GPU pool).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
export PYTHONPATH="${ROOT}/src${PYTHONPATH:+:$PYTHONPATH}"
export PI_PROVIDER="${PI_PROVIDER:-local-llm}"
export PI_MODEL="${PI_MODEL:-gpt-5.4-mini}"
export AEA_LLM_PROVIDER="${AEA_LLM_PROVIDER:-$PI_PROVIDER}"
export AEA_LLM_MODEL="${AEA_LLM_MODEL:-$PI_MODEL}"
export no_proxy="${no_proxy:-127.0.0.1,localhost}"
export AEA_PI_TIMEOUT_SEC="${AEA_PI_TIMEOUT_SEC:-600}"

aea() { python3 -m aea.cli "$@"; }
MANIFEST="$ROOT/records/overnight_three_$(date +%Y%m%d-%H%M%S).txt"
mkdir -p "$ROOT/records"
{
  echo "# Overnight three-task launch"
  echo "# started_cst: $(date '+%Y-%m-%d %H:%M:%S %Z')"
  echo "# target_review: tomorrow ~08:00 CST"
  echo "# wall: 18h · patrol: 900s · gpus: any idle (this user)"
  echo
} >"$MANIFEST"

start_one() {
  local name="$1"
  local nl="$2"
  echo "=== plan start: $name ==="
  local out
  out="$(aea plan start --text "$nl")"
  echo "$out" | tail -20
  local sid
  sid="$(echo "$out" | sed -n 's/^session=//p' | tail -1)"
  if [[ -z "$sid" ]]; then
    echo "ERROR: no session id for $name" >&2
    return 1
  fi
  aea schedule --session "$sid" --interval-sec 900 --reason "overnight-15min" --wake-now >/dev/null
  aea plan approve --session "$sid"
  aea run start --session "$sid"
  {
    echo "## $name"
    echo "session=$sid"
    echo "dir=$ROOT/records/$sid"
    echo "log=$ROOT/records/$sid/patrol.log"
    echo
  } >>"$MANIFEST"
  echo "STARTED $name -> $sid"
}

# ~16h to 08:00 tomorrow; wall 18h buffer. Shared GPU pool; GPU3 other-user auto-excluded.
start_one "cifar100_resnet" \
  "监督 examples/cifar100_resnet，提高 val_acc，探索 whitelist 内 lr batch_size epochs weight_decay dropout width depth model optimizer，每 15 分钟巡逻，18 小时，GPU 自动空闲，不要干跑，max_runs=32，max_llm_calls=80"

start_one "etth1_forecast" \
  "监督 examples/etth1_forecast，降低 val_mse，探索 whitelist 内 lr batch_size epochs d_model n_layers patch_len weight_decay dropout，每 15 分钟巡逻，18 小时，GPU 自动空闲，不要干跑，max_runs=32，max_llm_calls=80"

start_one "pendulum_world_model" \
  "监督 examples/pendulum_world_model，提高 eval_return，探索 whitelist 内 lr batch_size hidden epochs，每 15 分钟巡逻，18 小时，GPU 自动空闲，不要干跑，max_runs=32，max_llm_calls=80"

echo
echo "Manifest: $MANIFEST"
cat "$MANIFEST"
