# 文档索引

本仓库说明在 `docs/`。根目录 `README.md` 为入口。

| 文档 | 内容 |
|------|------|
| [DEPLOY.md](DEPLOY.md) | **主入口**：安装、NL plan/run、MCP、目录布局 |
| [GUIDE.md](GUIDE.md) | 原实验值班说明（legacy `run.sh`） |
| [CONTRACT.md](CONTRACT.md) | Experiment-skill 项目契约 |
| [CIFAR100_RESNET.md](CIFAR100_RESNET.md) | CIFAR-100 长训示例 |
| [ETTH1_FORECAST.md](ETTH1_FORECAST.md) | ETTh1 时序示例 |
| [PENDULUM_WORLD_MODEL.md](PENDULUM_WORLD_MODEL.md) | Pendulum 世界模型示例 |
| [AGENTS.md](AGENTS.md) | 给 Pi/Cursor 的短说明 |

**推荐：**

```bash
./scripts/aea.sh plan start --text "…"
./scripts/aea.sh plan approve --session <id>
./scripts/aea.sh run start --session <id> --foreground --no-pi
```
