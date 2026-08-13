# Deploy

> 用户总入口：[../README.md](../README.md)。本文是**装机与运维**：安装、supervise 流程、GPU、环境变量、records。

## Install

```bash
python3 -m pip install -e .
python3 -m pip install -e ".[dev]"   # optional tests
pytest -q

# Outer chat skill (recommended)
ln -sfn "$(pwd)/.cursor/skills/patrol-caller" ~/.cursor/skills/patrol-caller

# Optional Pi local config (gitignored — copy examples first)
cp .pi/agent/models.example.json .pi/agent/models.json
cp .pi/agent/trust.example.json .pi/agent/trust.json
# edit models.json baseUrl / trust.json keys to your machine
```

Primary UX is chat → `patrol-caller` skill → short plan review → daemon (see README).
`scripts/` only contains `patrol.sh` and `pi.sh`.

## 术语

- **监督任务** = 一个 session（`records/<session_id>/`）
- **session.json `spec`** = 批准后冻结的可执行契约（Engine 内存消费；普通模式不落盘 campaign yaml）
- **外层三意图** = `start` / `report` / `stop`（见 `.cursor/skills/patrol-caller`）
- **用户主产物** = `report.md`（不要把 JSON 当日常界面）

## Flow（推荐：外层 Caller）

人 → Cursor/Codex/Claude（加载 `patrol-caller`）→ patrol：

```bash
./scripts/patrol.sh supervise start --text "监督 examples/toy_project，干跑，提高 score"
# 展示 plan_summary / review_required 后人确认，再：
./scripts/patrol.sh supervise start --text "…" --approve --daemon
./scripts/patrol.sh supervise report --session <id>   # 或设 PATROL_ACTIVE_SESSION
./scripts/patrol.sh supervise stop --session <id>
```

带客户 skill：

```bash
./scripts/patrol.sh --skill-path ~/.patrol/skills skills
./scripts/patrol.sh supervise start --skill my-tune \
  --text "Use my-tune to supervise /path/to/project, optimize score, val_acc"
```

