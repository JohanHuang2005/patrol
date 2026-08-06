# auto-experiment-agentic（AEA）

自然语言驱动的**周期性实验监督 Agent**：你说目标 → 确认计划 → 后台 Skill 值班探索 → 留档与报告。

一次监督任务对应一个 session（`records/<session_id>/`）。外层（Cursor / Codex / Claude）只需三种意图：**start / report / stop**；内层巡逻与 enqueue 由 daemon + ops skill 完成。

## 它解决什么

研究员常要过夜扫超参、盯 GPU、对比多轮 trial。AEA 把这条链路产品化：

1. **计划可审** — NL 生成 draft，人确认白名单 / 指标 / seed / GPU 后才跑；approve 后人审字段不可变  
2. **探索有界** — 只改已批准 whitelist 内的 override；方向耗尽与 sanity bounds 防乱试；扩白名单须新 session  
3. **值班不停** — daemon 周期 tick；Pi 巡逻只 `aea_enqueue` / `aea_update_hardware`（显存装箱可调）  
4. **记录可查** — `session.json` + `runtime.json` + `journal.jsonl`，按需 `report.md`

## 快速开始

```bash
python3 -m pip install -e .
./scripts/pi.sh
# 在 Pi 中：plan start → 确认 whitelist/objective/seed → approve → run
```

外层三意图（推荐，见 `.cursor/skills/aea-caller`）：

```bash
./scripts/aea.sh supervise start --text "监督 examples/cifar100_resnet，提高 val_acc，探索 lr batch_size，每 15 分钟"
# 人审后：
./scripts/aea.sh supervise start --text "…" --approve --daemon
./scripts/aea.sh supervise report --session <id>
./scripts/aea.sh supervise stop --session <id>
```

CLI 调试：

```bash
./scripts/aea.sh plan start --text "监督 examples/toy_project，干跑，提高 score"
./scripts/aea.sh plan approve --session <id>
./scripts/aea.sh run tick --session <id>
./scripts/aea.sh report --session <id>
./scripts/aea.sh records cleanup                 # dry-run；加 --apply 执行
```

长任务 NL 模板：`docs/templates/`（cifar100 / etth1 / pendulum）。

## 应用场景（示例）

| 场景 | 项目 | 目标 | 典型行为 |
|------|------|------|----------|
| 图像分类扫参 | `examples/cifar100_resnet` | 提高 `val_acc` | 过夜探索 lr / dropout / aug；空闲 GPU 池共享 |
| 时序预测 | `examples/etth1_forecast` | 降低 `val_mse` | 周期性巡逻，连续同向变差则 `direction_exhausted` |
| 世界模型 | `examples/pendulum_world_model` | 提高任务指标 | 白名单内调度与模型宽度探索 |
| 冒烟 / CI | `examples/toy_project` | 提高 `score` | 干跑验证 plan → approve → tick 全链路 |
| 周期性上传 | `upload` skill | 按 schedule 推送产物 | 与 experiment 并列的可插拔 Skill |

**人机协作示意（CIFAR 过夜）：**

```
你：「监督 cifar100_resnet，提高 val_acc，探索 lr/batch_size/dropout，跑 48 小时」
Agent（aea-caller）：生成 plan → 展示 whitelist / objective / GPU → 等你确认
你：「确认」
AEA：approve + daemon；每 15 分钟巡逻，在白名单内 enqueue trial
你（次日）：「出报告」→ report.md：runs 对比、trial 决策、配置变更摘要
你：「停」→ stop
```

## 主目录

| 路径 | 作用 |
|------|------|
| `src/` | Python 包（含 `guardrails.py`、skills） |
| `tests/` | 测试 |
| `docs/` | ARCHITECTURE · DEPLOY · CONTRACT · TROUBLESHOOTING · templates |
| `examples/` | 示例实验项目 |
| `scripts/aea.sh` | CLI |
| `scripts/pi.sh` | Pi 主交互 |
| `.cursor/skills/aea-caller` | 外层三意图 Caller Skill |
| `.pi/` / `pi/` | Pi 运行时 / ops skill |
| `records/` | 监督任务运行时（gitignore） |
| `LICENSE` | MIT |

### Session 落盘（普通模式）

| 文件 | 内容 |
|------|------|
| `session.json` | brief、intent、批准后冻结的 spec、schedule |
| `runtime.json` | Engine 热状态 |
| `journal.jsonl` | lifecycle / trial / run_progress / think / spec_revise |
| `report.md` | 按需生成 |

Debug：`records_mode=debug` 时额外写 `debug/`。

## Skills

可执行插件在 `src/aea/skills/<name>/skill.py`（**自动发现**），说明在同目录 `SKILL.md`。  
硬件 / sanity / explore / 预算等策略默认写在 skill（如 `experiment/defaults.py`）。

```bash
./scripts/aea.sh skills
```

文档：[docs/DEPLOY.md](docs/DEPLOY.md) · [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · [CONTRIBUTING.md](CONTRIBUTING.md)
