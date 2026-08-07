#!/usr/bin/env python3
"""Minimal experiment that conforms to patrol CONTRACT — no GTT dependency."""

from __future__ import annotations

import argparse
import json
import math
import time
from pathlib import Path


def load_overrides(path: Path) -> dict[str, float]:
    out: dict[str, float] = {"lr": 0.01, "width": 8.0, "steps": 20.0}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        try:
            out[k.strip()] = float(v.strip())
        except ValueError:
            continue
    return out


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--out", required=True)
    p.add_argument("--overrides", required=True)
    args = p.parse_args()
    run_dir = Path(args.out)
    run_dir.mkdir(parents=True, exist_ok=True)
    cfg = load_overrides(Path(args.overrides))
    steps = max(1, int(cfg.get("steps", 20)))
    lr = float(cfg.get("lr", 0.01))
    width = float(cfg.get("width", 8.0))

    metrics = run_dir / "metrics.jsonl"
    # Toy objective: score peaks near lr=0.05, width=16
    best = None
    with metrics.open("w", encoding="utf-8") as fh:
        for step in range(1, steps + 1):
            noise = 0.01 * math.sin(step)
            score = -((lr - 0.05) ** 2) * 100 - ((width - 16) ** 2) * 0.01 + step * 0.001 + noise
            row = {"step": step, "score": score, "lr": lr, "width": width}
            fh.write(json.dumps(row) + "\n")
            fh.flush()
            best = score if best is None else max(best, score)
            time.sleep(0.02)
    (run_dir / "result_summary.json").write_text(
        json.dumps({"best": best, "final": score}, indent=2),
        encoding="utf-8",
    )
    print(f"done best={best:.6f} final={score:.6f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
