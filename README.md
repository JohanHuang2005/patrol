# auto-experiment-agentic

定时唤醒 **Pi** 监督实验；**AEA** 是 Pi 的 lab skill（ops：tick / enqueue / GPU）。

**启动只有一句：**

```bash
./scripts/run.sh campaigns/<name>.yaml
```

长训任务任选：

```bash
./scripts/run.sh campaigns/cifar100_resnet.yaml        # CV：CIFAR-100 WRN
./scripts/run.sh campaigns/etth1_forecast.yaml         # 时序：ETTh1
./scripts/run.sh campaigns/pendulum_world_model.yaml   # 世界模型：Pendulum
```

全部说明在 **[docs/](docs/README.md)**，主文档 **[docs/GUIDE.md](docs/GUIDE.md)**。

| 文档 | 内容 |
|------|------|
| [docs/GUIDE.md](docs/GUIDE.md) | 唯一入口、架构、产出、FAQ |
| [docs/CIFAR100_RESNET.md](docs/CIFAR100_RESNET.md) | CV 长训 |
| [docs/ETTH1_FORECAST.md](docs/ETTH1_FORECAST.md) | 时序长训 |
| [docs/PENDULUM_WORLD_MODEL.md](docs/PENDULUM_WORLD_MODEL.md) | 世界模型长训 |
| [docs/CONTRACT.md](docs/CONTRACT.md) | 实验项目契约 |

依赖：`pi/`（Node/Pi）、`python/`（AEA）。首次装 Pi：`cd pi && npm install --ignore-scripts`。
