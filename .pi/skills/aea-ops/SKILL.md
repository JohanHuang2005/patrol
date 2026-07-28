---
name: aea-ops
description: AEA NL session tools for Pi — plan, approve, run, report.
---

# AEA ops (Pi)

Supported tools only:

- `aea_plan_start` / `aea_plan_revise` / `aea_plan_approve` / `aea_plan_get`
- `aea_run_tick` / `aea_report` / `aea_skills`

Flow: draft plan → **show human the whitelist/objective/seed** → approve → tick.

Do **not** use removed legacy commands (`aea tick --campaign`, `run.sh campaigns/...`).
