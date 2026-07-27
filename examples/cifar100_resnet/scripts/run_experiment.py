#!/usr/bin/env python3
"""CIFAR-100 long training (WideResNet / ResNet) — AEA CONTRACT.

Classic setting (Zagoruyko & Komodakis style): WRN-28-10, 200 epochs, SGD+cosine.
On A800 this is typically multi-hour; designed so agent supervision is meaningful.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import time
from pathlib import Path
from typing import Any

import torch
import torch.nn as nn
import torch.nn.functional as F
from torch.utils.data import DataLoader
from torchvision import datasets, transforms


DEFAULTS: dict[str, Any] = {
    "lr": 0.1,
    "batch_size": 128,
    "epochs": 200,
    "weight_decay": 5e-4,
    "momentum": 0.9,
    "dropout": 0.3,
    "width": 10,  # WRN widen factor
    "depth": 28,  # WRN depth (6n+4)
    "model": "wrn",  # wrn | resnet50 | resnet18
    "optimizer": "sgd",  # sgd | adam
    "scheduler": "cosine",  # cosine | step | none
    "label_smoothing": 0.0,
    "mixup": 0.0,  # alpha; 0=off
    "cutout": 0,  # cutout length; 0=off
    "grad_clip": 0.0,
    "warmup_epochs": 5,
    "aug_level": 1,  # 0=basic, 1=standard, 2=stronger
    "num_workers": 4,
    "amp": 1,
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


class Cutout:
    def __init__(self, length: int) -> None:
        self.length = length

    def __call__(self, img: torch.Tensor) -> torch.Tensor:
        if self.length <= 0:
            return img
        h, w = img.shape[1], img.shape[2]
        y = random.randint(0, h - 1)
        x = random.randint(0, w - 1)
        y1 = max(0, y - self.length // 2)
        y2 = min(h, y + self.length // 2)
        x1 = max(0, x - self.length // 2)
        x2 = min(w, x + self.length // 2)
        img[:, y1:y2, x1:x2] = 0.0
        return img


# ---- WideResNet (CIFAR) -------------------------------------------------


class BasicBlock(nn.Module):
    def __init__(self, in_planes: int, out_planes: int, stride: int, drop: float) -> None:
        super().__init__()
        self.bn1 = nn.BatchNorm2d(in_planes)
        self.conv1 = nn.Conv2d(in_planes, out_planes, 3, stride=stride, padding=1, bias=False)
        self.bn2 = nn.BatchNorm2d(out_planes)
        self.conv2 = nn.Conv2d(out_planes, out_planes, 3, stride=1, padding=1, bias=False)
        self.drop = drop
        self.equal = in_planes == out_planes
        self.conv_shortcut = None
        if not self.equal:
            self.conv_shortcut = nn.Conv2d(in_planes, out_planes, 1, stride=stride, bias=False)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        out = F.relu(self.bn1(x), inplace=True)
        shortcut = x if self.equal else self.conv_shortcut(out)
        out = self.conv1(out)
        out = F.relu(self.bn2(out), inplace=True)
        if self.drop > 0:
            out = F.dropout(out, p=self.drop, training=self.training)
        out = self.conv2(out)
        return out + shortcut


class WideResNet(nn.Module):
    def __init__(self, depth: int, widen: int, drop: float, num_classes: int = 100) -> None:
        super().__init__()
        assert (depth - 4) % 6 == 0, "WRN depth must be 6n+4 (e.g. 28)"
        n = (depth - 4) // 6
        k = max(1, widen)
        n_stages = [16, 16 * k, 32 * k, 64 * k]
        self.conv1 = nn.Conv2d(3, n_stages[0], 3, padding=1, bias=False)
        self.layer1 = self._make_layer(n_stages[0], n_stages[1], n, 1, drop)
        self.layer2 = self._make_layer(n_stages[1], n_stages[2], n, 2, drop)
        self.layer3 = self._make_layer(n_stages[2], n_stages[3], n, 2, drop)
        self.bn = nn.BatchNorm2d(n_stages[3])
        self.fc = nn.Linear(n_stages[3], num_classes)
        for m in self.modules():
            if isinstance(m, nn.Conv2d):
                nn.init.kaiming_normal_(m.weight, mode="fan_out", nonlinearity="relu")
            elif isinstance(m, nn.BatchNorm2d):
                nn.init.constant_(m.weight, 1)
                nn.init.constant_(m.bias, 0)
            elif isinstance(m, nn.Linear):
                nn.init.constant_(m.bias, 0)

    def _make_layer(self, in_p: int, out_p: int, num: int, stride: int, drop: float) -> nn.Sequential:
        blocks = [BasicBlock(in_p, out_p, stride, drop)]
        for _ in range(1, num):
            blocks.append(BasicBlock(out_p, out_p, 1, drop))
        return nn.Sequential(*blocks)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        out = self.conv1(x)
        out = self.layer1(out)
        out = self.layer2(out)
        out = self.layer3(out)
        out = F.relu(self.bn(out), inplace=True)
        out = F.adaptive_avg_pool2d(out, 1).flatten(1)
        return self.fc(out)


# ---- CIFAR-friendly ResNet ----------------------------------------------


class CifarResNet(nn.Module):
    """torchvision ResNet with 3x3 stem for 32x32."""

    def __init__(self, name: str, num_classes: int = 100) -> None:
        super().__init__()
        from torchvision.models import resnet18, resnet50

        ctor = {"resnet18": resnet18, "resnet50": resnet50}[name]
        m = ctor(weights=None)
        m.conv1 = nn.Conv2d(3, 64, kernel_size=3, stride=1, padding=1, bias=False)
        m.maxpool = nn.Identity()
        m.fc = nn.Linear(m.fc.in_features, num_classes)
        self.net = m

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.net(x)


def build_model(cfg: dict[str, Any]) -> nn.Module:
    name = as_str(cfg, "model")
    depth = as_int(cfg, "depth")
    # Aliases Pi may emit: resnet / resnet50 / wrn / wideresnet
    if name in ("resnet", "res"):
        name = f"resnet{depth}" if depth in (18, 50) else "resnet50"
    if name in ("wrn", "wideresnet", "wide_resnet"):
        return WideResNet(
            depth=depth,
            widen=as_int(cfg, "width"),
            drop=as_float(cfg, "dropout"),
            num_classes=100,
        )
    if name in ("resnet18", "resnet50"):
        return CifarResNet(name, num_classes=100)
    raise ValueError(f"unknown model={name!r} (wrn|resnet18|resnet50)")


def set_seed(seed: int) -> None:
    random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


def mixup_data(x: torch.Tensor, y: torch.Tensor, alpha: float):
    if alpha <= 0:
        return x, y, y, 1.0
    lam = random.betavariate(alpha, alpha)
    idx = torch.randperm(x.size(0), device=x.device)
    return lam * x + (1 - lam) * x[idx], y, y[idx], lam


def mixup_criterion(pred, y_a, y_b, lam, label_smoothing: float):
    loss_a = F.cross_entropy(pred, y_a, label_smoothing=label_smoothing)
    loss_b = F.cross_entropy(pred, y_b, label_smoothing=label_smoothing)
    return lam * loss_a + (1 - lam) * loss_b


@torch.no_grad()
def evaluate(model: nn.Module, loader: DataLoader, device: torch.device, label_smoothing: float):
    model.eval()
    total_loss = 0.0
    correct = 0
    n = 0
    for xb, yb in loader:
        xb, yb = xb.to(device, non_blocking=True), yb.to(device, non_blocking=True)
        logits = model(xb)
        loss = F.cross_entropy(logits, yb, reduction="sum", label_smoothing=label_smoothing)
        total_loss += float(loss.item())
        correct += int((logits.argmax(1) == yb).sum().item())
        n += yb.size(0)
    return total_loss / max(n, 1), correct / max(n, 1)


def build_transforms(aug_level: int, cutout: int):
    mean = (0.5071, 0.4867, 0.4408)
    std = (0.2675, 0.2565, 0.2761)
    train_list: list = []
    if aug_level <= 0:
        train_list = [transforms.ToTensor(), transforms.Normalize(mean, std)]
    elif aug_level == 1:
        train_list = [
            transforms.RandomCrop(32, padding=4),
            transforms.RandomHorizontalFlip(),
            transforms.ToTensor(),
            transforms.Normalize(mean, std),
        ]
    else:
        train_list = [
            transforms.RandomCrop(32, padding=4),
            transforms.RandomHorizontalFlip(),
            transforms.AutoAugment(transforms.AutoAugmentPolicy.CIFAR10),
            transforms.ToTensor(),
            transforms.Normalize(mean, std),
        ]
    if cutout > 0:
        train_list.append(Cutout(cutout))
    eval_tf = transforms.Compose(
        [transforms.ToTensor(), transforms.Normalize(mean, std)]
    )
    return transforms.Compose(train_list), eval_tf


def adjust_lr(
    opt: torch.optim.Optimizer,
    epoch: int,
    *,
    base_lr: float,
    epochs: int,
    warmup: int,
    scheduler: str,
) -> float:
    if epoch <= warmup and warmup > 0:
        lr = base_lr * epoch / warmup
    elif scheduler == "cosine":
        t = (epoch - warmup) / max(1, epochs - warmup)
        lr = 0.5 * base_lr * (1.0 + math.cos(math.pi * min(1.0, t)))
    elif scheduler == "step":
        # MultiStep at 60%/80% of post-warmup
        progress = (epoch - warmup) / max(1, epochs - warmup)
        if progress >= 0.8:
            lr = base_lr * 0.01
        elif progress >= 0.6:
            lr = base_lr * 0.1
        else:
            lr = base_lr
    else:
        lr = base_lr
    for g in opt.param_groups:
        g["lr"] = lr
    return lr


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

    lr = as_float(cfg, "lr")
    batch_size = max(1, as_int(cfg, "batch_size"))
    epochs = max(1, as_int(cfg, "epochs"))
    weight_decay = as_float(cfg, "weight_decay")
    momentum = as_float(cfg, "momentum")
    dropout = as_float(cfg, "dropout")
    model_name = as_str(cfg, "model")
    optimizer_name = as_str(cfg, "optimizer")
    scheduler_name = as_str(cfg, "scheduler")
    label_smoothing = as_float(cfg, "label_smoothing")
    mixup_alpha = as_float(cfg, "mixup")
    cutout = as_int(cfg, "cutout")
    grad_clip = as_float(cfg, "grad_clip")
    warmup = max(0, as_int(cfg, "warmup_epochs"))
    aug_level = as_int(cfg, "aug_level")
    num_workers = max(0, as_int(cfg, "num_workers"))
    use_amp = bool(as_int(cfg, "amp"))

    project_root = Path(__file__).resolve().parents[1]
    data_dir = Path(args.data_dir) if args.data_dir else project_root / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    device = torch.device("cuda:0" if torch.cuda.is_available() else "cpu")
    device_name = torch.cuda.get_device_name(0) if device.type == "cuda" else "cpu"

    print(
        f"cifar100 start seed={args.seed} device={device} ({device_name}) "
        f"model={model_name} depth={cfg.get('depth')} width={cfg.get('width')} "
        f"epochs={epochs} lr={lr} bs={batch_size} opt={optimizer_name} sched={scheduler_name}"
    )

    train_tf, eval_tf = build_transforms(aug_level, cutout)
    # Prefer local cache; only download if missing (avoids corrupt partials mid-run).
    cifar_ready = (data_dir / "cifar-100-python").is_dir()
    train_ds = datasets.CIFAR100(
        str(data_dir), train=True, download=not cifar_ready, transform=train_tf
    )
    val_ds = datasets.CIFAR100(
        str(data_dir), train=False, download=not cifar_ready, transform=eval_tf
    )
    train_loader = DataLoader(
        train_ds,
        batch_size=batch_size,
        shuffle=True,
        num_workers=num_workers,
        pin_memory=device.type == "cuda",
        drop_last=True,
    )
    val_loader = DataLoader(
        val_ds,
        batch_size=batch_size,
        shuffle=False,
        num_workers=num_workers,
        pin_memory=device.type == "cuda",
    )

    model = build_model(cfg).to(device)
    n_params = sum(p.numel() for p in model.parameters()) / 1e6
    print(f"params={n_params:.2f}M")

    if optimizer_name in ("adam", "adamw"):
        # AdamW if requested; Adam otherwise (same hyper interface).
        ctor = torch.optim.AdamW if optimizer_name == "adamw" else torch.optim.Adam
        opt: torch.optim.Optimizer = ctor(
            model.parameters(), lr=lr, weight_decay=weight_decay
        )
    elif optimizer_name == "sgd":
        opt = torch.optim.SGD(
            model.parameters(),
            lr=lr,
            momentum=momentum,
            weight_decay=weight_decay,
            nesterov=True,
        )
    else:
        raise ValueError(f"unknown optimizer={optimizer_name!r} (sgd|adam|adamw)")

    scaler = torch.amp.GradScaler("cuda", enabled=use_amp and device.type == "cuda")
    metrics_path = run_dir / "metrics.jsonl"
    best_acc: float | None = None
    best_epoch = 0
    final_acc = 0.0
    t0 = time.time()

    with metrics_path.open("w", encoding="utf-8") as fh:
        for epoch in range(1, epochs + 1):
            current_lr = adjust_lr(
                opt,
                epoch,
                base_lr=lr,
                epochs=epochs,
                warmup=warmup,
                scheduler=scheduler_name,
            )
            model.train()
            running = 0.0
            seen = 0
            for xb, yb in train_loader:
                xb = xb.to(device, non_blocking=True)
                yb = yb.to(device, non_blocking=True)
                xb, ya, yb2, lam = mixup_data(xb, yb, mixup_alpha)
                opt.zero_grad(set_to_none=True)
                with torch.amp.autocast("cuda", enabled=scaler.is_enabled()):
                    logits = model(xb)
                    if mixup_alpha > 0:
                        loss = mixup_criterion(logits, ya, yb2, lam, label_smoothing)
                    else:
                        loss = F.cross_entropy(logits, yb, label_smoothing=label_smoothing)
                scaler.scale(loss).backward()
                if grad_clip > 0:
                    scaler.unscale_(opt)
                    torch.nn.utils.clip_grad_norm_(model.parameters(), grad_clip)
                scaler.step(opt)
                scaler.update()
                running += float(loss.item()) * xb.size(0)
                seen += xb.size(0)

            train_loss = running / max(seen, 1)
            val_loss, val_acc = evaluate(model, val_loader, device, label_smoothing)
            final_acc = val_acc
            if best_acc is None or val_acc > best_acc:
                best_acc = val_acc
                best_epoch = epoch
                torch.save(
                    {"model_state": model.state_dict(), "epoch": epoch, "best_val_acc": best_acc},
                    run_dir / "model_best.pt",
                )

            row = {
                "step": epoch,
                "epoch": epoch,
                "train_loss": train_loss,
                "val_loss": val_loss,
                "val_acc": val_acc,
                "lr": current_lr,
                "model": model_name,
                "batch_size": batch_size,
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
        "epochs": epochs,
        "weight_decay": weight_decay,
        "momentum": momentum,
        "dropout": dropout,
        "width": as_int(cfg, "width"),
        "depth": as_int(cfg, "depth"),
        "model": model_name,
        "optimizer": optimizer_name,
        "scheduler": scheduler_name,
        "label_smoothing": label_smoothing,
        "mixup": mixup_alpha,
        "cutout": cutout,
        "grad_clip": grad_clip,
        "warmup_epochs": warmup,
        "aug_level": aug_level,
    }
    summary = {
        "best": best_acc,
        "final": final_acc,
        "best_epoch": best_epoch,
        "primary_metric": "val_acc",
        "epochs": epochs,
        "seed": int(args.seed),
        "device": str(device),
        "params_m": n_params,
        "elapsed_sec": time.time() - t0,
        "config": config,
    }
    (run_dir / "result_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    torch.save({"model_state": model.state_dict(), "config": config}, run_dir / "model.pt")
    print(
        f"done best_val_acc={best_acc:.4f} (epoch {best_epoch}) "
        f"final={final_acc:.4f} elapsed={time.time() - t0:.1f}s"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
