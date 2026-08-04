# Pendulum World Model 监督任务模板

RL / world model 类实验监督模板。

## 推荐 NL

```
监督 examples/pendulum_world_model，提高 eval_return，探索 lr batch_size hidden epochs，每 15 分钟巡逻，长跑 48 小时
```

## 预期 plan 字段

| 字段 | 预期值 |
|------|--------|
| project_root | `examples/pendulum_world_model` |
| objective.primary_metric | `eval_return` |
| objective.higher_is_better | `true` |
| whitelist | 见项目 `aea.project.yaml` |

## 环境说明

- 可能需要 `AEA_GYMNASIUM_SITE` 等 env（adapter 会从 host 环境转发）
- 确认 `examples/pendulum_world_model/scripts/run_experiment.py` 可本地 smoke

## 推荐路径（外层三意图）

```bash
./scripts/aea.sh supervise start --text "监督 examples/pendulum_world_model，提高 eval_return，探索 lr hidden，每 30 分钟"
# 人审后：
./scripts/aea.sh supervise start --text "…" --approve --daemon
./scripts/aea.sh supervise report --session <id>
./scripts/aea.sh supervise stop --session <id>
```

## CLI 底层示例

```bash
./scripts/aea.sh plan start --text "监督 examples/pendulum_world_model，提高 eval_return，探索 lr hidden，每 30 分钟"
./scripts/aea.sh plan approve --session <id>
./scripts/aea.sh run start --session <id> --no-pi   # 先无 Pi 验证 launch
./scripts/aea.sh run resume --session <id>          # 中断后恢复
```

## 干跑验证

```
监督 examples/pendulum_world_model，干跑，提高 eval_return
```

批准后 tick 应创建 dry run 目录与 `metrics.jsonl`（无需 GPU）。
