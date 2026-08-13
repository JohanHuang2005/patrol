# patrol Experiment Project Contract (v1)

> 用户总入口：[../README.md](../README.md)。  
> **你在干什么**：让自己的训练项目能被 patrol 监督——不必大改算法仓，通常加契约文件 + 让 launch 读 `overrides.txt`、写 `metrics.jsonl` 即可。

可选 [Codex Bridge](CODEX_BRIDGE.md) 通过 Patrol Session 的精确报告路径收发一次性决策，
不给训练项目增加任何输入、输出、日志或通知字段要求。

任何实验项目只要满足本契约，即可被 **patrol** 自动运营（监测 / 填 GPU / 只改配置探索 / 标准化报告）。**唯一支持的适配器：`generic`。**

接好契约后，用聊天或 `supervise start` 开任务；日常看 `report.md`。客户自有 skill 见 [CONTRIBUTING.md](CONTRIBUTING.md) / [external_skill_stub](../examples/external_skill_stub/)。

本页只约束内置 `experiment` Skill。外部 Agent-enabled Skill 的业务契约由它自己的
`SKILL.md`/config 定义；Patrol core 只冻结并隔离执行这些资源，不会强制它使用
`patrol.project.yaml`、`metrics.jsonl` 或本页字段。

Patrol core 只额外提供通用动作线性化：外部 Skill 变更与 `stop` 共用空的
`action.lock`。该文件不是业务契约、结果或 Session 状态来源。

## 术语

| 用户概念 | patrol 实现 |
|----------|----------|
| 监督任务 | 一个 `session` → `records/<session_id>/` |
| 可执行契约 | `session.json` 的 `spec`（approve 时冻结；Engine 内存构造 CampaignSpec） |
| 语义意图 | `session.json` 的 `intent`（goal / proposal_notes 等；runner 不读） |
| 你日常看的 | `report.md`（不要去翻 JSON） |

## 最小目录

```text
<project_root>/
  patrol.project.yaml          # 必需：项目声明
  scripts/run_experiment.sh # 或 yaml 里声明的 launch 命令
  runs/                     # 运行产物根（可配置）
    <run_id>/
      run_manifest.json     # 启动时由 adapter 写入
      overrides.txt         # 配置覆盖（一行 key=value）
      metrics.jsonl         # 必需：训练过程指标
      train.log             # 推荐：stdout/stderr
      status.json           # 可选：{"status":"running|done|failed","pid":123}
      result_summary.json   # 可选：{"best": <float>, "final": <float>}
  reports/                  # 可选：若不设则用 session 目录
```

## `patrol.project.yaml`

```yaml
patrol_version: 1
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

- 必须能解析出 `primary_metric` 对应的数值字段。
- `step` 可选但推荐。

## `run_manifest.json`（adapter 写入）

```json
{
  "patrol_version": 1,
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

若缺失，patrol 根据 `train.log` 的 done/fail markers、metrics 更新时间、以及 pid 存活推断。

## 内部 spec 如何指向项目

监督任务 approve 后，patrol 将可执行配置冻结到 `session.json` 的 `spec.<skill>`（例如 `spec.experiment`）。Engine 由此**内存构造** `CampaignSpec`；普通模式不写 `campaign.from_plan.yaml`（仅 `records_mode=debug` 时可能导出到 `debug/`）。

逻辑等价于：

```yaml
name: session_<session_id>
adapter: generic
project_root: examples/toy_project
mode: explore
gpus: []
objective:
  primary_metric: score
  higher_is_better: true
explore:
  whitelist: [lr, width]     # 必须 ⊆ 项目 patrol.project.yaml whitelist
seed_queue:
  - slug: baseline
    variant: default
    seed: 0
    overrides: []
```

## 动作边界与 guardrails

- **Approve 前人审字段可改**：`patrol plan revise`（drafting）可改 `whitelist` / `objective` / `gpus` / `seed` / `project_root`。
- **Approve 后人审字段不可变**：上述字段冻结在 `spec`；运行期唯一配置通道是 `patrol enqueue --override key=value`（key 必须 ⊆ 已批准 whitelist）。扩白名单须**新开 session** 并重新人审 approve，不可在 running 中 `plan revise` 扩白名单。
- 不允许通过 shell/改代码绕过 whitelist 改超参。
- Explore：enqueue 的 override **key 集合**记为 direction；子 run 相对 enqueue 时的 reference（baseline / global best）连续变差 ≥3 次 → 拒绝同方向（`direction_exhausted`），须换 knob 组合。荒谬数值（如过大 `batch_size`）可由 sanity bounds 拒绝。
- GPU：有**非当前 Linux 用户** compute 进程的卡对 patrol 不可用；`gpus: []` 表示在本用户可用池中交叉选卡。同 session 可按显存装箱共卡（`hardware.idle_min_free_mb` / `launch_reserve_mb` / `max_jobs_per_gpu`）；默认 `max_jobs_per_gpu=1`，巡逻可用 `patrol update-hardware` 按实测显存调高并发。
- Patrol 模式限制 Pi 文件访问在 `project_root` 内（`PATROL_PROJECT_ROOT`）：`read`/`write`/`edit`/`bash` 均沙箱化；`write`/`edit`/`bash` 即使在边界内也拒绝（只许 `patrol_enqueue` / `patrol_update_hardware`；完整 `patrol_plan_revise` 在巡逻中禁用）。
- 可选禁止写入前缀：`PATROL_FORBIDDEN_WRITE_PREFIXES`（逗号分隔绝对路径；默认空）。
- 新 run = 新目录 + 新进程；不在训练中 kill+relaunch。
- **launch 必须带回 `run_dir`**，否则无法监测指标。
- attach + explore 时须非空 `seed_queue` 或 `explore_template`。
- 用户可见时间默认 `Asia/Shanghai`（可用 `PATROL_TZ` 覆盖）；run 记录 `started_at` / `finished_at`（unix + 本地化标签）。

## 恢复与 attach

```bash
patrol run resume --session <id>
patrol attach --session <id> --run-dir /path/to/runs/<run_id>
```

---

## 附录：适配器与 sidecar 状态

当前版本 **仅支持 `adapter: generic`**（配合 `patrol.project.yaml` + `metrics.jsonl`）。其它 `adapter` 值会在加载 CampaignSpec 时报错。请使用 NL session / `patrol supervise` 路径。

Monitor 优先读 CONTRACT 的 `status.json`；若缺失则回退只读兼容 **legacy sidecar** `run_state.json`（字段 `status`）：

| sidecar `status` | patrol 语义 |
|------------------|-------------|
| `completed` | done |
| `failed` / `aborted` | failed |
| `running` | running |
