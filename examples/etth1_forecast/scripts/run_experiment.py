#!/usr/bin/env python3
"""ETTh1 long-horizon forecasting — patrol CONTRACT.

Classic Informer/Autoformer setting: ETTh1 hourly multivariate forecast.
Baseline model: PatchTST-style patching + Transformer encoder (Zhou et al. / Nie et al.).
Primary metric: val_mse (lower is better).
"""

from __future__ import annotations

import argparse
import json
import math
import random
import time
from pathlib import Path
from typing import Any

import csv

import numpy as np
import torch
import torch.nn as nn
from torch.utils.data import DataLoader, Dataset


DEFAULTS: dict[str, Any] = {
    "lr": 1e-3,
    "batch_size": 64,
    "epochs": 120,
    "weight_decay": 1e-4,
    "dropout": 0.1,
    "d_model": 256,
    "n_heads": 8,
    "n_layers": 4,
    "patch_len": 16,
    "stride": 8,
    "seq_len": 96,
    "pred_len": 96,
    "model": "patchtst",  # patchtst | transformer
    "optimizer": "adamw",
    "scheduler": "cosine",
    "grad_clip": 1.0,
    "warmup_epochs": 3,
    "num_workers": 2,
}


def load_overrides(path: Path) -> dict[str, Any]:
    out: dict[str, Any] = dict(DEFAULTS)
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, raw = line.split("=", 1)
        key, raw = key.strip(), raw.strip()
        try:
            if raw.lower() in ("true", "false"):
                out[key] = raw.lower() == "true"
            elif any(c in raw.lower() for c in (".", "e")) and _is_number(raw):
                out[key] = float(raw)
            else:
                try:
                    out[key] = int(raw)
                except ValueError:
                    out[key] = raw
        except ValueError:
            out[key] = raw
    return out


def _is_number(s: str) -> bool:
    try:
        float(s)
        return True
    except ValueError:
        return False


def as_float(cfg: dict[str, Any], key: str) -> float:
    return float(cfg[key])


def as_int(cfg: dict[str, Any], key: str) -> int:
    return int(float(cfg[key]))


def as_str(cfg: dict[str, Any], key: str) -> str:
    return str(cfg[key]).strip().lower()


