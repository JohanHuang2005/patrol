---
name: experiment
description: >
  Supervise ML/experiment projects under examples/* — draft objective/whitelist/seed
  into a human-approved plan, then periodically monitor metrics and enqueue config trials.
---

# Experiment skill

Executable plugin: `src/aea/skills/experiment/skill.py`

## When to use

User wants periodic experiment monitoring / hyperparameter exploration on a project
that provides `aea.project.yaml`.

## Plan fields the human must review

- `objective.primary_metric` / `higher_is_better`
- `whitelist` (subset of project whitelist)
- `seed` (initial overrides)
- `gpus`
- `project_root`

## Runtime

After `aea plan approve`, each wake calls Engine tick from a **session-generated**
`campaign.from_plan.yaml` (not hand-written `campaigns/*.yaml`).

- Empty `gpus` = share idle pool for this Linux user; other users' cards are excluded.
- Explore via `aea_enqueue` must aim to beat baseline/global best; same-direction
  consecutive regressions ≥3 → `direction_exhausted` (change knobs).
- Patrol briefing includes `explore_history`: prior configs (overrides + effective),
  metrics/Δ, outcomes, and hypotheses — agent must use this before proposing new trials.
- `aea report` includes a multi-run × multi-metric comparison table (Beijing time).
