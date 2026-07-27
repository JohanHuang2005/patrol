# AEA Experiment Project Contract (v1)

任何实验项目只要满足本契约，即可被 `auto-experiment-agentic` 自动运营（监测 / 填 GPU / 只改配置探索 / 标准化报告）。**不依赖 GTT。**

GTT 是可选适配器（`adapter: gtt`），内部仍走 managed registry；通用路径用 `adapter: generic`。

## 最小目录

```text
<project_root>/
  aea.project.yaml          # 必需：项目声明
  scripts/run_experiment.sh # 或 yaml 里声明的 launch 命令
  runs/                     # 运行产物根（可配置）
    <run_id>/
      run_manifest.json     # 启动时由 adapter 写入
      overrides.txt         # 配置覆盖（一行 key=value）
      metrics.jsonl         # 必需：训练过程指标
      train.log             # 推荐：stdout/stderr
      status.json           # 可选：{"status":"running|done|failed","pid":123}
      result_summary.json   # 可选：{"best": <float>, "final": <float>}
  reports/                  # 可选：若不设则用 campaign.report.dir
```

## `aea.project.yaml`

```yaml
aea_version: 1
name: toy-optimize
runs_root: runs
primary_metric: score
higher_is_better: true
whitelist:
  - lr
  - width
launch:
  # 可用占位符: {run_dir} {gpu} {seed} {slug} {variant} {method} {overrides_file}
  command:
    - bash
    - scripts/run_experiment.sh
    - --out
    - "{run_dir}"
    - --overrides
    - "{overrides_file}"
  env:
    PYTHONUNBUFFERED: "1"
done_markers:
  - "EXIT_CODE=0"
fail_markers:
  - "Traceback (most recent call last)"
  - "EXIT_CODE="
```

## `metrics.jsonl`（每行一个 JSON）

```json
{"step": 10, "score": 0.42}
{"step": 20, "score": 0.55}
```

- 必须能解析出 `primary_metric` 对应的数值字段（默认字段名与 `aea.project.yaml` / campaign `objective.primary_metric` 一致）。
- `step` 可选但推荐。

## `run_manifest.json`（adapter 写入）

```json
{
  "aea_version": 1,
  "run_id": "...",
  "slug": "...",
  "variant": "...",
  "seed": 42,
  "gpu": 1,
  "overrides": ["lr=0.01"],
  "created_at": 0
}
```

## `status.json`（可选，进程侧更新）

```json
{"status": "running", "pid": 12345}
{"status": "done", "pid": 12345, "exit_code": 0}
{"status": "failed", "pid": 12345, "exit_code": 1}
```

若缺失，AEA 根据 `train.log` 的 done/fail markers、metrics 更新时间、以及 pid 存活推断。

## GTT sidecar 对照（`adapter: gtt`）

GTT managed run **不写** `status.json`，而写 `run_state.json`：

```json
{"status": "running|completed|failed|aborted", "pid": 123, "tmux_session": "aea_..."}
```

| GTT `run_state.status` | AEA 语义 |
|------------------------|----------|
| `completed` | done |
| `failed` / `aborted` | failed |
| `running` | running |

启动交接：GTT CLI 支持 `--prepare-only`（立刻打印 `run_dir`）与 `--from-run-dir`（对已 prepare 目录执行）。AEA `GttAdapter` 用这两步保证 **训练开始前** 就把路径写入 campaign state。

## Campaign 如何指向项目

```yaml
name: my_campaign
adapter: generic
project_root: /path/to/experiment-project   # 含 aea.project.yaml
mode: explore
gpus: [0, 1]
objective:
  primary_metric: score      # 应与项目一致
  higher_is_better: true
explore:
  whitelist: [lr, width]     # 必须 ⊆ 项目 whitelist
seed_queue:
  - slug: baseline
    variant: v0
    seed: 0
    overrides: [lr=0.01, width=8]
```

## 适配器选择

| `adapter` | 适用 |
|-----------|------|
| `generic` | 满足本契约的任意项目（默认推荐） |
| `gtt` | GTTWorkspace managed registry 专用 |

## 动作边界（所有适配器）

- 只允许改 `whitelist` 内配置（写入 `overrides.txt` / Hydra overrides）
- 不改代码、不擅自 git commit
- 新 run = 新目录 + 新进程；不在训练中 kill+relaunch
- **ok 的 launch 必须带回 `run_dir`**，否则无法监测指标
- attach + explore 时须配置 `explore_template` 或非空 `seed_queue`
