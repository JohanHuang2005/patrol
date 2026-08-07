#!/usr/bin/env bash
# Prepare env + classic ETTh1.csv (Zhou et al. ETDataset)
# Offline-friendly: reuse cifar100_resnet venv (torch 2.10) when PyPI is unreachable.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
export UV_CACHE_DIR="${UV_CACHE_DIR:-$HOME/.cache/uv}"
PATROL_ROOT="$(cd "$ROOT/../.." && pwd)"
CIFAR_VENV="$PATROL_ROOT/examples/cifar100_resnet/.venv"

# Prefer direct / mirror; ignore broken local proxy
CURL_PROXY_ARGS=()
if curl -sS -o /dev/null --connect-timeout 1 http://127.0.0.1:10808 2>/dev/null; then
  export http_proxy=http://127.0.0.1:10808
  export https_proxy="$http_proxy"
  CURL_PROXY_ARGS=(--proxy "$http_proxy")
else
  unset http_proxy https_proxy HTTP_PROXY HTTPS_PROXY ALL_PROXY all_proxy || true
fi

echo "[1/3] python env"
if [[ -x "$CIFAR_VENV/bin/python" ]]; then
  rm -rf .venv
  ln -sfn "$CIFAR_VENV" .venv
  echo "linked .venv -> $CIFAR_VENV"
else
  uv sync
fi

DATA="$ROOT/data"
mkdir -p "$DATA"
CSV="$DATA/ETTh1.csv"

if [[ ! -f "$CSV" ]]; then
  echo "[2/3] downloading ETTh1.csv (ETDataset, need ~17420 rows)"
  URL1=https://raw.githubusercontent.com/zhouhaoyi/ETDataset/main/ETT-small/ETTh1.csv
  URL2=https://cdn.jsdelivr.net/gh/zhouhaoyi/ETDataset@main/ETT-small/ETTh1.csv
  # Hard timeouts so a dead proxy cannot hang forever
  if ! curl -L --noproxy '*' --retry 3 --connect-timeout 10 --max-time 120 -o "$CSV" "$URL1"; then
    curl -L "${CURL_PROXY_ARGS[@]}" --retry 3 --connect-timeout 10 --max-time 120 -o "$CSV" "$URL2" || true
  fi
else
  echo "[2/3] ETTh1.csv present"
fi

lines=$(wc -l < "$CSV" || echo 0)
if [[ ! -f "$CSV" || "$lines" -lt 1000 ]]; then
  echo "ERROR: ETTh1.csv missing/incomplete ($lines lines)."
  echo "Place full file at: $CSV"
  echo "Source: https://github.com/zhouhaoyi/ETDataset/raw/main/ETT-small/ETTh1.csv"
  exit 1
fi
if [[ "$lines" -lt 14400 ]]; then
  echo "WARN: $lines lines < classic 17420; trainer will use 70/10/20 split until full CSV is available"
fi

echo "[3/3] sanity check"
CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-0}" ./.venv/bin/python - <<'PY'
import csv
from pathlib import Path
import torch
p = Path("data/ETTh1.csv")
with p.open(newline="", encoding="utf-8") as f:
    rows = list(csv.reader(f))
print("torch", torch.__version__, "cuda", torch.cuda.is_available())
print("rows", len(rows) - 1, "header", rows[0])
assert "OT" in rows[0]
print("PREPARE_OK")
PY

echo "ready: $ROOT"
