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

| File | Purpose |
|------|---------|
| `plan.json` / `plan.md` | Approved plan snapshot |
| `campaign.from_plan.yaml` | Internal run spec (frozen at approve) |
| `state.json` | Run queue, metrics snapshots, frozen budgets |
| `ticks.jsonl` | Per-tick GPU/actions log |
| `decisions.jsonl` | Pi enqueue/skip/reject audit |
| `transcript.jsonl` | Session events |
| `changes/` | Plan/tick/whitelist_expand snapshots |
| `token_usage_summary.json` | Always present after tick/report |

## Config change channels (guardrails)

1. **Running explore**: `aea enqueue --override key=value` — keys must be in explore whitelist.
2. **Whitelist expansion**: `aea plan revise` while `status=running` — new keys auto-applied if ⊆ `project_whitelist_full`; logged to `changes/`.
3. **Patrol mode**: Pi sets `AEA_PATROL=1` + `AEA_PROJECT_ROOT`; file read sandboxed to project root.

No other path should mutate training hyperparameters.
