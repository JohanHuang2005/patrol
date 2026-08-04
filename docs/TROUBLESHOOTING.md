# Troubleshooting

## Run stuck at `await_gpu`

**Symptom**: `status.md` shows `next=await_gpu`, `launched_runs=0`, note `no idle GPU in allowlist`.

**Causes**:
- All GPUs busy or fail idle heuristic (util/mem/procs).
- Cards listed under `excluded_other_user` (other Linux users' compute apps) — AEA will never launch there.
- Empty `gpus` allowlist scans usable cards for **this user**; none pass `gpu.is_idle`.

**Actions**:
1. Check GPU table + `excluded_other_user` in `status.md`.
2. Prefer editing skill defaults (`src/aea/skills/experiment/defaults.py` → `DEFAULT_HARDWARE`)
   or the session plan `hardware` block; optional env overrides (see [DEPLOY.md](DEPLOY.md)):
   - `AEA_GPU_IDLE_MEM_MB` / `AEA_GPU_IDLE_UTIL` / `AEA_GPU_IDLE_MIN_FREE_MB`
   - `AEA_GPU_OWNER_USER` if login detection is wrong
3. Prefer subset: NL `gpu 0` before approve (still excluded if other user occupies it).
4. Dry run: NL `干跑` / `dry_launch true` — no real GPU needed.

## Enqueue backpressure / stale queue

**Symptom**: Many `queued` runs with `await_gpu`, Pi keeps enqueueing, configs feel outdated vs latest `done` runs.

**Design**:
- Queue depth from skill `hardware.max_queue_depth` (or `max(2, 2×GPU)`); optional `AEA_MAX_QUEUE_DEPTH` env override. When full, `aea_enqueue` returns skip reason `queue_backpressure`.
- New enqueue from the same parent **replaces** its pending queued siblings (status `skipped`, reason `superseded_by_new_enqueue_from:…`). Latest Pi hypothesis wins; already-running children are untouched.

**Actions**:
1. Check ops digest: `queue_len`, `queue_capacity`, `enqueue_backpressure`.
2. If backpressure, wait for tick to launch or runs to finish before more enqueue.
3. Tune `AEA_MAX_QUEUE_DEPTH` if you want more parallel pending configs per GPU slot.

## File name too long (run_dir / variant chain)

**Symptom**: `patrol.log` shows `tick_error` / `[Errno 36] File name too long` when creating `examples/*/runs/...`.

**Cause**: Old explore logic appended `_e{timestamp}` to the parent `variant` each enqueue, so `run_dir` grew without bound.

**Fix (v0.2+)**: `src/aea/naming.py` — each explore gets a **short hash variant** (`x` + 8 hex from overrides), never chains parent names; `run_dir` basename capped (~180 chars).

**Actions**:
1. Pull latest code before resuming long campaigns.
2. Old sessions with long queued run_ids may need a fresh plan/session to continue explore.

## Stalled false positive / false negative

**Symptom**: Run marked `stalled` while training is still writing logs (false positive), or stays `running` while hung with frozen logs (false negative).

**Current rule** (`monitor.py`):
- `quiet`: only metrics stale ≥ `quiet_sec` (process may still be alive).
- `stalled`: metrics **and** filesystem activity (`train.log` / `metrics.jsonl` / `status.json` mtime) both stale ≥ `stall_sec`.
- If activity resumes after a false stall, status recovers to `running`.

**Actions**:
1. Tune `explore.quiet_sec` / `explore.stall_sec` in campaign / plan if epochs are naturally long.
2. Ensure the training script keeps appending to `train.log` or `metrics.jsonl` during long steps.

## Pi patrol timeout

**Symptom**: `transcript.jsonl` event `pi_timeout`; `patrol.log` incomplete.

**Actions**:
1. Increase `AEA_PI_TIMEOUT_SEC` (default 600).
2. Run tick without Pi: `aea run tick --session <id>` (no `--pi`).
3. Check `scripts/pi.sh` and local LLM reachability.

## `aea enqueue` rejected

**Symptom**: CLI returns `ok: false`, hint `check decisions.jsonl` / `events.jsonl`.

**Common reasons** (`decisions.jsonl`):
- `no_whitelist_overrides` — key not in explore whitelist.
- `already_explored` — duplicate override set from same parent.
- `direction_exhausted` — same override-key direction worsened primary metric ≥3 times; **change knobs/logic**.
- `sanity_bounds:…` — absurd numeric value (e.g. huge `batch_size`).
- `max_llm_calls` / `max_runs` — budget exhausted.
- `queue_backpressure:…` — too many pending queued launches.

**Actions**:
1. Read `decisions.jsonl` or `events.jsonl` for exact reason.
2. If `direction_exhausted`, enqueue a **different key set** (see ops digest `direction_exhausted` / briefing 换方向).
3. Check briefing `explore_history`: avoid repeating overrides that already `failed` / `worse`; fork from `global_best`.
4. Expand whitelist: `aea plan revise --session <id> --text "也探索 batch_size"` (auto if in project contract).
5. Wait for GPU — enqueue respects queue depth; only launch needs idle GPU.

## Records 目录膨胀

**Symptom**: `records/<session>/` 文件过多 / `patrol.log` 过大。

**Actions**:
```bash
aea records cleanup                 # dry-run
aea records cleanup --apply         # 删除过期/失败/dry session；裁剪日志
```
默认不碰 `running` session。新 session 默认写精简布局（`events.jsonl` + `status.md` 等）；旧 session 仍可 `report` / `status`。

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
