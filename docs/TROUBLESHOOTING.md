# Troubleshooting

> 用户总入口：[../README.md](../README.md)。本文是**出问题时**查。  
> 装机 / GPU 默认策略：[DEPLOY.md](DEPLOY.md)。契约写错：[CONTRACT.md](CONTRACT.md)。

## 我该看哪个文件？

| 症状 | 先看 |
|------|------|
| 进度 / 指标 | `supervise report` → **`report.md`** |
| 没卡 / packing | 报告里的 GPU 摘要；必要时 `--records-mode debug` |
| enqueue 被拒 | 报告 / debug 的 skip reason；whitelist 是否已批准 |
| 要完整审计 | 用 debug 模式重开 session，再看 `journal.jsonl` / `debug/` |

普通用户**不必**打开 `session.json`。

## Run stuck at `await_gpu`

**Symptom**: `patrol supervise report` / ops digest shows `next=await_gpu`, `launched_runs=0`, note `no idle GPU` / `no packable GPU in allowlist`.

**Causes**:
- All GPUs busy or fail free-mem / `max_jobs_per_gpu` packing (default first wave: one job per card).
- Cards listed under `excluded_other_user` (other Linux users' compute apps) — patrol will never launch there.
- Empty `gpus` allowlist scans usable cards for **this user**; none pass packing checks.

**Actions**:
1. Check `gpu_table` / `packable_gpus` / `excluded_other_user` in report / briefing ops digest（`runtime.json` 为热状态 SSOT；`status.md` 不再落盘）。
2. Prefer editing skill defaults (`src/patrol/skills/experiment/defaults.py` → `DEFAULT_HARDWARE`)
   or runtime packing via `patrol update-hardware` / patrol `patrol_update_hardware` (does **not** touch whitelist):
   - `idle_min_free_mb` / `launch_reserve_mb` / `max_jobs_per_gpu`
   - optional env: `PATROL_GPU_IDLE_MEM_MB` / `PATROL_GPU_IDLE_UTIL` / `PATROL_GPU_IDLE_MIN_FREE_MB`
   - `PATROL_GPU_OWNER_USER` if login detection is wrong
3. Prefer subset: NL `gpu 0` before approve (still excluded if other user occupies it).
4. Dry run: NL `干跑` / `dry_launch true` — no real GPU needed.

## Enqueue backpressure / stale queue

**Symptom**: Many `queued` runs with `await_gpu`, Pi keeps enqueueing, configs feel outdated vs latest `done` runs.

**Design**:
- Queue depth from skill `hardware.max_queue_depth` (or `max(2, 2×GPU)`); optional `PATROL_MAX_QUEUE_DEPTH` env override. When full, `patrol_enqueue` returns skip reason `queue_backpressure`.
- New enqueue from the same parent **replaces** its pending queued siblings (status `skipped`, reason `superseded_by_new_enqueue_from:…`). Latest Pi hypothesis wins; already-running children are untouched.

**Actions**:
1. Check ops digest: `queue_len`, `queue_capacity`, `enqueue_backpressure`.
2. If backpressure, wait for tick to launch or runs to finish before more enqueue.
3. Tune `PATROL_MAX_QUEUE_DEPTH` if you want more parallel pending configs per GPU slot.

## File name too long (run_dir / variant chain)

**Symptom**: `patrol.log` / `debug/patrol.log` shows `tick_error` / `[Errno 36] File name too long` when creating `examples/*/runs/...`.

**Cause**: Old explore logic appended `_e{timestamp}` to the parent `variant` each enqueue, so `run_dir` grew without bound.

**Fix (v0.2+)**: `src/patrol/naming.py` — each explore gets a **short hash variant** (`x` + 8 hex from overrides), never chains parent names; `run_dir` basename capped (~180 chars).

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
1. Tune `explore.quiet_sec` / `explore.stall_sec` in session `spec` if epochs are naturally long.
2. Ensure the training script keeps appending to `train.log` or `metrics.jsonl` during long steps.

## Pi patrol timeout

**Symptom**: `journal.jsonl` 中 `lifecycle`/`think` 含 `pi_timeout`；`patrol.log`（normal 根目录或 `debug/patrol.log`）不完整。

**Actions**:
1. Increase `PATROL_PI_TIMEOUT_SEC` (default 600).
2. Run tick without Pi: `patrol run tick --session <id>` (no `--pi`). 外层日常请用 `supervise report`，勿轮询 `tick --pi`。
3. Check `scripts/pi.sh` and local LLM reachability.

## Agent Skill approval / integrity failure

- `plan approve` 报 Skill config、provider/model、trusted root 或资源错误：这是 hard failure；
  Session 仍为 drafting。修正后重新 review/approve。
- Session 以 `skill_integrity: ...` 停止：批准后的 `skill.py`、`SKILL.md`、可选
  `pi/index.ts`，或冻结的任务/设置发生了变化。Patrol 不会热加载。恢复原批准内容，或用
  新内容新建并重新批准 Session。
- 连续 provider/tool failure 达到冻结的 `max_failures` 会停止；中间的 skip tick 不会清空
  失败计数。先修复 provider/tool，再新建 Session。

## `patrol enqueue` rejected

**Symptom**: CLI returns `ok: false`, hint `check journal.jsonl trial events`.

**Common reasons** (`journal.jsonl` kind=`trial`):
- `no_whitelist_overrides` — key not in explore whitelist.
- `already_explored` — duplicate override set from same parent.
- `direction_exhausted` — same override-key direction worsened primary metric ≥3 times; **change knobs/logic**.
- `sanity_bounds:…` — absurd numeric value (e.g. huge `batch_size`).
- `max_llm_calls` / `max_runs` — budget exhausted.
- `queue_backpressure:…` — too many pending queued launches.

**Actions**:
1. Read `journal.jsonl` for exact `trial` reason（或 `patrol supervise report` 的 Trials 段）。
2. If `direction_exhausted`, enqueue a **different key set** (see ops digest `direction_exhausted` / briefing 换方向).
3. Check briefing `explore_history`: avoid repeating overrides that already `failed` / `worse`; fork from `global_best`.
4. Missing knob after approve: stay within approved whitelist, or start a **new session** and re-approve (do **not** `plan revise` to expand mid-run).
5. Wait for GPU — enqueue respects queue depth; launch needs a packable GPU (`free_mb` + `max_jobs_per_gpu`).

## Records 目录膨胀

**Symptom**: `records/<session>/` 文件过多 / `patrol.log` 过大。

**Actions**:
```bash
patrol records cleanup                 # dry-run
patrol records cleanup --apply         # 删除过期/失败/dry session；裁剪日志
```
默认不碰 `running` session。新 session 普通模式只写 `session.json` / `runtime.json` / `journal.jsonl`（+ 按需 `report.md`）；创建时设 `PATROL_RECORDS_MODE=debug` 或 `--records-mode debug` 才写 `debug/`。  
**无旧布局读兼容**；历史 `plan.json`/`events.jsonl` session 可整删。

## Token usage summary missing

**Expected**: 仅 **debug** session 在 `debug/token_usage_summary.json` 落盘；normal 模式不写 token 明细。

**Backfill (debug)**: `patrol token sync --session <id>`.

## Resume after stop

```bash
patrol run stop --session <id>          # 或 patrol supervise stop
patrol run resume --session <id>          # background daemon
patrol run resume --session <id> --foreground --no-pi
```

Refuses `drafting` sessions. Clears `STOP` flag; restarts daemon if not already running.
An empty `action.lock` is normal. Do not delete or interpret it while a Session may be active; stop
uses it to wait for an already-started external Skill mutation and block later mutations.

## Codex Bridge stays `busy`

`busy` means the exact Codex thread already has a writer, commonly an open IDE panel. This is a
Codex App Server lock, not a Patrol failure. The event remains under
`records/<session>/notifications/` and the Bridge never forks or guesses another thread.

Let the owning client unload/close that thread, or use a dedicated Bridge-managed thread. A separate
Bridge cannot force an already-open IDE panel to accept or live-render an external turn; sharing one
App Server is a future host integration. `thread not found` or authentication/permission errors are
terminal and require correcting the exact thread/host/account before starting a new Bridge. See
[CODEX_BRIDGE.md](CODEX_BRIDGE.md).

### Daemon fails before startup: Python or Node is unavailable

Pin the executables instead of changing `PATH` around an already approved Session:

```bash
PATROL_PYTHON_BIN=/absolute/python3 \
PATROL_NODE_BIN=/absolute/node \
  ./scripts/patrol.sh run start --session <id>
```

`patrol.sh` checks that the selected Python can import PyYAML. A Pi-enabled daemon checks Node before
spawning, and `pi.sh` invokes that exact binary. Fix the reported path or installation and resume the
same Session; no tick or external action has run when this preflight fails.

## Attach existing run

```bash
patrol attach --session <id> --run-dir /path/to/examples/foo/runs/my_run --gpu 0
```

Then enqueue explore from attach run (requires `seed_queue` or prior launch block on parent).

## Plan approve fails

- `project_root` missing — include `examples/<name>` in NL.
- Empty whitelist — check `patrol.project.yaml` and NL knob mentions.
- Agent-enabled Skill — also check its configured trusted root, required `SKILL.md`, optional
  `pi/index.ts`, and the provider/model shown in the review.

## Tests / smoke

```bash
python3 -m pip install -e ".[dev]"
pytest -q
./scripts/patrol.sh supervise start --text "监督 examples/toy_project，干跑，提高 score" --skill experiment
# 或底层：
./scripts/patrol.sh plan start --text "监督 examples/toy_project，干跑，提高 score" --skill experiment
```
