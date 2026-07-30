---
name: aea-ops
description: AEA NL session tools for Pi — plan, approve, run, report.
---

# AEA ops (Pi)

Supported tools only:

- `aea_plan_start` / `aea_plan_revise` / `aea_plan_approve` / `aea_plan_get`
- `aea_run_tick` / `aea_report` / `aea_skills`

Flow: draft plan → **show human the whitelist/objective/seed** → approve → tick/daemon.

GPU: empty `gpus` means any idle card (not pinned). Only set `gpus=[…]` to restrict.

Do **not** use removed paths (`aea tick --campaign`, `run.sh campaigns/…`, MCP server, `start_long_campaigns.sh`).