详见 [README § Bring your own skill](../README.md#bring-your-own-skill) 与 [CONTRIBUTING.md](CONTRIBUTING.md)。

若外部 Skill 声明 `agent_enabled=True`，仍使用同一组 `supervise` 命令。Draft 会展示并在
approve 时原子冻结 provider/model/thinking、静态调度、预算，以及该 Skill 的 `skill.py`、
`SKILL.md` 和可选 `pi/index.ts` 哈希。运行时不会加载全局 Pi extension/Skill 或 builtin
tools；小型 Skill 包内的普通文件会一起校验（最多 512 个文件 / 32 MiB），生成物应写到包外。

### 内层 Pi（patrol / 值班）

```bash
./scripts/pi.sh
# Drafting：patrol_plan_* ；Patrol：patrol_enqueue · patrol_update_hardware · patrol_report · patrol_plan_get
# 文档：.pi/skills/patrol-ops/SKILL.md
```

### CLI（调试 / 自动化）

```bash
./scripts/patrol.sh plan start --text "监督 examples/toy_project，干跑，提高 score"
./scripts/patrol.sh plan approve --session <id>
./scripts/patrol.sh run start --session <id>              # 后台 daemon，默认带 Pi patrol
./scripts/patrol.sh run start --session <id> --foreground --no-pi
./scripts/patrol.sh run tick --session <id>                 # 单次 tick（外层勿轮询 --pi）
./scripts/patrol.sh run stop --session <id>
./scripts/patrol.sh run resume --session <id>             # 恢复中断的 daemon
./scripts/patrol.sh report --session <id>
./scripts/patrol.sh enqueue --session <id> --override key=value
./scripts/patrol.sh update-hardware --session <id> --launch-reserve-mb 768 --max-jobs-per-gpu 4
./scripts/patrol.sh attach --session <id> --run-dir <path>
./scripts/patrol.sh token sync --session <id>             # 仅 debug session 有意义
```

### 可选 Codex 回灌 TUI

安装后，把日常 `codex` 命令换成 `patrol-codex`。其余 TUI 参数保持原样：

```bash
patrol-codex -C /path/to/workspace
```

不传 `-p` 时，交互式 Codex 使用原来的默认 profile；Patrol Skill 选择的 Agent provider
与这个 TUI profile 相互独立。

它自动创建仅监听 `127.0.0.1` 随机端口的 App Server，并启动只属于该连接的 Bridge；
退出 TUI 会同时关闭二者。无需抄 thread UUID、端口或另开 sidecar。多个 TUI 各有随机
connection ID，Skill 从当前 Codex 启动 Patrol 时会自动冻结对应连接，因此不会串线。
详见 [CODEX_BRIDGE.md](CODEX_BRIDGE.md)。

## GPU 策略

- `gpus: []`（默认）：在**对本 Linux 用户可用**的空闲 GPU 中交叉选卡（多 session 共享池）。
- `gpus: [0, 2]`：候选子集；若卡上有**他人** compute 进程仍会剔除并写入 notes / `excluded_other_user`。
- 他人占用的卡永不 launch（除非 `PATROL_GPU_ALLOW_OTHER_USER=1`）。
- **显存装箱**：同 session 可按 `idle_min_free_mb` / `launch_reserve_mb` / `max_jobs_per_gpu` 共卡；默认 `max_jobs_per_gpu=1`（首轮保守），巡逻用 `patrol update-hardware` 按实测显存调高。
- **干跑**：NL 含 `干跑` / `dry_launch true` / `dry run` → 不占 GPU。

## 默认预算（约 4 天长跑）

| 项 | 默认值 | 说明 |
|----|--------|------|
| max_wall_hours | 96 | campaign 墙钟上限（experiment skill `defaults.py`） |
| max_runs | 96 | 最多 launch 次数（skill） |
| max_llm_calls | 512 | Pi enqueue 次数上限（skill） |
| max_wakeups | 1500 | session 巡逻唤醒上限（runtime） |

NL 可覆盖：`4天`、`72小时`、`长跑`；也可写 `max_runs=128` / `max_llm_calls=800`。

approve 后预算冻结在 `runtime.json` 的 `frozen_budgets`；**已 approve 的 session 不会因改 defaults 自动变**，需新建 session。

### GPU / 空闲判定（优先改 skill）

**默认策略在 experiment skill**（`src/patrol/skills/experiment/defaults.py` 的 `DEFAULT_HARDWARE`），
会写入 `session.json` 的 `draft_spec` / 批准后 `spec` 的 `hardware` 字段。换机器请 fork/改 skill，不要改 agent 源码。

下列环境变量为**可选运维覆盖**（设置后优先于 skill 值）：

| 变量 | 含义 |
|------|------|
| `PATROL_GPU_IDLE_MEM_MB` | 无进程时 used mem 上限 |
| `PATROL_GPU_IDLE_UTIL` | util% 上限（且需满足 min free） |
| `PATROL_GPU_IDLE_MIN_FREE_MB` | util 低时的最小空闲显存 |
| `PATROL_GPU_OWNER_USER` | 「本人」用户名，用于剔除他人进程占用的卡 |
| `PATROL_GPU_ALLOW_OTHER_USER` | `1` 时不因他人进程剔除卡（不推荐） |
| `PATROL_MAX_QUEUE_DEPTH` | 排队深度上限，超出则 enqueue 背压 |
| `PATROL_RECORDS_MODE` | 创建 session 时钉死：`normal`（默认）或 `debug`；取代 `PATROL_VERBOSE_RECORDS` |
| `PATROL_SKILL_PATHS` | 客户 skill 搜索根（`:` 分隔） |
| `PATROL_PYTHON_BIN` | `scripts/patrol.sh` 使用的绝对 Python；启动时校验可执行且可导入 PyYAML |
| `PATROL_NODE_BIN` | `scripts/pi.sh` 使用的绝对 Node.js；带 Pi 的 daemon 在启动前校验 |
| `PATROL_ACTIVE_SESSION` | 外层 `supervise report/stop` 可省略 `--session` |
| `PATROL_KEEP_THINK` | debug 模式下保留最近 N 份 patrol briefing |
| `PATROL_LLM_PROVIDER` / `PATROL_LLM_MODEL` / `PATROL_LLM_THINKING` | Agent-enabled Skill 起草时解析；approve 后以 Session 冻结值为准 |
| `PATROL_CODEX_THREAD_ID` | 可选 Bridge 的精确目标 thread UUID；否则读取 `CODEX_THREAD_ID` |
| `PATROL_CODEX_CONNECTION` | `patrol-codex` 自动设置；不要手工复制或跨窗口复用 |
| `PATROL_CODEX_BIN` | 可选 Bridge 使用的 Codex 可执行文件；默认从 `PATH` 查找 |

详见 [TROUBLESHOOTING.md](TROUBLESHOOTING.md)。

## Records：用户看什么

| 模式 | 你看什么 | 落盘 |
|------|----------|------|
| **normal**（默认） | 主要 `report.md` | 最小 `session.json` + `runtime.json`；少量 `trial`/`spec_revise`；无 `debug/` |
| **debug** | 报告 + 审计 | 完整 `journal.jsonl`、`debug/`（ticks、briefings、token…） |

两种模式都可能出现空的内部 `action.lock`；它只用于把 `stop` 与外部 Skill 变更串行，不能作为状态读取。
显式启用 Codex Bridge 后，该 Session 还会出现 `notifications/`；它保存事件、receipt、
一次性回复和 thread 绑定，不是新的 Session 或 Slurm 状态。

```bash
./scripts/patrol.sh supervise start --records-mode debug --text "…"
# 或: PATROL_RECORDS_MODE=debug
```

## Records 清理

```bash
./scripts/patrol.sh records cleanup                 # dry-run 预览
./scripts/patrol.sh records cleanup --apply         # 执行删除/裁剪
./scripts/patrol.sh records cleanup --max-age-days 14 --apply
```

默认不删除 `status=running` 的 session；可裁剪过大的 `patrol.log` / `debug/patrol.log` 与旧 briefing。

**不兼容**旧布局（`plan.json` / `meta.json` / `state.json` / `events.jsonl` 等）；历史 `records/` 可整删。

## Patrol 边界

- `PATROL_MODE=1` + `PATROL_PROJECT_ROOT=<abs path>`：Pi 仅启用 `patrol_*` 工具；`read` / `write` / `edit` / `bash` 均限制在项目根内（write/edit/bash 在边界内也直接拒绝，强制走 whitelist）。
- 可选禁止写入前缀：`PATROL_FORBIDDEN_WRITE_PREFIXES=/path/to/read_only_tree`（逗号分隔；默认空）。
- 运行期配置变更必须走 `patrol_enqueue`（已批准 whitelist 内 overrides）；装箱参数走 `patrol_update_hardware`。approve 后人审字段不可变，扩白名单须新 session。
- 失败恢复：launch fail → `manual`；训练终态靠新 enqueue 换配置，**不会**自动同配置重跑。

## Layout

```
src/patrol/          package (CLI, runtime, skills, guardrails)
tests/
docs/             见 docs/README.md
examples/         sample projects + external_skill_stub
scripts/patrol.sh    CLI（含 supervise start|report|stop）
scripts/pi.sh     Pi chat（内层值班）
.cursor/skills/   patrol-caller（外层三意图）
.pi/ + pi/        Pi agent + patrol-ops
records/          监督任务运行时目录 (gitignored)
LICENSE           MIT
```

## Skills

- Outer caller: `.cursor/skills/patrol-caller/SKILL.md`
- Inner Pi ops: `.pi/skills/patrol-ops/SKILL.md`
- Built-in plugins: `src/patrol/skills/<name>/skill.py` + `SKILL.md`
- Customer plugins: `~/.patrol/skills/` / `PATROL_SKILL_PATHS` / `--skill-path`（见 CONTRIBUTING）

## 文档索引

完整路由表：[README.md](../README.md) · [docs/README.md](README.md)

| 文档 | 内容 |
|------|------|
| [ARCHITECTURE.md](ARCHITECTURE.md) | 架构与审计链 |
| [CONTRACT.md](CONTRACT.md) | 项目契约 |
| [TROUBLESHOOTING.md](TROUBLESHOOTING.md) | 常见问题 |
| [CONTRIBUTING.md](CONTRIBUTING.md) | 内置 / 客户 skill |
| [CODEX_BRIDGE.md](CODEX_BRIDGE.md) | 可选 Codex 通知回灌 sidecar |
| [templates/](templates/) | cifar / etth1 / pendulum / occupancy NL 模板 |
| [../.cursor/skills/patrol-caller/SKILL.md](../.cursor/skills/patrol-caller/SKILL.md) | 外层三意图 |
