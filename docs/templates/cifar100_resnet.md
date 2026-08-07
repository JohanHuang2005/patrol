# CIFAR-100 ResNet 监督任务模板

复制到 Cursor（`patrol-caller`）/ Pi / CLI 的自然语言起点。

## 推荐 NL（外层 / Pi / CLI）

```
监督 examples/cifar100_resnet，提高 val_acc，探索 whitelist 内 lr batch_size epochs weight_decay dropout width depth model optimizer，每 15 分钟巡逻，长跑 48 小时，GPU 自动空闲
```

## 预期 session 字段

| 字段 | 位置 | 预期值 |
|------|------|--------|
| project_root | `draft_spec`/`spec`.experiment | `examples/cifar100_resnet` |
| objective.primary_metric | 同上 | `val_acc` |
| objective.higher_is_better | 同上 | `true` |
| whitelist | 同上 | 项目 `patrol.project.yaml` 子集或全集 |
| gpus | 同上 | `[]`（空闲即用）或 NL 指定 `[0,1]` |
| schedule | `session.json` | ~900s（15 分钟） |
| budgets.max_wall_hours | session + spec | 48 |

## 前置条件

```bash
cd examples/cifar100_resnet
uv sync   # 或按项目 README 准备环境
```

## 推荐路径（外层三意图）

```bash
./scripts/patrol.sh supervise start --text "监督 examples/cifar100_resnet，提高 val_acc，探索 lr batch_size，每 15 分钟"
# 人审 objective/whitelist/seed/gpus/project_root 后：
./scripts/patrol.sh supervise start --text "…" --approve --daemon
./scripts/patrol.sh supervise report --session <id>
./scripts/patrol.sh supervise stop --session <id>
```

## CLI 底层路径

```bash
./scripts/patrol.sh plan start --text "监督 examples/cifar100_resnet，提高 val_acc，探索 lr batch_size，每 15 分钟"
./scripts/patrol.sh plan approve --session <id>
./scripts/patrol.sh run start --session <id>
./scripts/patrol.sh report --session <id>
```

## 契约要点

- 指标：`runs/<id>/metrics.jsonl` 含 `val_acc`
- 启动：`uv run python scripts/run_experiment.py --out {run_dir} ...`
- 详见 [CONTRACT.md](../CONTRACT.md)
