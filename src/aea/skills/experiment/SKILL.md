---
name: experiment
description: >
  Supervise ML/experiment projects — draft objective/whitelist/seed/hardware into a
  human-approved plan, then periodically monitor metrics and enqueue config trials.
  Hardware, sanity, explore/patrol, and budget defaults are owned by this skill.
---

# Experiment skill

Executable plugin: `src/aea/skills/experiment/skill.py`  
Policy defaults: `src/aea/skills/experiment/defaults.py`

## When to use

User wants periodic experiment monitoring / hyperparameter exploration on a project
that provides `aea.project.yaml`.

## Skill-owned config (fork this skill on a new machine)

| Block | Purpose |
|-------|---------|
| `hardware` | GPU idle thresholds, queue depth, other-user policy |
| `sanity_bounds` | Numeric override guardrails |
| `explore` | `quiet_sec` / `stall_sec` / `max_new_variants_per_tick` |
| `patrol` | Patrol interval / timeout |
| `budgets` | max_runs / max_llm_calls / max_wall_hours |

Edit `defaults.py` (or override fields in the drafted plan) — do **not** hardcode
device policy in the agent runtime.

## Plan fields the human must review

- `objective.primary_metric` / `higher_is_better`
- `whitelist` (subset of project whitelist)
- `seed` (initial overrides)
- `gpus`
- `project_root` (directory with `aea.project.yaml`)
- `hardware` / `explore` / `budgets` (if non-default)

## Runtime

After `aea plan approve`, each wake calls Engine tick from a **session-generated**
`campaign.from_plan.yaml` (includes hardware + sanity_bounds from this skill).

- Empty `gpus` = share idle pool for this Linux user; other users' cards are excluded.
- Explore via `aea_enqueue` must aim to beat baseline/global best; same-direction
  consecutive regressions ≥3 → `direction_exhausted` (change knobs).
- Optional ops env overrides: `AEA_GPU_*`, `AEA_MAX_QUEUE_DEPTH` (take precedence when set).
