# patrol

自然语言驱动的**周期性监督 Agent**：在 Cursor / Codex / Claude 聊天里说明目标 → Agent 通过 skill 起草计划 → 你确认或修改 → 后台周期监测，并在需要时调整。

一次监督任务对应一个 session（`records/<session_id>/`）。外层只需三种意图：**start / report / stop**；内层巡逻与 enqueue 由 daemon + ops skill 完成。

> 源码托管于 GitHub（[JohanHuang2005/patrol](https://github.com/JohanHuang2005/patrol)），**不发布到 PyPI**（避免与其它同名生态混淆）。安装用 `pip install -e .`。

## 典型用法（聊天）

1. 打开 Cursor / Codex / Claude，说明例如：「监督 `examples/toy_project`，干跑，提高 score」。
2. Agent 加载 [`.cursor/skills/patrol-caller`](.cursor/skills/patrol-caller/SKILL.md)，调用 `supervise start`，**展示初始计划**（whitelist / objective / seed / GPU…）。
3. 你确认或要求修改后，Agent 再 `--approve --daemon`，开始周期监测。
4. 「出报告」→ `supervise report`；「停」→ `supervise stop`。

实验探索 = **白名单内由巡逻 Agent `patrol_enqueue` trial**（不是 Optuna / 贝叶斯 / 网格搜索）。launch 失败标记为 manual；训练失败靠新 enqueue 换配置，**不会自动同配置重跑**。

## 安装

本机仓库根建议为 `~/projects/patrol`。

```bash
cd ~/projects/patrol
python3 -m pip install -e ".[dev]"
# 外层 Cursor/Codex skill（聊天入口）
ln -sfn "$(pwd)/.cursor/skills/patrol-caller" ~/.cursor/skills/patrol-caller
ln -sfn "$(pwd)/.cursor/skills/patrol-caller" ~/.codex/skills/patrol-caller
# 可选：内层 Pi 巡逻（Node ≥ 22）
cd pi && npm install && cd ..
cp .pi/agent/models.example.json .pi/agent/models.json   # 按需改
cp .pi/agent/trust.example.json .pi/agent/trust.json     # 按需改
```

## CLI 快速冒烟（无 Pi）

```bash
./scripts/patrol.sh supervise start --text "监督 examples/toy_project，干跑，提高 score"
# 人审后：
./scripts/patrol.sh supervise start --text "…" --approve --daemon
./scripts/patrol.sh supervise report --session <id>
./scripts/patrol.sh supervise stop --session <id>
```

调试单步：

```bash
./scripts/patrol.sh plan start --text "监督 examples/toy_project，干跑，提高 score"
./scripts/patrol.sh plan approve --session <id>
./scripts/patrol.sh run tick --session <id> --no-pi
./scripts/patrol.sh report --session <id>
```

可选 Pi 交互：`./scripts/pi.sh`（内层值班，不是外层主入口）。

长任务 NL 模板：`docs/templates/`。

## 应用场景（示例）

| 场景 | 项目 / skill | 目标 | 典型行为 |
|------|----------------|------|----------|
| 图像分类探索 | `examples/cifar100_resnet` | 提高 `val_acc` | 白名单内 enqueue lr / dropout / aug |
| 时序预测 | `examples/etth1_forecast` | 降低 `val_mse` | 连续同向变差则 `direction_exhausted` |
| 世界模型 | `examples/pendulum_world_model` | 提高任务指标 | 白名单内调度与宽度探索 |
| 冒烟 / CI | `examples/toy_project` | 提高 `score` | 干跑 plan → approve → tick |
| 大文件续传 | `upload` skill | CRUP 断点续传 | 见 [`docs/UPLOAD_CRUP.md`](docs/UPLOAD_CRUP.md) |

## 主目录

| 路径 | 作用 |
|------|------|
| `src/patrol/` | Python 包与 skills |
| `tests/` | 测试 |
| `docs/` | ARCHITECTURE · DEPLOY · CONTRACT · UPLOAD_CRUP · CONTRIBUTING · templates |
| `examples/` | 示例实验项目（`patrol.project.yaml`） |
| `scripts/patrol.sh` | CLI 包装 |
| `scripts/pi.sh` | Pi 主交互（仅此两个脚本） |
| `.cursor/skills/patrol-caller` | 外层三意图 Caller Skill |
| `.pi/` / `pi/` | Pi 运行时 / ops skill |
| `records/` | 监督任务运行时（gitignore） |
| `LICENSE` | MIT |

单项任务逻辑（实验策略、CRUP、评估、故障注入）放在对应 **skill** 内，**不要**往 `scripts/` 堆专项脚本。

### Session 落盘

| 文件 | 内容 |
|------|------|
| `session.json` | brief、intent、批准后冻结的 spec、schedule |
| `runtime.json` | Engine 热状态 |
| `journal.jsonl` | lifecycle / trial / run_progress / think / spec_revise |
| `report.md` | 按需生成 |

## Skills

可执行插件在 `src/patrol/skills/<name>/skill.py`（**自动发现**），说明在同目录 `SKILL.md`。

```bash
./scripts/patrol.sh skills
```

可选沙箱：`PATROL_FORBIDDEN_WRITE_PREFIXES=/path/to/read_only_tree`（逗号分隔）。时区：`PATROL_TZ`（默认 `Asia/Shanghai`）。

文档：[docs/DEPLOY.md](docs/DEPLOY.md) · [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md)
