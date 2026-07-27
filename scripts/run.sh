#!/usr/bin/env bash
# 唯一推荐启动入口：挂上值班定时器，周期内 ops tick + 唤醒 Pi。
# 用法: ./scripts/run.sh <campaign.yaml>
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export SCREENDIR="${SCREENDIR:-$HOME/.screen}"
mkdir -p "$SCREENDIR"
chmod 700 "$SCREENDIR" 2>/dev/null || true

CAMP="${1:-}"
if [[ -z "$CAMP" ]]; then
  cat >&2 <<'EOF'
Usage: ./scripts/run.sh <campaign.yaml>

唯一启动方式：后台挂起巡逻循环
  每 patrol.interval_sec：ops 刷新 → 唤醒 Pi 分析/调参 → sleep

示例:
  ./scripts/run.sh campaigns/cifar100_resnet.yaml
  ./scripts/run.sh campaigns/etth1_forecast.yaml
  ./scripts/run.sh campaigns/pendulum_world_model.yaml

停止:
  ./scripts/aea.sh stop --campaign campaigns/cifar100_resnet.yaml
  # 或: screen -S aea_<name> -X quit
EOF
  exit 1
fi

if [[ ! -f "$CAMP" ]]; then
  # allow relative to repo root
  if [[ -f "$ROOT/$CAMP" ]]; then
    CAMP="$ROOT/$CAMP"
  else
    echo "campaign not found: $CAMP" >&2
    exit 1
  fi
fi
CAMP="$(cd "$(dirname "$CAMP")" && pwd)/$(basename "$CAMP")"
NAME="$(python3 -c "import yaml;print(yaml.safe_load(open('$CAMP'))['name'])")"
INTERVAL="$(python3 -c "import yaml;d=yaml.safe_load(open('$CAMP'));print((d.get('patrol') or {}).get('interval_sec') or d.get('tick_sec') or 3600)")"
SESSION="aea_${NAME}"
LOG="$ROOT/records/$NAME/patrol.log"
mkdir -p "$ROOT/records/$NAME"

# already running?
if screen -S "$SESSION" -Q select . >/dev/null 2>&1; then
  echo "already running: screen session $SESSION"
  echo "log=$LOG"
  echo "status=$ROOT/records/$NAME/status.md"
  exit 0
fi

WRAP="$ROOT/records/$NAME/start_patrol.sh"
cat > "$WRAP" <<EOF
#!/usr/bin/env bash
set -euo pipefail
cd "$ROOT"
export PYTHONPATH="$ROOT/python/src"
export GTT_WORKSPACE="\${GTT_WORKSPACE:-/home/huangyouhan/projects/GTTworkspace}"
export SCREENDIR="$SCREENDIR"
export UV_CACHE_DIR="\${UV_CACHE_DIR:-$HOME/.cache/uv}"
echo "[\$(date -Is)] patrol start campaign=$NAME interval=${INTERVAL}s" | tee -a "$LOG"
python3 -m aea.cli start --campaign "$CAMP" --foreground 2>&1 | tee -a "$LOG"
echo "[\$(date -Is)] patrol exit=\$?" | tee -a "$LOG"
EOF
chmod +x "$WRAP"

screen -dmS "$SESSION" "$WRAP"
echo "started: screen -r $SESSION"
echo "interval: ${INTERVAL}s (ops tick + wake Pi each cycle)"
echo "log: $LOG"
echo "status: $ROOT/records/$NAME/status.md"
echo "stop: ./scripts/aea.sh stop --campaign $CAMP"
echo "      (or) screen -S $SESSION -X quit"
