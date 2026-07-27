# Agent 说明

完整说明见 **[GUIDE.md](GUIDE.md)**。

- **人唯一入口**：`./scripts/run.sh <campaign.yaml>`（定时 ops + 唤醒 Pi）
- 思考主体：Pi；AEA 是 skill（`aea_tick` / `aea_enqueue` / …）
- 忙锁：`records/<campaign>/pi_agent.lock`
- 长训任务：[CIFAR100_RESNET.md](CIFAR100_RESNET.md)（CV）· [ETTH1_FORECAST.md](ETTH1_FORECAST.md)（时序）· [PENDULUM_WORLD_MODEL.md](PENDULUM_WORLD_MODEL.md)（世界模型）
- 产出：`records/<campaign>/`
