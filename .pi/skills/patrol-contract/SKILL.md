---
name: patrol-contract
description: Help projects satisfy the patrol experiment contract so Pi/patrol can operate them.
---

# patrol Contract skill

Help the user make any experiment repo operable by this lab.

This contract belongs to the built-in `experiment` Skill. An external Agent-enabled Skill may define
a different minimal business contract in its own frozen `SKILL.md`; do not impose the artifacts below
unless that selected Skill asks for them.
Its mutations still share Patrol's generic Session action boundary with `stop`; `action.lock` is not contract data.

## Required artifacts

Project root must contain `patrol.project.yaml` and a launch command that writes:

- `runs/<run_id>/metrics.jsonl` with the primary metric field
- preferably `train.log` and `status.json` (monitor also reads legacy `run_state.json` sidecars)

Full spec: `docs/CONTRACT.md`. Template: `examples/toy_project/`.
The optional Codex Bridge exchanges a decision through the Patrol Session and adds no project
artifact requirement.

## Steps

1. Read or create `patrol.project.yaml` (name, primary_metric, whitelist, launch.command).
2. Ensure launch accepts `{run_dir}` and `{overrides_file}` placeholders.
3. Ensure training appends JSON lines to `metrics.jsonl`.
4. Do **not** hand-author a campaign YAML for patrol — after NL plan approve, patrol freezes executable config into `session.json` `spec` and builds `CampaignSpec` in memory (`adapter: generic`).
5. Validate with a **dry** session:
   ```bash
   ./scripts/patrol.sh supervise start --text "Supervise <project_root>, dry-run, improve <metric>" --project-root <path>
   # human review → then:
   ./scripts/patrol.sh plan approve --session <id>
   ./scripts/patrol.sh run tick --session <id> --no-pi
   ```
   Dry-run must still produce a `run_dir` under the project when launch is attempted.
6. For real long runs, use outer `.cursor/skills/patrol-caller` (`start --approve --daemon`) or CLI `run start`.

## Config-only policy

Exploration may only change approved whitelist keys in `overrides.txt` / Hydra overrides — not training source files. After approve, runtime config changes go through `patrol_enqueue` only; packing knobs via `patrol_update_hardware`. Do not use `patrol_plan_revise` on patrol (see `.pi/skills/patrol-ops`).

## Removed / do not use

- `patrol tick --campaign`, `/autoresearch` campaign paths, hand-edited `campaigns/*.yaml` for patrol sessions.
