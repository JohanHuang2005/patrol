# 文档索引

本仓库说明**全部在 `docs/`**。根目录 `README.md` / `AGENTS.md` 仅作入口指针，避免重复。

| 文档 | 内容 |
|------|------|
| [GUIDE.md](GUIDE.md) | **主文档**：唯一启动方式、架构、产出、FAQ |
| [CIFAR100_RESNET.md](CIFAR100_RESNET.md) | **CV 长训**：CIFAR-100 WRN + 值班监督 |
| [ETTH1_FORECAST.md](ETTH1_FORECAST.md) | **时序长训**：ETTh1 PatchTST 风格预报（`val_mse`↓） |
| [PENDULUM_WORLD_MODEL.md](PENDULUM_WORLD_MODEL.md) | **世界模型长训**：Pendulum PETS/MBPO 风格（`eval_return`↑） |
| [CONTRACT.md](CONTRACT.md) | 实验项目格式契约（`aea.project.yaml`） |
| [AGENTS.md](AGENTS.md) | 给 Pi/Cursor 的短说明 |
| [MNIST_CNN.md](MNIST_CNN.md) | 短训冒烟（MNIST，可选） |
| [LONG_TASK_SIM.md](LONG_TASK_SIM.md) | 长任务监督模拟（压缩脚本） |

依赖：

- Node / Pi：`pi/package.json`
- Python / AEA：`python/pyproject.toml`

**启动只有一句：**

```bash
./scripts/run.sh campaigns/cifar100_resnet.yaml        # 或 etth1_forecast / pendulum_world_model
```

详见 [GUIDE.md](GUIDE.md)。
