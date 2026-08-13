# patrol Architecture

> 用户总入口：[../README.md](../README.md)。本文面向**理解内部结构**的读者；日常监督实验不必先读完。

## Overview

patrol 将 **自然语言计划 → 人工批准 → 周期性值班 → 审计报告** 串成一条监督任务（session）流水线。一次监督任务对应 `records/<session_id>/` 目录。

外层（Cursor / Codex / Claude）经 `.cursor/skills/patrol-caller` 使用三意图 **start / report / stop**；可执行契约冻结在 `session.json` 的 `spec`，Engine 内存构造 `CampaignSpec`（普通模式不写 campaign yaml）。

Skill 发现：内置 `src/patrol/skills/*/skill.py` + 外部根（`PATROL_SKILL_PATHS`、`~/.patrol/skills/`、CLI `--skill-path`）。同名外部 skill **覆盖**内置。`supervise start --skill NAME` 可显式绑定。`objective.secondary_metrics` 仅展示/briefing；排序仍用 primary。

Records：用户日常看 `report.md`。`normal` 仍写最小 `session.json`/`runtime.json`，journal 仅保留少量 `trial`/`spec_revise`；完整 `journal.jsonl` / `debug/` 仅 `records_mode=debug`。

## Layer diagram

```mermaid
flowchart TB
  subgraph user [User]
    NL[Natural language]
    Approve[plan approve]
  end
  subgraph patrolPkg [patrol Python]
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
    Tools[patrol_* tools]
  end
  subgraph project [Experiment project]
    Contract[patrol.project.yaml]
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
| Caller | `.cursor/skills/patrol-caller` | Outer start / report / stop for Cursor/Codex/Claude |
| Plan | `plan.py` | NL → draft; approve freezes `session.json` `spec` |
| Session | `session.py` | `session.json` / `runtime.json` / `journal.jsonl` SSOT |
| Skill | `skills/experiment/` | **Owns** hardware/sanity/explore/budget defaults; `build_campaign_spec`; `on_tick` → Engine |
| Engine | `engine.py` | Monitor runs, launch queue; policy from in-memory CampaignSpec |
| Adapter | `adapters/generic.py` | Launch via contract; write `run_manifest.json` |
| Monitor | `monitor.py` | Read `metrics.jsonl`, infer done/failed/stalled |
| Guardrails | `guardrails.py` | Whitelist-only overrides; project boundary via skill capability |
| Pi | `.pi/extensions/patrol/` + `patrol-ops` | Inner patrol via `patrol_enqueue` (approved whitelist only) |

### Skill vs agent vs project

```
Skill     = device + supervision policy (hardware, sanity, explore, budgets) + draft heuristics
Project   = patrol.project.yaml (launch, metric, whitelist) + training scripts
Agent     = session lifecycle, engine, GPU query mechanism, guardrail enforcement
```

Skills are auto-discovered (`skills/*/skill.py`) and looked up by **capability**
(`project_root`, `campaign`, `explore_supervision`, …), not hard-coded names.

### Isolated Agent-enabled Skills

Ordinary and existing Skills keep the runtime above. An external Skill can opt into the generic
isolated Agent seam with `SkillInfo.agent_enabled=True`. Approval then creates an immutable
`agent_lock` in `session.json` containing the selected configs, resolved trusted sources, a bounded
manifest of the small Skill package, Agent settings, static schedule settings, and budgets.

Every tick checks terminal state and budgets, verifies the frozen files before executing Skill code,
runs deterministic `on_tick`, and accepts the optional `agent_decision` invoke/skip result. A Pi wake
is a fresh bounded process with global/default resources, built-in tools, and context discovery
disabled; only the frozen Skill instructions and extension are passed explicitly. Instructions and
briefing share one byte bound. `ToolSpec` is labeled non-executable metadata in the briefing. Pi JSON events expose extension tool failures to the same bounded
failure policy. Consecutive Skill/Pi failures are counted, back off within the
approved schedule, and stop at the approved threshold.

External mutations and `stop` use the empty per-Session `action.lock`. Stop publishes `STOP` before
waiting on that lock, so an already-linearized mutation may finish but no mutation begins after stop
returns until explicit resume. Resume refuses while the old daemon is still terminating. The lock
contains no Task or Job state.

### Optional Codex Bridge sidecar

`patrol-codex` is outside the Session engine. It starts one loopback App Server, one attached TUI,
and one Bridge for that server. A random endpoint and random connection ID identify the invocation;
A Session created from that Codex freezes endpoint + connection ID + exact thread UUID immediately.
The Bridge only reads Sessions with that exact triple, so parallel TUI windows cannot cross-route.
Completion creates one informational turn. For a hard problem, Codex returns a bounded `continue`
or `wait_user` decision that the requesting Skill consumes once.
The Bridge changes no Session or Job state and never becomes a scheduler.

The older explicit `patrol-codex-bridge --thread ...` adapter remains available for an unattended
thread, but it cannot share the active TUI writer. The default `patrol-codex` path uses App Server
JSON-RPC directly and therefore shares the already-open conversation.

The separation is deliberate: the default three-intent workflow has no notification process,
records, Codex dependency, or model/provider override. See [CODEX_BRIDGE.md](CODEX_BRIDGE.md).

Optional `agent_defaults()` and `review_summary()` hooks let that Skill propose frozen Agent settings
and add a short authorization block to the existing draft review. They do not add commands or give
the core knowledge of the Skill's business boundary.

This is a generic loading and lifecycle seam. Infrastructure-specific commands and safety policy
belong in the external Skill, not in `src/patrol/`.

## Audit trail (`records/<session_id>/`)

Records layout (pinned `records_mode` at create; no legacy file-name compat):

| File | Purpose |
|------|---------|
| `session.json` | brief, meta, schedule, **intent** (semantic), `draft_spec` / frozen **spec** (executable), `records_mode` |
| `runtime.json` | Engine hot state: runs, queue, frozen budgets, explore_dirs |
| `journal.jsonl` | Incremental only: `lifecycle` / `spec_revise` / `trial` / `run_progress` / `think` |
| `report.md` | On-demand via `patrol report` / `patrol supervise report` (progress + results) |
| `notifications/` | Optional Bridge events, receipts, one-shot responses, and target binding |

`status.md` / `plan.md` are **not** persisted (render on demand).  
Debug mode (`records_mode=debug` or create-time `PATROL_RECORDS_MODE=debug`): extra `debug/` (ticks, token usage, patrol.log, briefings). Replaces `PATROL_VERBOSE_RECORDS`.

Coordination artifact: empty `action.lock` serializes stop/resume with external Skill mutations. It is
not part of the SSOT and contains no state.

Outer agents (Cursor/Codex/Claude) should use `.cursor/skills/patrol-caller` intents: **start / report / stop**.

Patrol ops digest includes `explore_history` (prior trial configs → metric/outcome/hypothesis)
so Pi can condition new enqueues on what already failed or worked.

Cleanup: `patrol records cleanup` (dry-run by default; never deletes `running` sessions).

### GPU ownership & packing

- Idle / packing thresholds default from **experiment skill** (`hardware` in frozen `spec` → in-memory CampaignSpec):
  - `idle_min_free_mb` — free memory required before another launch
  - `launch_reserve_mb` — per-launch reservation until nvidia-smi catches up
  - `max_jobs_per_gpu` — session concurrent jobs per card (default `1` for a conservative first wave; patrol may raise)
- Boundary is **this Linux user vs others** (`PATROL_GPU_OWNER_USER`, default login/`USER`).
- Optional ops env overrides: `PATROL_GPU_*`, `PATROL_MAX_QUEUE_DEPTH` (when set, override skill values).
- GPUs with other users' compute apps → `excluded_other_user`, never launched on.
- Empty `gpus` = share idle pool among this user's sessions.
- Same session may **pack multiple jobs on one GPU** when free memory and `max_jobs_per_gpu` allow (not a hard one-job-per-card lock).
- Human-reviewed fields stay frozen after approve; **hardware packing knobs** may be updated at runtime via `patrol update-hardware` / patrol `patrol_update_hardware`.

### Explore constraints

- Same override-key **direction** with ≥3 consecutive primary-metric regressions → enqueue skip `direction_exhausted`.
- Absurd numeric overrides rejected via skill-owned sanity bounds materialized into campaign (`sanity_bounds:…`).

## Config change channels (guardrails)

1. **Pre-approve drafting**: `patrol plan revise` may freely edit human-reviewed fields (`whitelist`, `objective`, `gpus`, `seed`, `project_root`).
2. **After approve (immutable contract)**: those fields are frozen in `session.json` `spec`. Mid-run `plan revise` cannot change them (attempts are ignored and logged). Expanding the whitelist requires a **new session** / human re-approve before run.
3. **Running explore**: `patrol enqueue --override key=value` — keys must be in the **approved** explore whitelist; subject to direction/sanity checks. This is the only hyperparameter channel on patrol.
4. **Packing knobs (unlocked)**: `patrol update-hardware` / patrol `patrol_update_hardware` may tune `idle_min_free_mb` / `launch_reserve_mb` / `max_jobs_per_gpu` (etc.) without touching the human-reviewed contract.
5. **Patrol mode**: Pi sets `PATROL_MODE=1` + `PATROL_PROJECT_ROOT`; file I/O sandboxed to project root; `patrol_plan_revise` is not in the patrol tool set.

No other path should mutate training hyperparameters.

## Timezone

User-visible times (`report.md`, `journal.jsonl` `ts_cst`, `session.json` CST fields) use **`PATROL_TZ`** (default `Asia/Shanghai`, labeled `CST` when default). Internal fields may keep unix epoch.
