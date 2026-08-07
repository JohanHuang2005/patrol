#!/usr/bin/env python3
"""Classic MNIST CNN training — conforms to patrol CONTRACT (docs/CONTRACT.md)."""

from __future__ import annotations

import argparse
import json
import random
import time
from pathlib import Path
from typing import Any

import torch
import torch.nn as nn
import torch.nn.functional as F
from torch.utils.data import DataLoader, Subset
from torchvision import datasets, transforms


# Defaults = full-training baseline (not a smoke stub).
DEFAULTS: dict[str, Any] = {
    "lr": 1e-3,
    "batch_size": 128,
    "hidden": 128,
    "epochs": 20,
    "dropout": 0.25,
    "weight_decay": 1e-4,
    "channels": 32,  # first conv width; second is 2x
    "kernel_size": 3,
    "optimizer": "adam",  # adam | sgd
    "momentum": 0.9,  # SGD momentum / Adam beta1
    "label_smoothing": 0.0,
    "aug": 1,  # 0=off, 1=light RandomAffine
    "scheduler": "cosine",  # none | cosine | step
    "step_size": 7,  # for scheduler=step
    "gamma": 0.1,  # for scheduler=step
    "grad_clip": 0.0,  # 0 = disabled
    "num_workers": 2,
    # Debug-only (keep out of campaign whitelist unless needed)
    "max_train": 0,
    "max_val": 0,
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
        if key not in DEFAULTS and key not in ("max_train", "max_val"):
            # Still accept unknown numeric knobs for forward-compat.
            pass
        try:
            if raw.lower() in ("true", "false"):
                out[key] = raw.lower() == "true"
            elif "." in raw or "e" in raw.lower():
                out[key] = float(raw)
            else:
                # Prefer int when possible, else keep as string (optimizer/scheduler).
                try:
                    out[key] = int(raw)
                except ValueError:
                    out[key] = raw
        except ValueError:
            out[key] = raw
    return out


def as_float(cfg: dict[str, Any], key: str) -> float:
    return float(cfg[key])


def as_int(cfg: dict[str, Any], key: str) -> int:
    return int(float(cfg[key]))


def as_str(cfg: dict[str, Any], key: str) -> str:
    return str(cfg[key]).strip().lower()


class MnistCNN(nn.Module):
    def __init__(self, channels: int, hidden: int, dropout: float, kernel_size: int) -> None:
        super().__init__()
        k = kernel_size if kernel_size % 2 == 1 else kernel_size + 1
        pad = k // 2
        c1 = max(8, channels)
        c2 = c1 * 2
        self.conv1 = nn.Conv2d(1, c1, k, padding=pad)
        self.bn1 = nn.BatchNorm2d(c1)
        self.conv2 = nn.Conv2d(c1, c2, k, padding=pad)
        self.bn2 = nn.BatchNorm2d(c2)
        self.pool = nn.MaxPool2d(2)
        self.drop = nn.Dropout(dropout)
        self.fc1 = nn.Linear(c2 * 7 * 7, hidden)
        self.fc2 = nn.Linear(hidden, 10)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        x = self.pool(F.relu(self.bn1(self.conv1(x))))
        x = self.pool(F.relu(self.bn2(self.conv2(x))))
        x = torch.flatten(x, 1)
        x = self.drop(F.relu(self.fc1(x)))
        return self.fc2(x)


def set_seed(seed: int) -> None:
    random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


@torch.no_grad()
def evaluate(
    model: nn.Module,
    loader: DataLoader,
    device: torch.device,
    label_smoothing: float,
) -> tuple[float, float]:
    model.eval()
    total_loss = 0.0
    correct = 0
    n = 0
    for xb, yb in loader:
        xb, yb = xb.to(device), yb.to(device)
        logits = model(xb)
        loss = F.cross_entropy(logits, yb, reduction="sum", label_smoothing=label_smoothing)
        total_loss += float(loss.item())
        pred = logits.argmax(dim=1)
        correct += int((pred == yb).sum().item())
        n += yb.size(0)
    return total_loss / max(n, 1), correct / max(n, 1)


def maybe_subset(ds, max_n: int):
    if max_n <= 0 or max_n >= len(ds):
        return ds
    return Subset(ds, list(range(int(max_n))))


def build_scheduler(opt: torch.optim.Optimizer, name: str, epochs: int, step_size: int, gamma: float):
    if name in ("", "none", "null"):
        return None
    if name == "cosine":
        return torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=max(epochs, 1))
    if name == "step":
        return torch.optim.lr_scheduler.StepLR(opt, step_size=max(1, step_size), gamma=gamma)
    raise ValueError(f"unknown scheduler={name!r} (use none|cosine|step)")


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--out", required=True)
    p.add_argument("--overrides", required=True)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--gpu", type=str, default="")
    p.add_argument(
        "--data-dir",
        type=str,
        default="",
        help="MNIST download/cache dir (default: <project>/data)",
    )
    args = p.parse_args()

    run_dir = Path(args.out)
    run_dir.mkdir(parents=True, exist_ok=True)
    cfg = load_overrides(Path(args.overrides))
    set_seed(int(args.seed))

    lr = as_float(cfg, "lr")
    batch_size = max(1, as_int(cfg, "batch_size"))
    hidden = max(8, as_int(cfg, "hidden"))
    epochs = max(1, as_int(cfg, "epochs"))
    dropout = min(0.9, max(0.0, as_float(cfg, "dropout")))
    weight_decay = max(0.0, as_float(cfg, "weight_decay"))
    channels = max(8, as_int(cfg, "channels"))
    kernel_size = max(1, as_int(cfg, "kernel_size"))
    optimizer_name = as_str(cfg, "optimizer")
    momentum = as_float(cfg, "momentum")
    label_smoothing = min(0.5, max(0.0, as_float(cfg, "label_smoothing")))
    aug = as_int(cfg, "aug")
    scheduler_name = as_str(cfg, "scheduler")
    step_size = max(1, as_int(cfg, "step_size"))
    gamma = as_float(cfg, "gamma")
    grad_clip = as_float(cfg, "grad_clip")
    num_workers = max(0, as_int(cfg, "num_workers"))
    max_train = as_int(cfg, "max_train")
    max_val = as_int(cfg, "max_val")

    project_root = Path(__file__).resolve().parents[1]
    data_dir = Path(args.data_dir) if args.data_dir else project_root / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    if torch.cuda.is_available():
        device = torch.device("cuda:0")
        device_name = torch.cuda.get_device_name(0)
    else:
        device = torch.device("cpu")
        device_name = "cpu"

    print(
        f"mnist_cnn start seed={args.seed} device={device} ({device_name}) "
        f"lr={lr} bs={batch_size} hidden={hidden} channels={channels} "
        f"epochs={epochs} opt={optimizer_name} sched={scheduler_name} aug={aug}"
    )

    train_tfms: list = [transforms.ToTensor()]
    if aug:
        train_tfms = [
            transforms.RandomAffine(degrees=10, translate=(0.05, 0.05), scale=(0.95, 1.05)),
            transforms.ToTensor(),
            transforms.Normalize((0.1307,), (0.3081,)),
        ]
    else:
        train_tfms = [
            transforms.ToTensor(),
            transforms.Normalize((0.1307,), (0.3081,)),
        ]
    eval_tfms = transforms.Compose(
        [
            transforms.ToTensor(),
            transforms.Normalize((0.1307,), (0.3081,)),
        ]
    )

    train_ds = maybe_subset(
        datasets.MNIST(str(data_dir), train=True, download=True, transform=transforms.Compose(train_tfms)),
        max_train,
    )
    val_ds = maybe_subset(
        datasets.MNIST(str(data_dir), train=False, download=True, transform=eval_tfms),
        max_val,
    )
    train_loader = DataLoader(
        train_ds,
        batch_size=batch_size,
        shuffle=True,
        num_workers=num_workers,
        pin_memory=device.type == "cuda",
    )
    val_loader = DataLoader(
        val_ds,
        batch_size=batch_size,
        shuffle=False,
        num_workers=num_workers,
        pin_memory=device.type == "cuda",
    )

    model = MnistCNN(
        channels=channels,
        hidden=hidden,
        dropout=dropout,
        kernel_size=kernel_size,
    ).to(device)

    if optimizer_name == "sgd":
        opt: torch.optim.Optimizer = torch.optim.SGD(
            model.parameters(),
            lr=lr,
            momentum=momentum,
            weight_decay=weight_decay,
            nesterov=True,
        )
    elif optimizer_name == "adam":
        opt = torch.optim.Adam(
            model.parameters(),
            lr=lr,
            betas=(momentum if 0.0 < momentum < 1.0 else 0.9, 0.999),
            weight_decay=weight_decay,
        )
    else:
        raise ValueError(f"unknown optimizer={optimizer_name!r} (use adam|sgd)")

    scheduler = build_scheduler(opt, scheduler_name, epochs, step_size, gamma)

    metrics_path = run_dir / "metrics.jsonl"
    best_acc: float | None = None
    final_acc = 0.0
    best_epoch = 0
    t0 = time.time()

    with metrics_path.open("w", encoding="utf-8") as fh:
        for epoch in range(1, epochs + 1):
            model.train()
            running_loss = 0.0
            seen = 0
            for xb, yb in train_loader:
                xb, yb = xb.to(device), yb.to(device)
                opt.zero_grad(set_to_none=True)
                logits = model(xb)
                loss = F.cross_entropy(logits, yb, label_smoothing=label_smoothing)
                loss.backward()
                if grad_clip > 0:
                    torch.nn.utils.clip_grad_norm_(model.parameters(), grad_clip)
                opt.step()
                running_loss += float(loss.item()) * yb.size(0)
                seen += yb.size(0)

            if scheduler is not None:
                scheduler.step()

            train_loss = running_loss / max(seen, 1)
            val_loss, val_acc = evaluate(model, val_loader, device, label_smoothing)
            final_acc = val_acc
            if best_acc is None or val_acc > best_acc:
                best_acc = val_acc
                best_epoch = epoch
                torch.save(
                    {
                        "model_state": model.state_dict(),
                        "epoch": epoch,
                        "best_val_acc": best_acc,
                    },
                    run_dir / "model_best.pt",
                )

            current_lr = float(opt.param_groups[0]["lr"])
            row = {
                "step": epoch,
                "epoch": epoch,
                "train_loss": train_loss,
                "val_loss": val_loss,
                "val_acc": val_acc,
                "lr": current_lr,
                "batch_size": batch_size,
                "hidden": hidden,
                "channels": channels,
                "dropout": dropout,
                "weight_decay": weight_decay,
                "optimizer": optimizer_name,
                "scheduler": scheduler_name,
                "aug": aug,
                "elapsed_sec": time.time() - t0,
            }
            fh.write(json.dumps(row) + "\n")
            fh.flush()
            print(
                f"epoch={epoch}/{epochs} train_loss={train_loss:.4f} "
                f"val_loss={val_loss:.4f} val_acc={val_acc:.4f} lr={current_lr:.6g}"
            )

    config = {
        "lr": lr,
        "batch_size": batch_size,
        "hidden": hidden,
        "epochs": epochs,
        "dropout": dropout,
        "weight_decay": weight_decay,
        "channels": channels,
        "kernel_size": kernel_size,
        "optimizer": optimizer_name,
        "momentum": momentum,
        "label_smoothing": label_smoothing,
        "aug": aug,
        "scheduler": scheduler_name,
        "step_size": step_size,
        "gamma": gamma,
        "grad_clip": grad_clip,
    }
    summary = {
        "best": best_acc,
        "final": final_acc,
        "best_epoch": best_epoch,
        "primary_metric": "val_acc",
        "epochs": epochs,
        "seed": int(args.seed),
        "device": str(device),
        "elapsed_sec": time.time() - t0,
        "config": config,
    }
    (run_dir / "result_summary.json").write_text(
        json.dumps(summary, indent=2),
        encoding="utf-8",
    )
    torch.save(
        {"model_state": model.state_dict(), "config": config, "final_val_acc": final_acc},
        run_dir / "model.pt",
    )
    print(
        f"done best_val_acc={best_acc:.4f} (epoch {best_epoch}) "
        f"final_val_acc={final_acc:.4f} elapsed={time.time() - t0:.1f}s"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
