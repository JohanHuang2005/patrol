# AEA Architecture

## Overview

AEA（auto-experiment-agentic）将 **自然语言计划 → 人工批准 → 周期性值班 → 审计报告** 串成一条监督任务（session）流水线。一次监督任务对应 `records/<session_id>/` 目录；内部运行规格由 `campaign.from_plan.yaml` 物化（用户无需直接编辑）。

## Layer diagram

```mermaid
flowchart TB
  subgraph user [User]
    NL[Natural language]
    Approve[plan approve]
  end
  subgraph aea [AEA Python]
    Plan[plan.py]
    Session[SessionStore]
    Skill[skills/experiment]
    Engine[engine.py]
    Adapter[GenericAdapter]
    Monitor[monitor.py]
    Guard[guardrails.py]
  end
  subgraph pi [Pi optional]
    Patrol[Patrol LLM]
    Tools[aea_* tools]
  end
  subgraph project [Experiment project]
    Contract[aea.project.yaml]
    Runs[runs/run_id/]
  end

  NL --> Plan
  Plan --> Session
  Approve --> Session
  Session --> Skill
  Skill --> Engine
  Engine --> Adapter
  Adapter --> Runs
  Monitor --> Runs
  Patrol --> Tools
  Tools --> Plan
  Tools --> Engine
  Guard --> Plan
  Guard --> Engine
  Contract --> Adapter
```

## Component roles

| Layer | Module | Responsibility |
|-------|--------|----------------|
| Plan | `plan.py` | NL → draft plan; approve freezes config |
| Session | `session.py` | `records/<session_id>/` layout, meta, schedule |
| Skill | `skills/experiment/` | Materialize campaign yaml; `on_tick` → Engine |
| Engine | `engine.py` | Monitor runs, launch queue, **no built-in LLM explore** |
| Adapter | `adapters/generic.py` | Launch via contract; write `run_manifest.json` |
| Monitor | `monitor.py` | Read `metrics.jsonl`, infer done/failed/stalled |
| Guardrails | `guardrails.py` | Whitelist-only overrides; project boundary |
| Pi | `.pi/extensions/aea/` | Patrol decisions via `aea_enqueue` / `aea_plan_revise` |

## Audit trail (`records/<session_id>/`)

Lean layout for **new** sessions (old sessions remain readable):

| File | Purpose |
|------|---------|
| `meta.json` | Session status, wakeups, Beijing-time created/updated |
| `plan.json` / `plan.md` | Approved plan snapshot |
| `campaign.from_plan.yaml` | Internal run spec (frozen at approve) |
| `state.json` | Runs (id/status/gpu/metrics/started/finished CST), queue, frozen budgets, explore_dirs |
| `events.jsonl` | Unified tick / decision / transcript / change events (Beijing `ts_cst`) |
| `status.md` | Human-readable latest snapshot (from state + GPUs) |
| `decisions.jsonl` | Enqueue skip/reject audit (dual-write; also in events) |
| `report.md` | On-demand via `aea report` (includes run×metric comparison table) |
| `token_usage_summary.json` | Token totals after tick/report |

Optional / verbose (`AEA_VERBOSE_RECORDS=1`): `ticks.jsonl`, `transcript.jsonl`, `changes/`, bulky summaries.
Rolling: `think/patrol_briefing_*.md` keeps last `AEA_KEEP_THINK` (default 5).
Patrol ops digest includes `explore_history` (prior trial configs → metric/outcome/hypothesis)
so Pi can condition new enqueues on what already failed or worked.

Cleanup: `aea records cleanup` (dry-run by default; never deletes `running` sessions).

### GPU ownership

- Boundary is **this Linux user vs others** (`AEA_GPU_OWNER_USER`, default login/`USER`).
- GPUs with other users' compute apps → `excluded_other_user`, never launched on.
- Empty `gpus` = share idle pool among this user's sessions (not one-session-one-card lock).

### Explore constraints

- Same override-key **direction** with ≥3 consecutive primary-metric regressions → enqueue skip `direction_exhausted`.
- Absurd numeric overrides rejected via sanity bounds (`sanity_bounds:…`).

## Config change channels (guardrails)

1. **Running explore**: `aea enqueue --override key=value` — keys must be in explore whitelist; subject to direction/sanity checks.
2. **Whitelist expansion**: `aea plan revise` while `status=running` — new keys auto-applied if ⊆ `project_whitelist_full`; logged to events (or `changes/` if verbose).
3. **Patrol mode**: Pi sets `AEA_PATROL=1` + `AEA_PROJECT_ROOT`; file read sandboxed to project root.

No other path should mutate training hyperparameters.

## Timezone

User-visible times (`status.md`, `report.md`, events, meta CST fields) use **Asia/Shanghai** (`YYYY-MM-DD HH:mm:ss CST`). Internal fields may keep unix epoch.
