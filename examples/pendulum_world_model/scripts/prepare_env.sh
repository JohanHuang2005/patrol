#!/usr/bin/env bash
# Prepare env for Pendulum-v1 world-model RL.
# Offline-friendly: reuse cifar100 torch venv + optional gymnasium site-packages when PyPI is down.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
export UV_CACHE_DIR="${UV_CACHE_DIR:-$HOME/.cache/uv}"
PATROL_ROOT="$(cd "$ROOT/../.." && pwd)"
CIFAR_VENV="$PATROL_ROOT/examples/cifar100_resnet/.venv"
GYM_SITE="${PATROL_GYMNASIUM_SITE:-}"

if curl -sS -o /dev/null --connect-timeout 1 http://127.0.0.1:10808 2>/dev/null; then
  export http_proxy=http://127.0.0.1:10808
  export https_proxy="$http_proxy"
else
  unset http_proxy https_proxy HTTP_PROXY HTTPS_PROXY ALL_PROXY all_proxy || true
fi

echo "[1/2] python env"
if [[ -x "$CIFAR_VENV/bin/python" ]]; then
  rm -rf .venv
  ln -sfn "$CIFAR_VENV" .venv
  echo "linked .venv -> $CIFAR_VENV"
  # Ensure gymnasium importable without mutating shared venv: sitecustomize shim
  mkdir -p "$ROOT/.pth_hooks"
  if [[ -n "$GYM_SITE" ]]; then
    echo "$GYM_SITE" > "$ROOT/.pth_hooks/gymnasium_site.pth"
  fi
  # Also drop a .pth into a project-local path loaded via PYTHONPATH
  export PYTHONPATH="$ROOT/.pth_hooks${PYTHONPATH:+:$PYTHONPATH}"
else
  uv sync
fi

# Persist PYTHONPATH for uv run / launch: write env file consumed by patrol.project if needed
# Launch already uses `uv run --project .`; with symlinked venv, inject via .venv check below.
SITE_HOOK="$ROOT/.pth_hooks"
mkdir -p "$SITE_HOOK"
if [[ -n "$GYM_SITE" && -d "$GYM_SITE/gymnasium" ]]; then
  echo "$GYM_SITE" > "$SITE_HOOK/gymnasium_site.pth"
fi

echo "[2/2] sanity check"
CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-0}" \
PYTHONPATH="$SITE_HOOK${PYTHONPATH:+:$PYTHONPATH}" \
./.venv/bin/python - <<'PY'
import sys
from pathlib import Path
# Load .pth-like paths manually (project-local)
hook = Path(".pth_hooks")
if hook.is_dir():
    for p in hook.glob("*.pth"):
        for line in p.read_text().splitlines():
            line = line.strip()
            if line and line not in sys.path:
                sys.path.insert(0, line)
import gymnasium as gym
import torch
print("torch", torch.__version__, "cuda", torch.cuda.is_available())
env = gym.make("Pendulum-v1")
obs, _ = env.reset(seed=0)
print("obs", obs.shape, "act", env.action_space)
env.close()
print("PREPARE_OK")
PY

echo "ready: $ROOT"
