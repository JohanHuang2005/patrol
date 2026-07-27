#!/usr/bin/env bash
# Prepare uv env + CIFAR-100 data for examples/cifar100_resnet
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
export UV_CACHE_DIR="${UV_CACHE_DIR:-$HOME/.cache/uv}"
export http_proxy="${http_proxy:-http://127.0.0.1:10808}"
export https_proxy="${https_proxy:-$http_proxy}"
export HTTP_PROXY="$http_proxy"
export HTTPS_PROXY="$https_proxy"

echo "[1/3] uv sync"
uv sync

DATA="$ROOT/data"
mkdir -p "$DATA"
TGZ="$DATA/cifar-100-python.tar.gz"
EXPECTED_MD5=eb9058c3a382ffc7106e4002c42a8d85

need_dl=1
if [[ -f "$TGZ" ]]; then
  got=$(md5sum "$TGZ" | awk '{print $1}')
  if [[ "$got" == "$EXPECTED_MD5" ]]; then
    echo "[2/3] archive ok (md5 match)"
    need_dl=0
  else
    echo "[2/3] bad archive md5=$got — re-download"
    rm -f "$TGZ"
  fi
fi

if [[ "$need_dl" -eq 1 ]]; then
  echo "[2/3] downloading CIFAR-100 (~162MB)"
  # Domestic mirror via local proxy (direct DNS often fails on this host)
  URL_CN=https://dataset.bj.bcebos.com/cifar/cifar-100-python.tar.gz
  URL_ORG=https://www.cs.toronto.edu/~kriz/cifar-100-python.tar.gz
  if ! curl -L --proxy "$http_proxy" --retry 5 --connect-timeout 30 -o "$TGZ" "$URL_CN"; then
    echo "CN mirror failed; trying Toronto"
    curl -L --proxy "$http_proxy" --retry 5 -C - -o "$TGZ" "$URL_ORG"
  fi
  got=$(md5sum "$TGZ" | awk '{print $1}')
  [[ "$got" == "$EXPECTED_MD5" ]] || { echo "MD5 mismatch: $got"; exit 1; }
fi

if [[ ! -d "$DATA/cifar-100-python" ]]; then
  echo "[2/3] extracting"
  tar -xzf "$TGZ" -C "$DATA"
fi

echo "[3/3] sanity check"
CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-0}" uv run python - <<'PY'
import torch
from torchvision import datasets
print("torch", torch.__version__, "cuda", torch.cuda.is_available())
tr = datasets.CIFAR100("data", train=True, download=False)
te = datasets.CIFAR100("data", train=False, download=False)
print("train", len(tr), "val", len(te))
print("PREPARE_OK")
PY

echo "ready: $ROOT"
