# auto-experiment-agentic

周期性 Agent：**自然语言 → 计划确认 → Skill 值班 → 记录 → 报告**。主交互统一为 **Pi**。

```bash
python3 -m pip install -e .
./scripts/pi.sh
# 在 Pi 中：plan start → 确认 whitelist/objective/seed → approve → run
# 默认不固定 GPU（空闲即用）。三个长任务示例内容：
#   examples/cifar100_resnet · examples/etth1_forecast · examples/pendulum_world_model
```

CLI 调试：

```bash
./scripts/aea.sh plan start --text "监督 examples/toy_project，提高 score"
./scripts/aea.sh plan approve --session <id>
./scripts/aea.sh run start --session <id> --foreground --no-pi
./scripts/aea.sh report --session <id>
```

## 主目录

| 路径 | 作用 |
|------|------|
| `src/` | Python 包 |
| `tests/` | 测试 |
| `docs/` | DEPLOY + CONTRACT |
| `examples/` | 示例实验项目 |
| `scripts/aea.sh` | CLI |
| `scripts/pi.sh` | Pi 主交互 |
| `.pi/` / `pi/` | Pi 运行时 |
| `records/` | 运行时会话（gitignore） |
| `pyproject.toml` | 包装 |

## Skills

可执行插件在 `src/aea/skills/<name>/skill.py`，说明在同目录 `SKILL.md`。

```bash
./scripts/aea.sh skills
```

文档：[docs/DEPLOY.md](docs/DEPLOY.md) · [CONTRIBUTING.md](CONTRIBUTING.md)
