---
name: aea-contract
description: Help projects satisfy the AEA experiment contract so Pi/AEA can operate them without GTT.
---

# AEA Contract skill

Help the user make any experiment repo operable by this lab.

## Required artifacts

Project root must contain `aea.project.yaml` and a launch command that writes:

- `runs/<run_id>/metrics.jsonl` with the primary metric field
- preferably `train.log` and `status.json` (GTT uses `run_state.json` instead; monitor still reads both)

Full spec: `docs/CONTRACT.md`. Template: `examples/toy_project/`.

## Steps

1. Read or create `aea.project.yaml` (name, primary_metric, whitelist, launch.command).
2. Ensure launch accepts `{run_dir}` and `{overrides_file}` placeholders.
3. Ensure training appends JSON lines to `metrics.jsonl`.
4. Do **not** hand-author a campaign YAML for AEA — after NL plan approve, AEA freezes executable config into `session.json` `spec` and builds `CampaignSpec` in memory (`adapter: generic`).
5. Validate with a **dry** session:
   ```bash
   ./scripts/aea.sh supervise start --text "监督 <project_root>，干跑，提高 <metric>" --project-root <path>
   # human review → then:
   ./scripts/aea.sh plan approve --session <id>
   ./scripts/aea.sh run tick --session <id> --no-pi
   ```
   Dry-run must still produce a `run_dir` under the project when launch is attempted.
6. For real long runs, use outer `.cursor/skills/aea-caller` (`start --approve --daemon`) or CLI `run start`.

## Config-only policy

Exploration may only change approved whitelist keys in `overrides.txt` / Hydra overrides — not training source files. After approve, runtime config changes go through `aea_enqueue` only; packing knobs via `aea_update_hardware`. Do not use `aea_plan_revise` on patrol (see `.pi/skills/aea-ops`).

## Removed / do not use

- `aea_launch_dry`, `aea tick --campaign`, `/autoresearch` campaign paths, hand-edited `campaigns/*.yaml` for AEA sessions.
