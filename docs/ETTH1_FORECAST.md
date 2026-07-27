# ETTh1 长时序预测（AEA 时序主任务）

外部经典：**ETDataset / Informer 设定的 ETTh1**（Zhou et al.）小时级多变量预报。  
基线模型：PatchTST 风格（通道独立 patch + Transformer）。主指标 **`val_mse`（越低越好）**。

| | |
|--|--|
| 项目 | `examples/etth1_forecast/` |
| Campaign | `campaigns/etth1_forecast.yaml` |
| 主指标 | `val_mse`（`higher_is_better: false`） |
| 启动 | `./scripts/run.sh campaigns/etth1_forecast.yaml` |

---

## 任务设定

| 项 | 基线 |
|----|------|
| 数据 | ETTh1.csv（[ETDataset](https://github.com/zhouhaoyi/ETDataset)） |
| 划分 | Informer 12/4/4 月 |
| 模型 | `patchtst`（可探索 `transformer`） |
| 窗口 | `seq_len=96` → `pred_len=96` |
| epochs | **120**（完整训；探索可 80–200） |
| 注意 | 需完整 `ETTh1.csv`（~17420 行）才用 Informer 12/4/4 划分；行数不足时自动 70/10/20 |

---

## 环境（先做一次）

```bash
cd examples/etth1_forecast
./scripts/prepare_env.sh
# 将完整 ETTh1.csv（~17420 行）放到 data/ETTh1.csv
# 源：https://github.com/zhouhaoyi/ETDataset/raw/main/ETT-small/ETTh1.csv
```

---

## 启动

```bash
# 在仓库根目录
./scripts/run.sh campaigns/etth1_forecast.yaml
less records/etth1_forecast/status.md
./scripts/aea.sh stop --campaign campaigns/etth1_forecast.yaml
```

---

## 可探索超参（whitelist）

`lr`, `batch_size`, `epochs`, `weight_decay`, `dropout`, `d_model`, `n_heads`, `n_layers`, `patch_len`, `stride`, `seq_len`, `pred_len`, `model`, `optimizer`, `scheduler`, `grad_clip`, `warmup_epochs`

常见探索：`pred_len∈{96,192,336}`、`d_model`/`n_layers`、`patch_len`/`stride`。

---

## 产出

- Campaign：`records/etth1_forecast/`
- Run：`examples/etth1_forecast/runs/<id>/metrics.jsonl`（每 epoch `val_mse` / `val_mae`）
