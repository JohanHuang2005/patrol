# Pendulum 世界模型 RL（AEA 世界模型主任务）

外部经典环境：**Gymnasium Pendulum-v1**（OpenAI Gym classic control）。  
方法谱系：**PETS 风格概率动力学集成 + MBPO 风格模型 rollout 训 SAC**（Chua et al. / Janner et al.）。  
主指标 **`eval_return`（越高越好）**。

| | |
|--|--|
| 项目 | `examples/pendulum_world_model/` |
| Campaign | `campaigns/pendulum_world_model.yaml` |
| 主指标 | `eval_return` |
| 启动 | `./scripts/run.sh campaigns/pendulum_world_model.yaml` |

> 若要接你们已有的 **GTT + Reacher offline**，仍用 `campaigns/reacher_offline_long.yaml`（`adapter: gtt`）。本任务是 **generic 自包含** 世界模型长训，不依赖 GTT checkpoint。

---

## 任务设定

| 项 | 基线 |
|----|------|
| 环境 | Pendulum-v1 |
| 动力学 | 5 成员高斯集成（预测 Δs + r） |
| 策略 | SAC，混用真实 + 模型轨迹（`real_ratio`） |
| 评估 | `planner=policy`（可探索 `cem`） |
| 长度 | `train_iters=1500`（A800 上通常约 1–3h/run，视超参） |

---

## 环境（先做一次）

```bash
cd examples/pendulum_world_model
./scripts/prepare_env.sh
```

无需外部数据集（在线交互采样）。

---

## 启动

```bash
# 在仓库根目录
./scripts/run.sh campaigns/pendulum_world_model.yaml
less records/pendulum_world_model/status.md
./scripts/aea.sh stop --campaign campaigns/pendulum_world_model.yaml
```

---

## 可探索超参（whitelist）

`lr`, `model_lr`, `batch_size`, `train_iters`, `model_epochs`, `ensemble_size`, `hidden`, `rollout_horizon`, `model_rollouts`, `real_ratio`, `collect_steps`, `gamma`, `tau`, `cem_pop`, `cem_elite`, `cem_iters`, `planner`, `grad_clip`

常见探索：加长 `rollout_horizon`、调 `real_ratio`、`planner=cem`、加大 `ensemble_size` / `hidden`。

---

## 产出

- Campaign：`records/pendulum_world_model/`
- Run：`examples/pendulum_world_model/runs/<id>/metrics.jsonl`（每 iter `eval_return` / `model_nll`）
