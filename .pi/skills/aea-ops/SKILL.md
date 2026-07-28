---
name: aea-ops
description: AEA lab skills for the Pi agent — monitor, launch, enqueue. Humans start via scripts/run.sh.
---

# AEA Ops (Pi skills)

## Model

- **Human start (only):** `./scripts/run.sh <campaign.yaml>`
- Timer wakes **Pi** every `patrol.interval_sec` (ops tick first, then Pi).
- **AEA** skills: `aea_tick`, `aea_enqueue`, `aea_status`, `aea_gpu`.
- Busy lock: `records/<campaign>/pi_agent.lock` → skip wake.
- **LLM:** local-8012 only — `gpt-5.4-mini` / `localllm-big` / `qwen-a800-big` / `gpt-5.4-qwen-a800`. No Copilot.
- Local LLM concurrency ≤ 4. Prefer filling **all idle allowlisted GPUs** with parallel runs.

## In a Pi session

1. Read `records/<campaign>/status.md` (and run metrics if needed).
2. If runs finished / stalled / plateaued / failed: decide whitelist overrides.
3. You may `aea_enqueue` **multiple** variants in one wake (up to idle GPUs / `max_new_variants_per_tick`).
4. Call `aea_tick` to launch queued work on idle GPUs.
5. Dialogue → `llm_chat.log`; token stats → `token_usage.jsonl` / `token_usage_summary.json`.

## Hard rules

- Whitelist-only config changes via `aea_enqueue`.
- **Never edit `campaigns/*.yaml` budgets** (`max_runs` / `max_llm_calls` / `max_wall_hours`).
  These are human-owned and **frozen into `state.json` at campaign start**; YAML edits are ignored for enforcement.
- New attempt = new run dir; do not kill mid-train.
- Do not tell humans to use `aea tick` as the start command — that is ops-only.
- Do not select Copilot / non-local models.
