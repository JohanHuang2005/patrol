# CIFAR-100 ResNet 监督任务模板

复制到 Pi 或 CLI 的自然语言起点。

## 推荐 NL（Pi / CLI）

```
监督 examples/cifar100_resnet，提高 val_acc，探索 whitelist 内 lr batch_size epochs weight_decay dropout width depth model optimizer，每 15 分钟巡逻，长跑 48 小时，GPU 自动空闲
```

## 预期 plan 字段

| 字段 | 预期值 |
|------|--------|
| project_root | `examples/cifar100_resnet` |
| objective.primary_metric | `val_acc` |
| objective.higher_is_better | `true` |
| whitelist | 项目 `aea.project.yaml` 子集或全集 |
| gpus | `[]`（空闲即用）或 NL 指定 `[0,1]` |
| schedule | ~900s（15 分钟） |
| budgets.max_wall_hours | 48 |

## 前置条件

```bash
cd examples/cifar100_resnet
uv sync   # 或按项目 README 准备环境
```

## CLI 最小路径

```bash
./scripts/aea.sh plan start --text "监督 examples/cifar100_resnet，提高 val_acc，探索 lr batch_size，每 15 分钟"
./scripts/aea.sh plan approve --session <id>
./scripts/aea.sh run start --session <id>
./scripts/aea.sh report --session <id>
```

## 契约要点

- 指标：`runs/<id>/metrics.jsonl` 含 `val_acc`
- 启动：`uv run python scripts/run_experiment.py --out {run_dir} ...`
- 详见 [CONTRACT.md](../CONTRACT.md)
