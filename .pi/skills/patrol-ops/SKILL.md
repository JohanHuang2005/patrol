---
name: patrol-ops
description: patrol NL session tools for Pi — plan, approve, run, enqueue, report.
---

# patrol ops (Pi)

> 外层用户请用 [patrol-caller](../../.cursor/skills/patrol-caller/SKILL.md)（start/report/stop）。总入口：[../../README.md](../../README.md)。

**Outer agents (Cursor/Codex/Claude):** use project skill `.cursor/skills/patrol-caller` with intents `start` / `report` / `stop` only. This `patrol-ops` skill is the **inner** Pi patrol/ops surface.

This global Skill and `.pi/extensions/patrol` serve the existing built-in experiment path. An
external `agent_enabled=True` Skill runs in a fresh isolated Pi process instead: globals, default
Skills, context files, and builtin tools are disabled, and only its approved `SKILL.md` plus optional
`pi/index.ts` are loaded. Do not assume the tools below exist in that isolated process.

Sessions may bind **built-in** skills (`experiment`, `download`) or **customer** skills discovered via `PATROL_SKILL_PATHS` / `--skill-path` / `~/.patrol/skills/`. Respect the frozen `spec` for whichever skill was approved.
For Agent-enabled customer Skills, `stop` and external mutations are serialized by Patrol; never bypass the Session action boundary.

Supported tools:

- Drafting (pre-approve): `patrol_plan_start` / `patrol_plan_revise` / `patrol_plan_approve` / `patrol_plan_get`
- Patrol (post-approve): `patrol_enqueue` / `patrol_update_hardware` / `patrol_report` / `patrol_plan_get`（只读契约）
- Other: `patrol_run_tick` / `patrol_skills`

Flow: draft plan → **show human a short review** (skill source / whitelist / objective / seed) → approve → tick/daemon.

One **supervision task** = one session under `records/<session_id>/`
(`session.json` + `runtime.json`; progress via `patrol_report` / `report.md`). Journal detail is **debug-only**.
An optional outer Codex Bridge may add `notifications/`. A selected Skill may own its Codex request
and one-shot reply; this global inner Pi does not manage or interpret them.

## Explore / patrol

- **Read `explore_history` in the briefing** before enqueue when present.
- Prefer enqueue from a strong parent (often `global_best` or baseline), but choose based on evidence — not a hard rule.
- Do **not** repeat override sets that already failed or regressed vs baseline.
- **Aim to beat baseline / global best** on the primary metric; secondary metrics are for context/reporting.
- If ops digest lists `direction_exhausted`, change knobs/logic.
- Avoid absurd values; sanity bounds may reject them.
- **After approve, human-reviewed fields are immutable** (`whitelist`, `objective`, `gpus`, `seed`, `project_root`). Do **not** call `patrol_plan_revise` on patrol.
- **Config exploration MUST use `patrol_enqueue`** (whitelist overrides only).
- If a knob is missing from the approved whitelist, stay within whitelist or ask the human to start a **new session**.
- Enqueue when `queue_len < queue_capacity`. Backpressure when full.
- Do not call `patrol_run_tick` with `pi=true` from inside a Pi patrol (recursion).

## GPU packing (adaptive)

- Default first wave is often one job per GPU; after observing memory, `patrol_update_hardware` may raise packing.
- Empty `gpus` means any idle card available to this Linux user. Other users' cards are excluded.

Do **not** use removed paths (`patrol tick --campaign`, `run.sh campaigns/…`, MCP server, `start_long_campaigns.sh`).
