---
name: aea-ops
description: AEA NL session tools for Pi — plan, approve, run, enqueue, report.
---

# AEA ops (Pi)

Supported tools:

- `aea_plan_start` / `aea_plan_revise` / `aea_plan_approve` / `aea_plan_get`
- `aea_run_tick` / `aea_enqueue` / `aea_report` / `aea_skills`

Flow: draft plan → **show human the whitelist/objective/seed** → approve → tick/daemon.

One **supervision task** = one session under `records/<session_id>/`.

## Explore / patrol

- When `next=await_pi`, call `aea_enqueue` with whitelist overrides from that parent.
- **Config changes MUST use `aea_enqueue` or `aea_plan_revise`** — never shell-edit training configs.
- If a knob is missing from whitelist, call `aea_plan_revise` to expand (auto if ⊆ project contract).
- Enqueue when `queue_len < queue_capacity` (ops digest). Backpressure when full — wait for launch/completion.
- New enqueue from the same parent replaces its **pending queued** siblings (latest hypothesis wins).
- Do not call `aea_run_tick` with `pi=true` from inside a Pi patrol (recursion).

GPU: empty `gpus` means any idle card (not pinned). Only set `gpus=[…]` to restrict.

Do **not** use removed paths (`aea tick --campaign`, `run.sh campaigns/…`, MCP server, `start_long_campaigns.sh`).
