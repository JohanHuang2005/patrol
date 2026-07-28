# auto-experiment-agentic

周期性 Agent：**自然语言 → 计划确认 → Skill 值班 → 记录 → 报告**。

```bash
python3 -m pip install -e .
./scripts/aea.sh plan start --text "监督 examples/toy_project，提高 score，gpus=[0]"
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
| `scripts/pi.sh` | 可选 Pi 窗口 |
| `.pi/` / `pi/` | 可选 Pi 运行时 |
| `records/` | 运行时会话（gitignore） |
| `pyproject.toml` | 包装 |

已删除：`archive/`、`campaigns/`、`python/`、`scripts/run.sh`、旧 campaign 文档与死代码（`daemon`/`thinker`/`gtt` adapter）。

## Skills

可执行插件在 `src/aea/skills/<name>/skill.py`，说明在同目录 `SKILL.md`。

```bash
./scripts/aea.sh skills
```

文档：[docs/DEPLOY.md](docs/DEPLOY.md) · [CONTRIBUTING.md](CONTRIBUTING.md)
