---
name: aea-ops
description: AEA NL session tools for Pi — plan, approve, run, enqueue, report.
---

# AEA ops (Pi)

**Outer agents (Cursor/Codex/Claude):** use project skill `.cursor/skills/aea-caller` with intents `start` / `report` / `stop` only. This `aea-ops` skill is the **inner** Pi patrol/ops surface.

Supported tools:

- Drafting (pre-approve): `aea_plan_start` / `aea_plan_revise` / `aea_plan_approve` / `aea_plan_get`
- Patrol (post-approve): `aea_enqueue` / `aea_update_hardware` / `aea_report` / `aea_plan_get`（只读契约）
- Other: `aea_run_tick` / `aea_skills`

Flow: draft plan → **show human the whitelist/objective/seed** → approve → tick/daemon.

One **supervision task** = one session under `records/<session_id>/`
(`session.json` + `runtime.json` + `journal.jsonl`; progress via `aea_report` / `report.md`).

## Explore / patrol

- **Read `explore_history` in the briefing** before enqueue: prior trial overrides / `effective` configs, primary metric, Δ vs baseline, outcome, and hypothesis.
- Prefer `aea_enqueue` **from `explore_history.global_best`** (or baseline if best is still baseline). `await_pi` is a nudge, not a requirement to fork a worse parent.
- Do **not** repeat override sets that already failed or regressed vs baseline; interpret knobs relative to `baseline.effective`.
- **Aim to beat baseline / global best** on the primary metric (higher or lower per objective).
- If ops digest lists `direction_exhausted`, **change knobs/logic** — do not keep tweaking the same key set. Skip reason `direction_exhausted` means ≥3 consecutive regressions on that direction.
- Avoid absurd values (e.g. `batch_size=70000`); sanity bounds reject them (`sanity_bounds:…`).
- **After approve, human-reviewed fields are immutable** (`whitelist`, `objective`, `gpus`, `seed`, `project_root`). Do **not** call `aea_plan_revise` on patrol.
- **Config exploration MUST use `aea_enqueue`** (whitelist overrides only) — never shell-edit training configs, never expand whitelist mid-run.
- If a knob is missing from the approved whitelist, stay within whitelist or ask the human to start a **new session** (re-approve). Do not revise an approved plan.
- Enqueue when `queue_len < queue_capacity` (ops digest). Backpressure when full — wait for launch/completion.
- New enqueue from the same parent replaces its **pending queued** siblings (latest hypothesis wins).
- Do not call `aea_run_tick` with `pi=true` from inside a Pi patrol (recursion).

## GPU packing (adaptive)

- Default `max_jobs_per_gpu=1` (one job per card) for the first wave so you can observe steady `used_gpu_memory_mb`.
- Ops digest includes `hardware`, `gpu_table`, `packable_gpus`, and per-running-run `used_gpu_memory_mb`.
- After stable samples: call `aea_update_hardware` with `launch_reserve_mb ≈ need_mb * 1.2–1.5`, then raise `max_jobs_per_gpu` (or set `null` for memory-only packing). Tune `idle_min_free_mb` if needed.
- Empty `gpus` means any idle card available to this Linux user. Cards with **other users'** compute apps are auto-excluded.
- `gpu N` in NL is a preferred/restricted subset — still excluded if another user occupies that card.

Do **not** use removed paths (`aea tick --campaign`, `run.sh campaigns/…`, MCP server, `start_long_campaigns.sh`).
