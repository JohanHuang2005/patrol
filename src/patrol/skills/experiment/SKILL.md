---
name: experiment
description: >
  Supervise ML/experiment projects — draft objective/whitelist/seed/hardware into a
  human-approved plan, then periodically monitor metrics and enqueue config trials.
  Hardware, sanity, explore/patrol, and budget defaults are owned by this skill.
---

# Experiment skill

> 用户总入口：[../../../README.md](../../../README.md) · 外层三意图：[`.cursor/skills/patrol-caller`](../../../.cursor/skills/patrol-caller/SKILL.md)  
> 实验项目契约：[docs/CONTRACT.md](../../../docs/CONTRACT.md) · 想写自己的 skill：[docs/CONTRIBUTING.md](../../../docs/CONTRIBUTING.md)

Executable plugin: `src/patrol/skills/experiment/skill.py`  
Policy defaults: `src/patrol/skills/experiment/defaults.py`

本文件描述 **内置** experiment 插件行为（客户 skill 可参考同构实现）。日常监督请用聊天 start/report/stop，看 `report.md`。

## When to use

User wants periodic experiment monitoring / hyperparameter exploration on a project
that provides `patrol.project.yaml`.

## Skill-owned config (fork this skill on a new machine)

| Block | Purpose |
|-------|---------|
| `hardware` | GPU idle/packing thresholds (`idle_min_free_mb`, `launch_reserve_mb`, `max_jobs_per_gpu`), queue depth, other-user policy |
| `sanity_bounds` | Numeric override guardrails |
| `explore` | `quiet_sec` / `stall_sec` / `max_new_variants_per_tick` |
| `patrol` | Patrol timeout 等（会话唤醒间隔以 `session.schedule` 为准） |
| `budgets` | max_runs / max_llm_calls / max_wall_hours |
| `enrich_notify` | Mentor/Teams card enrichment: goal, metric, best run (download skill leaves this empty) |

Edit `defaults.py` (or override fields in the drafted plan) — do **not** hardcode
device policy in the agent runtime.

## Plan fields the human must review

Stored under `session.json` → `draft_spec` / frozen `spec`（可执行）与 `intent`（语义说明）：

- `objective.primary_metric` / `higher_is_better`
- `whitelist` (subset of project whitelist from `patrol.project.yaml`)
- `seed` (initial overrides)
- `gpus`
- `project_root` (directory with `patrol.project.yaml`)
- `hardware` / `explore` / `budgets` (if non-default)

`proposal_notes` 在 `intent` 中，不进入 runner。

## Runtime

After `patrol plan approve`（或 `supervise start --approve`），可执行契约冻结到 `session.json` 的 `spec.experiment`。  
**人审字段不可变**：`whitelist` / `objective` / `gpus` / `seed` / `project_root` 在 approve 后不可再经 `plan revise` 改写；探索只走 `patrol_enqueue`（白名单内 overrides）。扩白名单须新 session 并重新人审。

每个 wake：`build_campaign_spec` → Engine tick（普通模式**不**重写 campaign yaml；debug 可导出 `debug/campaign.from_plan.yaml`）。

热状态：`runtime.json`。决策与进度：`journal.jsonl`（`trial` / `run_progress` / `think`）。

- Empty `gpus` = share idle pool for this Linux user; other users' cards are excluded.
- Explore via `patrol_enqueue` must aim to beat baseline/global best; same-direction
  consecutive regressions ≥3 → `direction_exhausted` (change knobs).
- Enqueue is single-factor vs seed/defaults (no parent-override merge). Queued siblings stay queued;
  cancel invalid queued runs with `patrol_queue_cancel`.
- Briefing includes the Original brief and a queued list (run_id / overrides / parent).
- Optional ops env overrides: `PATROL_GPU_*`, `PATROL_MAX_QUEUE_DEPTH` (take precedence when set).
