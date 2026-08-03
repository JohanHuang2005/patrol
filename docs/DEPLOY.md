# Deploy

## Install

```bash
python3 -m pip install -e .
python3 -m pip install -e ".[dev]"   # optional tests
pytest -q
```

## 术语

- **监督任务** = 一个 session（`records/<session_id>/`）
- **campaign.from_plan.yaml** = 内部运行规格（自动生成）

## Flow（统一用 Pi）

推荐用 Pi 交互完成计划 → 批准 → 值班：

```bash
./scripts/pi.sh
# NL 示例见 docs/templates/
# Pi 工具：aea_plan_start / revise / approve / get · aea_run_tick · aea_enqueue · aea_report
```

CLI（调试 / 自动化）：

```bash
./scripts/aea.sh plan start --text "监督 examples/toy_project，干跑，提高 score"
./scripts/aea.sh plan approve --session <id>
./scripts/aea.sh run start --session <id>              # 后台 daemon，默认带 Pi patrol
./scripts/aea.sh run start --session <id> --foreground --no-pi
./scripts/aea.sh run tick --session <id>                 # 单次 tick
./scripts/aea.sh run stop --session <id>
./scripts/aea.sh run resume --session <id>             # 恢复中断的 daemon
./scripts/aea.sh report --session <id>
./scripts/aea.sh attach --session <id> --run-dir <path>
./scripts/aea.sh token sync --session <id>
```

## GPU 策略

- `gpus: []`（默认）：在**对本 Linux 用户可用**的空闲 GPU 中交叉选卡（多 session 共享池，不锁死单卡）。
- `gpus: [0, 2]`：候选子集；若卡上有**他人** compute 进程仍会剔除并写入 notes / `excluded_other_user`。
- 他人占用的卡永不 launch（除非 `AEA_GPU_ALLOW_OTHER_USER=1`）。
- **干跑**：NL 含 `干跑` / `dry_launch true` / `dry run` → 不占 GPU。

## 默认预算（约 4 天长跑）

| 项 | 默认值 | 说明 |
|----|--------|------|
| max_wall_hours | 96 | 活动 + 内部 campaign 墙钟上限 |
| max_runs | 96 | 最多 launch 次数 |
| max_llm_calls | 512 | Pi enqueue 次数上限 |
| max_wakeups | 1500 | session 巡逻唤醒上限 |

NL 可覆盖：`4天`、`72小时`、`长跑`；也可写 `max_runs=128` / `max_llm_calls=800`。

approve 后预算冻结在 `state.json` 的 `frozen_budgets`；**已 approve 的旧 session 不会自动变**，需新建 plan。

### GPU / 空闲判定环境变量

共享集群 baseline 显存占用时，可调：

| 变量 | 默认 | 含义 |
|------|------|------|
| `AEA_GPU_IDLE_MEM_MB` | 8000 | 无进程时 used mem 上限 |
| `AEA_GPU_IDLE_UTIL` | 50 | util% 上限（且需满足 min free） |
| `AEA_GPU_IDLE_MIN_FREE_MB` | 4000 | util 低时的最小空闲显存 |
| `AEA_GPU_OWNER_USER` | login / `$USER` | 「本人」用户名，用于剔除他人进程占用的卡 |
| `AEA_GPU_ALLOW_OTHER_USER` | `0` | `1` 时不因他人进程剔除卡（不推荐） |
| `AEA_MAX_QUEUE_DEPTH` | `max(2, 2×可用GPU数)` | 排队深度上限，超出则 enqueue 背压 |
| `AEA_VERBOSE_RECORDS` | `0` | `1` 时写 ticks/transcript/changes 等完整审计 |
| `AEA_KEEP_THINK` | `5` | 保留最近 N 份 patrol briefing |

详见 [TROUBLESHOOTING.md](TROUBLESHOOTING.md)。

## Records 清理

```bash
./scripts/aea.sh records cleanup                 # dry-run 预览
./scripts/aea.sh records cleanup --apply         # 执行删除/裁剪
./scripts/aea.sh records cleanup --max-age-days 14 --apply
```

默认不删除 `status=running` 的 session；可裁剪过大的 `patrol.log` 与旧 `think/` briefing。

## Patrol 边界

- `AEA_PATROL=1` + `AEA_PROJECT_ROOT=<abs path>`：Pi 仅启用 `aea_*` 工具；`read` 限制在项目根内。
- 配置变更必须走 `aea_enqueue` 或 `aea_plan_revise`（whitelist 扩展）。

## Layout

```
src/aea/          package (CLI, runtime, skills, guardrails)
tests/
docs/             ARCHITECTURE, DEPLOY, CONTRACT, TROUBLESHOOTING, templates/
examples/         sample projects with aea.project.yaml
scripts/aea.sh    CLI
scripts/pi.sh     Pi chat（主交互）
.pi/ + pi/        Pi agent install
records/          监督任务运行时目录 (gitignored)
LICENSE           MIT
```

## Skills

- Code: `src/aea/skills/<name>/skill.py`
- Doc: `src/aea/skills/<name>/SKILL.md`

## 文档索引

| 文档 | 内容 |
|------|------|
| [ARCHITECTURE.md](ARCHITECTURE.md) | 架构与审计链 |
| [CONTRACT.md](CONTRACT.md) | 项目契约 |
| [TROUBLESHOOTING.md](TROUBLESHOOTING.md) | 常见问题 |
| [templates/](templates/) | cifar / etth1 / pendulum NL 模板 |
