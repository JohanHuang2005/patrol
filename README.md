# auto-experiment-agentic

周期性 Agent：**自然语言 → 计划确认 → Skill 值班 → 记录 → 报告**。主交互统一为 **Pi**。

一次**监督任务**对应一个 session（`records/<session_id>/`）；内部运行规格见 `campaign.from_plan.yaml`。

```bash
python3 -m pip install -e .
./scripts/pi.sh
# 在 Pi 中：plan start → 确认 whitelist/objective/seed → approve → run
# 长任务 NL 模板：docs/templates/
#   examples/cifar100_resnet · examples/etth1_forecast · examples/pendulum_world_model
```

CLI 调试：

```bash
./scripts/aea.sh plan start --text "监督 examples/toy_project，干跑，提高 score"
./scripts/aea.sh plan approve --session <id>
./scripts/aea.sh run tick --session <id>
./scripts/aea.sh run resume --session <id>
./scripts/aea.sh report --session <id>
./scripts/aea.sh records cleanup                 # dry-run；加 --apply 执行
```

## 主目录

| 路径 | 作用 |
|------|------|
| `src/` | Python 包（含 `guardrails.py`） |
| `tests/` | 测试（37+ cases） |
| `docs/` | ARCHITECTURE · DEPLOY · CONTRACT · TROUBLESHOOTING · templates |
| `examples/` | 示例实验项目 |
| `scripts/aea.sh` | CLI |
| `scripts/pi.sh` | Pi 主交互 |
| `.pi/` / `pi/` | Pi 运行时 |
| `records/` | 监督任务运行时（gitignore） |
| `LICENSE` | MIT |

## Skills

可执行插件在 `src/aea/skills/<name>/skill.py`，说明在同目录 `SKILL.md`。

```bash
./scripts/aea.sh skills
```

文档：[docs/DEPLOY.md](docs/DEPLOY.md) · [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · [CONTRIBUTING.md](CONTRIBUTING.md)
