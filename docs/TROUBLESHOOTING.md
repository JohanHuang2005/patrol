# Troubleshooting

## Run stuck at `await_gpu`

**Symptom**: `status.md` shows `next=await_gpu`, `launched_runs=0`, note `no idle GPU in allowlist`.

**Causes**:
- All GPUs busy or fail idle heuristic (util/mem/procs).
- Empty `gpus` allowlist scans all cards; none pass `gpu.is_idle`.

**Actions**:
1. Check GPU table in `status.md`.
2. Tune env (see [DEPLOY.md](DEPLOY.md#gpu-策略)):
   - `AEA_GPU_IDLE_MEM_MB` (default 8000)
   - `AEA_GPU_IDLE_UTIL` (default 50)
   - `AEA_GPU_IDLE_MIN_FREE_MB` (default 4000)
3. Pin cards: revise plan / NL `gpu 0` before approve.
4. Dry run: NL `干跑` / `dry_launch true` — no real GPU needed.

## Enqueue backpressure / stale queue

**Symptom**: Many `queued` runs with `await_gpu`, Pi keeps enqueueing, configs feel outdated vs latest `done` runs.

**Design**:
- Queue depth capped at `AEA_MAX_QUEUE_DEPTH` (default `max(2, 2×GPU allowlist size)`). When full, `aea_enqueue` returns skip reason `queue_backpressure`.
- New enqueue from the same parent **replaces** its pending queued siblings (status `skipped`, reason `superseded_by_new_enqueue_from:…`). Latest Pi hypothesis wins; already-running children are untouched.

**Actions**:
1. Check ops digest: `queue_len`, `queue_capacity`, `enqueue_backpressure`.
2. If backpressure, wait for tick to launch or runs to finish before more enqueue.
3. Tune `AEA_MAX_QUEUE_DEPTH` if you want more parallel pending configs per GPU slot.

## Pi patrol timeout

**Symptom**: `transcript.jsonl` event `pi_timeout`; `patrol.log` incomplete.

**Actions**:
1. Increase `AEA_PI_TIMEOUT_SEC` (default 600).
2. Run tick without Pi: `aea run tick --session <id>` (no `--pi`).
3. Check `scripts/pi.sh` and local LLM reachability.

## `aea enqueue` rejected

**Symptom**: CLI returns `ok: false`, hint `check decisions.jsonl`.

**Common reasons** (`decisions.jsonl`):
- `no_whitelist_overrides` — key not in explore whitelist.
- `already_explored` — duplicate override set from same parent.
- `max_llm_calls` / `max_runs` — budget exhausted.

**Actions**:
1. Read `decisions.jsonl` for exact reason.
2. Expand whitelist: `aea plan revise --session <id> --text "也探索 batch_size"` (auto if in project contract).
3. Wait for GPU — enqueue respects queue depth; only launch needs idle GPU.

## `token_usage_summary.json` missing or empty

**Expected**: File exists after any `run tick` or `report`; zeros if no Pi patrol yet.

**If missing**: upgrade to current AEA; run `aea report --session <id>`.

**Backfill**: `aea token sync --session <id>`.

## Resume after stop

```bash
aea run stop --session <id>
aea run resume --session <id>          # background daemon
aea run resume --session <id> --foreground --no-pi
```

Refuses `drafting` sessions. Clears `STOP` flag; restarts daemon if not already running.

## Attach existing run

```bash
aea attach --session <id> --run-dir /path/to/examples/foo/runs/my_run --gpu 0
```

Then enqueue explore from attach run (requires `seed_queue` or prior launch block on parent).

## Plan approve fails

- `project_root` missing — include `examples/<name>` in NL.
- Empty whitelist — check `aea.project.yaml` and NL knob mentions.

## Tests / smoke

```bash
python3 -m pip install -e ".[dev]"
pytest -q
./scripts/aea.sh plan start --text "监督 examples/toy_project，干跑，提高 score" --skill experiment
```
