---
name: aea-contract
description: Help projects satisfy the AEA experiment contract so Pi/AEA can operate them without GTT.
---

# AEA Contract skill

Help the user make any experiment repo operable by this lab.

## Required artifacts

Project root must contain `aea.project.yaml` and a launch command that writes:

- `runs/<run_id>/metrics.jsonl` with the primary metric field
- preferably `train.log` and `status.json` (GTT uses `run_state.json` instead)

Full spec: `docs/CONTRACT.md`. Template: `examples/toy_project/`.

## Steps

1. Read or create `aea.project.yaml` (name, primary_metric, whitelist, launch.command).
2. Ensure launch accepts `{run_dir}` and `{overrides_file}` placeholders.
3. Ensure training appends JSON lines to `metrics.jsonl`.
4. Create a campaign YAML with `adapter: generic` and matching `explore.whitelist`.
5. Validate with `aea_launch_dry` or `/aea tick <campaign> --dry` — dry-run must still return a `run_dir`.
6. Then run a real `aea_tick` or `/autoresearch` against the measure script.

## Config-only policy

Exploration may only change whitelist keys in `overrides.txt` / Hydra overrides — not training source files.
