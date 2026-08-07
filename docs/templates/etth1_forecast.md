# ETTh1 Forecast 监督任务模板

时序预测（PatchTST 等）长跑探索模板。

## 推荐 NL

```
监督 examples/etth1_forecast，降低 val_mse，探索 whitelist 内 lr batch_size epochs d_model n_layers patch_len，每 15 分钟巡逻，48 小时
```

## 预期 plan 字段

| 字段 | 预期值 |
|------|--------|
| project_root | `examples/etth1_forecast` |
| objective.primary_metric | `val_mse` |
| objective.higher_is_better | `false` |
| whitelist | 17 维 contract 子集或全集 |
| dry_launch | NL 含「干跑」时为 `true` |

## 前置条件

```bash
cd examples/etth1_forecast
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt  # 若项目提供
```

## 推荐路径（外层三意图）

```bash
./scripts/patrol.sh supervise start --text "监督 examples/etth1_forecast，降低 val_mse，只调 lr batch_size d_model，每 15 分钟"
# 人审后：
./scripts/patrol.sh supervise start --text "…" --approve --daemon
./scripts/patrol.sh supervise report --session <id>
```

## CLI 底层示例

```bash
./scripts/patrol.sh plan start --text "监督 examples/etth1_forecast，降低 val_mse，只调 lr batch_size d_model，每 15 分钟"
./scripts/patrol.sh plan approve --session <id>
./scripts/patrol.sh run tick --session <id>
```

## 探索提示

- 完成后 run 显示 `next=await_pi` → Pi/CLI `patrol enqueue --from-run <parent> --override lr=0.0001`
- 队列满时 enqueue 会背压；同一 parent 的新 enqueue 会替换其 pending 排队项
