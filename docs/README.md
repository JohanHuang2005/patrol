# Docs

| 文档 | 内容 |
|------|------|
| [DEPLOY.md](DEPLOY.md) | 安装、supervise/Pi/CLI 流程、GPU 策略、resume/attach |
| [CONTRACT.md](CONTRACT.md) | 实验项目 `patrol.project.yaml` 契约 |
| [ARCHITECTURE.md](ARCHITECTURE.md) | 架构图、分层、guardrails、`session/runtime/journal` 审计链 |
| [TROUBLESHOOTING.md](TROUBLESHOOTING.md) | await_gpu、Pi 超时、enqueue 拒绝等 |
| [templates/cifar100_resnet.md](templates/cifar100_resnet.md) | CIFAR-100 监督任务 NL 模板 |
| [templates/etth1_forecast.md](templates/etth1_forecast.md) | ETTh1 预测 NL 模板 |
| [templates/pendulum_world_model.md](templates/pendulum_world_model.md) | Pendulum RL NL 模板 |
| [templates/occupancy_energy_v2.md](templates/occupancy_energy_v2.md) | Occupancy-Energy 离线 RL 监督模板 |

**术语**：一次**监督任务** = 一个 session（`records/<session_id>/`）。

**外层调用**：仓库 [`.cursor/skills/patrol-caller`](../.cursor/skills/patrol-caller/SKILL.md)（start / report / stop）。  
**内层 Pi**：[`.pi/skills/patrol-ops`](../.pi/skills/patrol-ops/SKILL.md)。  
落盘 SSOT：`session.json` + `runtime.json` + `journal.jsonl`（按需 `report.md`）。