def set_seed(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


def ett_borders(n_rows: int, seq_len: int) -> tuple[list[int], list[int]]:
    """Informer 12/4/4-month borders when data is full; else proportional split."""
    # Classic ETTh1 length ≈ 17420; borders need ≥ 12*30*24 + 8*30*24 = 14400
    need = 12 * 30 * 24 + 8 * 30 * 24
    if n_rows >= need:
        border1s = [0, 12 * 30 * 24 - seq_len, 12 * 30 * 24 + 4 * 30 * 24 - seq_len]
        border2s = [12 * 30 * 24, 12 * 30 * 24 + 4 * 30 * 24, 12 * 30 * 24 + 8 * 30 * 24]
        return border1s, border2s
    # Fallback for partial cache: 70% / 10% / 20%
    n_train = int(n_rows * 0.7)
    n_val = int(n_rows * 0.1)
    border1s = [0, max(0, n_train - seq_len), max(0, n_train + n_val - seq_len)]
    border2s = [n_train, n_train + n_val, n_rows]
    return border1s, border2s


class ETTDataset(Dataset):
    """Informer-style ETTh1 borders (12/4/4 months when full file available)."""

    def __init__(
        self,
        data: np.ndarray,
        flag: str,
        seq_len: int,
        pred_len: int,
        mean: np.ndarray | None = None,
        std: np.ndarray | None = None,
    ) -> None:
        assert flag in ("train", "val", "test")
        self.seq_len = seq_len
        self.pred_len = pred_len
        border1s, border2s = ett_borders(len(data), seq_len)
        type_map = {"train": 0, "val": 1, "test": 2}
        bid = type_map[flag]
        b1, b2 = border1s[bid], border2s[bid]
        raw = data[b1:b2].astype(np.float32)
        if flag == "train":
            self.mean = raw.mean(axis=0)
            self.std = raw.std(axis=0)
            self.std = np.where(self.std < 1e-6, 1.0, self.std)
        else:
            assert mean is not None and std is not None
            self.mean, self.std = mean, std
        self.data = (raw - self.mean) / self.std

    def __len__(self) -> int:
        return max(0, len(self.data) - self.seq_len - self.pred_len + 1)

    def __getitem__(self, idx: int):
        s = idx
        e = s + self.seq_len
        r = e + self.pred_len
        x = torch.from_numpy(self.data[s:e])  # [L, C]
        y = torch.from_numpy(self.data[e:r])  # [H, C]
        return x, y


class PatchTST(nn.Module):
    def __init__(
        self,
        n_vars: int,
        seq_len: int,
        pred_len: int,
        patch_len: int,
        stride: int,
        d_model: int,
        n_heads: int,
        n_layers: int,
        dropout: float,
    ) -> None:
        super().__init__()
        self.n_vars = n_vars
        self.pred_len = pred_len
        self.patch_len = patch_len
        self.stride = stride
        self.n_patches = 1 + max(0, (seq_len - patch_len) // stride)
        self.patch_embed = nn.Linear(patch_len, d_model)
        enc_layer = nn.TransformerEncoderLayer(
            d_model=d_model,
            nhead=n_heads,
            dim_feedforward=d_model * 4,
            dropout=dropout,
            batch_first=True,
            activation="gelu",
            norm_first=True,
        )
        self.encoder = nn.TransformerEncoder(enc_layer, num_layers=n_layers)
        self.head = nn.Linear(d_model * self.n_patches, pred_len)
        self.dropout = nn.Dropout(dropout)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        # x: [B, L, C] channel-independent
        b, l, c = x.shape
        outs = []
        for i in range(c):
            xi = x[:, :, i]  # [B, L]
            patches = xi.unfold(dimension=1, size=self.patch_len, step=self.stride)
            # [B, n_patches, patch_len]
            h = self.patch_embed(patches)
            h = self.dropout(h)
            h = self.encoder(h)
            h = h.reshape(b, -1)
            outs.append(self.head(h))  # [B, pred_len]
        y = torch.stack(outs, dim=-1)  # [B, H, C]
        return y


class PointTransformer(nn.Module):
    """Per-timestep multivariate Transformer (fallback model name)."""

    def __init__(
        self,
        n_vars: int,
        seq_len: int,
        pred_len: int,
        d_model: int,
        n_heads: int,
        n_layers: int,
        dropout: float,
    ) -> None:
        super().__init__()
        self.pred_len = pred_len
        self.in_proj = nn.Linear(n_vars, d_model)
        self.pos = nn.Parameter(torch.randn(1, seq_len, d_model) * 0.02)
        enc_layer = nn.TransformerEncoderLayer(
            d_model=d_model,
            nhead=n_heads,
            dim_feedforward=d_model * 4,
            dropout=dropout,
            batch_first=True,
            activation="gelu",
            norm_first=True,
        )
        self.encoder = nn.TransformerEncoder(enc_layer, num_layers=n_layers)
        self.head = nn.Sequential(
            nn.Flatten(start_dim=1),
            nn.Linear(d_model * seq_len, d_model),
            nn.GELU(),
            nn.Dropout(dropout),
            nn.Linear(d_model, pred_len * n_vars),
        )
        self.n_vars = n_vars

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        h = self.in_proj(x) + self.pos
        h = self.encoder(h)
        y = self.head(h).view(x.size(0), self.pred_len, self.n_vars)
        return y


def build_model(cfg: dict[str, Any], n_vars: int) -> nn.Module:
    name = as_str(cfg, "model")
    common = dict(
        n_vars=n_vars,
        seq_len=as_int(cfg, "seq_len"),
        pred_len=as_int(cfg, "pred_len"),
        d_model=as_int(cfg, "d_model"),
        n_heads=as_int(cfg, "n_heads"),
        n_layers=as_int(cfg, "n_layers"),
        dropout=as_float(cfg, "dropout"),
    )
    if name in ("patchtst", "patch"):
        return PatchTST(
            patch_len=as_int(cfg, "patch_len"),
            stride=as_int(cfg, "stride"),
            **common,
        )
    if name in ("transformer", "tr"):
        return PointTransformer(**common)
    raise ValueError(f"unknown model={name!r} (patchtst|transformer)")


def adjust_lr(opt, epoch: int, base_lr: float, epochs: int, warmup: int, scheduler: str) -> float:
    if epoch <= warmup and warmup > 0:
        lr = base_lr * epoch / warmup
    elif scheduler == "cosine":
        t = (epoch - warmup) / max(1, epochs - warmup)
        lr = base_lr * 0.5 * (1.0 + math.cos(math.pi * t))
    elif scheduler == "step":
        lr = base_lr * (0.5 ** (epoch // max(1, epochs // 3)))
    else:
        lr = base_lr
    for g in opt.param_groups:
        g["lr"] = lr
    return lr


@torch.no_grad()
def evaluate(model: nn.Module, loader: DataLoader, device: torch.device) -> tuple[float, float]:
    model.eval()
    sse = 0.0
    sae = 0.0
    n = 0
    for xb, yb in loader:
        xb = xb.to(device)
        yb = yb.to(device)
        pred = model(xb)
        sse += float(((pred - yb) ** 2).sum().item())
        sae += float((pred - yb).abs().sum().item())
        n += yb.numel()
    mse = sse / max(n, 1)
    mae = sae / max(n, 1)
    return mse, mae


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--out", required=True)
    p.add_argument("--overrides", required=True)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--gpu", type=str, default="")
    p.add_argument("--data-dir", type=str, default="")
    args = p.parse_args()

    run_dir = Path(args.out)
    run_dir.mkdir(parents=True, exist_ok=True)
    cfg = load_overrides(Path(args.overrides))
    set_seed(int(args.seed))

    project_root = Path(__file__).resolve().parents[1]
    data_dir = Path(args.data_dir) if args.data_dir else project_root / "data"
    csv_path = data_dir / "ETTh1.csv"
    if not csv_path.exists():
        raise FileNotFoundError(
            f"missing {csv_path}; run scripts/prepare_env.sh first "
            "(classic ETDataset ETTh1.csv)"
        )

    with csv_path.open(newline="", encoding="utf-8") as f:
        reader = csv.reader(f)
        header = next(reader)
        col_idx = [i for i, name in enumerate(header) if name.lower() != "date"]
        need = len(header)
        rows = []
        for row in reader:
            if len(row) < need:
                continue
            rows.append([float(row[i]) for i in col_idx])
    data = np.asarray(rows, dtype=np.float32)
    n_vars = data.shape[1]
    if len(data) < 12 * 30 * 24 + 8 * 30 * 24:
        print(
            f"WARN: ETTh1 rows={len(data)} < classic 14400; "
            "using 70/10/20 split until full ETDataset CSV is downloaded"
        )

    seq_len = as_int(cfg, "seq_len")
    pred_len = as_int(cfg, "pred_len")
    train_ds = ETTDataset(data, "train", seq_len, pred_len)
    val_ds = ETTDataset(
        data, "val", seq_len, pred_len, mean=train_ds.mean, std=train_ds.std
    )
    test_ds = ETTDataset(
        data, "test", seq_len, pred_len, mean=train_ds.mean, std=train_ds.std
    )

    batch_size = max(1, as_int(cfg, "batch_size"))
    num_workers = max(0, as_int(cfg, "num_workers"))
    device = torch.device("cuda:0" if torch.cuda.is_available() else "cpu")
    pin = device.type == "cuda"
    train_loader = DataLoader(
        train_ds, batch_size=batch_size, shuffle=True, num_workers=num_workers, pin_memory=pin
    )
    val_loader = DataLoader(
        val_ds, batch_size=batch_size, shuffle=False, num_workers=num_workers, pin_memory=pin
    )
    test_loader = DataLoader(
        test_ds, batch_size=batch_size, shuffle=False, num_workers=num_workers, pin_memory=pin
    )

    model = build_model(cfg, n_vars).to(device)
    n_params = sum(p.numel() for p in model.parameters()) / 1e6
    lr = as_float(cfg, "lr")
    epochs = max(1, as_int(cfg, "epochs"))
    weight_decay = as_float(cfg, "weight_decay")
    opt_name = as_str(cfg, "optimizer")
    if opt_name == "adam":
        opt: torch.optim.Optimizer = torch.optim.Adam(
            model.parameters(), lr=lr, weight_decay=weight_decay
        )
    elif opt_name in ("adamw", "adam_w"):
        opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=weight_decay)
    else:
        raise ValueError(f"unknown optimizer={opt_name!r} (adam|adamw)")

    grad_clip = as_float(cfg, "grad_clip")
    warmup = max(0, as_int(cfg, "warmup_epochs"))
    scheduler = as_str(cfg, "scheduler")
    model_name = as_str(cfg, "model")

    print(
        f"etth1 start seed={args.seed} device={device} model={model_name} "
        f"seq={seq_len} pred={pred_len} epochs={epochs} lr={lr} bs={batch_size} "
        f"params={n_params:.3f}M train={len(train_ds)} val={len(val_ds)}"
    )

    metrics_path = run_dir / "metrics.jsonl"
    best_mse: float | None = None
    best_epoch = 0
    final_mse = 0.0
    t0 = time.time()

    with metrics_path.open("w", encoding="utf-8") as fh:
        for epoch in range(1, epochs + 1):
            current_lr = adjust_lr(opt, epoch, lr, epochs, warmup, scheduler)
            model.train()
            running = 0.0
            seen = 0
            for xb, yb in train_loader:
                xb = xb.to(device)
                yb = yb.to(device)
                opt.zero_grad(set_to_none=True)
                pred = model(xb)
                loss = torch.mean((pred - yb) ** 2)
                loss.backward()
                if grad_clip > 0:
                    torch.nn.utils.clip_grad_norm_(model.parameters(), grad_clip)
                opt.step()
                running += float(loss.item()) * xb.size(0)
                seen += xb.size(0)
            train_mse = running / max(seen, 1)
            val_mse, val_mae = evaluate(model, val_loader, device)
            final_mse = val_mse
            if best_mse is None or val_mse < best_mse:
                best_mse = val_mse
                best_epoch = epoch
                torch.save(
                    {
                        "model_state": model.state_dict(),
                        "epoch": epoch,
                        "best_val_mse": best_mse,
                        "mean": train_ds.mean.tolist(),
                        "std": train_ds.std.tolist(),
                    },
                    run_dir / "model_best.pt",
                )

            row = {
                "step": epoch,
                "epoch": epoch,
                "train_mse": train_mse,
                "val_mse": val_mse,
                "val_mae": val_mae,
                "lr": current_lr,
                "model": model_name,
                "batch_size": batch_size,
                "elapsed_sec": time.time() - t0,
            }
            fh.write(json.dumps(row) + "\n")
            fh.flush()
            print(
                f"epoch={epoch}/{epochs} train_mse={train_mse:.6f} "
                f"val_mse={val_mse:.6f} val_mae={val_mae:.6f} lr={current_lr:.6g}"
            )

    # reload best for test
    ckpt = torch.load(run_dir / "model_best.pt", map_location=device, weights_only=False)
    model.load_state_dict(ckpt["model_state"])
    test_mse, test_mae = evaluate(model, test_loader, device)

    config = {k: cfg[k] for k in DEFAULTS}
    summary = {
        "best": best_mse,
        "final": final_mse,
        "test_mse": test_mse,
        "test_mae": test_mae,
        "best_epoch": best_epoch,
        "primary_metric": "val_mse",
        "higher_is_better": False,
        "epochs": epochs,
        "seed": int(args.seed),
        "device": str(device),
        "params_m": n_params,
        "elapsed_sec": time.time() - t0,
        "config": config,
        "dataset": "ETTh1",
        "source": "https://github.com/zhouhaoyi/ETDataset",
    }
    (run_dir / "result_summary.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    torch.save({"model_state": model.state_dict(), "config": config}, run_dir / "model.pt")
    print(
        f"done best_val_mse={best_mse:.6f} (epoch {best_epoch}) "
        f"test_mse={test_mse:.6f} elapsed={time.time() - t0:.1f}s"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
