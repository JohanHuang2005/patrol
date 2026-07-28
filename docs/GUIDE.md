# auto-experiment-agentic 使用指南

**一个入口**：`./scripts/run.sh <campaign.yaml>`  
启动后开始计时；每个 `patrol.interval_sec`：先 ops 刷新，再唤醒 **Pi** 读状态、处理问题或改 whitelist 超参开新 run。

---

## 一句话

写好实验项目（CONTRACT）+ campaign → `./scripts/run.sh …` → Pi 按周期值班 → 产物在 `records/<campaign>/`。

---

## 启动（只有这一个）

```bash
cd /path/to/auto-experiment-agentic   # 本仓库根目录

# 长训监督任务（任选其一）
./scripts/run.sh campaigns/cifar100_resnet.yaml        # CV：CIFAR-100
./scripts/run.sh campaigns/etth1_forecast.yaml         # 时序：ETTh1
./scripts/run.sh campaigns/pendulum_world_model.yaml   # 世界模型：Pendulum

# 看状态（以 etth1 为例）
less records/etth1_forecast/status.md
screen -r aea_etth1_forecast   # 需 export SCREENDIR=$HOME/.screen

# 停止
./scripts/aea.sh stop --campaign campaigns/etth1_forecast.yaml
```
```text
./scripts/run.sh <campaign.yaml>
        │  后台 screen：aea_<name>
        ▼
  loop every patrol.interval_sec:
        ops tick（填 GPU / 刷 metrics）
        → 唤醒 Pi（持锁；忙则 SKIPPED）
        → sleep
```

训练空窗只有 train 进程在跑，**不耗 token**。Pi 忙时跳过本轮，不并行。

> `aea tick` / `patrol-once` 是 **Pi skill / 调试** 用，不是人的启动方式。  
> 旧脚本 `pi_patrol.sh` 已重定向到 `run.sh`。

---

## 角色

| 角色 | 干什么 |
|------|--------|
| **`run.sh` 定时器** | 唯一值班环：周期 = `patrol.interval_sec` |
| **Pi agent** | 唯一会思考的主体 |
| **AEA** | Pi 的实验室 skill：`aea_tick` / `aea_enqueue` / … |
| **实验项目** | 真正训练（`aea.project.yaml`） |
| **Campaign** | GPU、预算、白名单、种子队列、巡逻周期 |

---

## 推荐任务

| 任务 | 文档 | 何时用 |
|------|------|--------|
| **CIFAR-100 WRN** | [CIFAR100_RESNET.md](CIFAR100_RESNET.md) | CV 长训：数小时/run，白名单调参 |
| **ETTh1 预报** | [ETTH1_FORECAST.md](ETTH1_FORECAST.md) | 时序长训：`val_mse`↓（Informer/ETDataset） |
| **Pendulum 世界模型** | [PENDULUM_WORLD_MODEL.md](PENDULUM_WORLD_MODEL.md) | MBRL：PETS/MBPO 风格，`eval_return`↑ |
| MNIST CNN | [MNIST_CNN.md](MNIST_CNN.md) | 太快，仅契约冒烟 |
| toy_project | — | 假目标，秒级流程 |

接自己的实验：抄 `examples/cifar100_resnet/`（或 etth1 / pendulum）→ 改 `aea.project.yaml` → 保证写 `metrics.jsonl` → 写 campaign（`project_root` 建议相对仓库根，如 `examples/...`）→ **`./scripts/run.sh`**。格式见 [CONTRACT.md](CONTRACT.md)。

---

## 目录

```text
auto-experiment-agentic/
├── scripts/run.sh                 ← 唯一启动入口
├── scripts/aea.sh                 ← stop / status /（Pi 内部）tick·enqueue
├── examples/cifar100_resnet/      ← CV 长训
├── examples/etth1_forecast/       ← 时序长训
├── examples/pendulum_world_model/ ← 世界模型长训
├── examples/mnist_cnn/            ← 短训冒烟
├── campaigns/                     ← 值班表
├── docs/                          ← 说明
└── records/<campaign>/            ← 状态 + 报告 + Pi 对话（本地生成，不入库）
```

---

## Campaign 要点

- `gpus` / `budgets` / `seed_queue` / `explore.whitelist`
- `patrol.interval_sec`：值班周期（CIFAR 默认 **900s**）
- `patrol.timeout_sec`：单次 Pi 最长思考时间
- `gpus`：训练并行度（填满空闲卡）；本地 LLM 并发建议 ≤4
- LLM：**仅 local-8012 四个模型**（无 Copilot）
- `adapter: generic` 或 `gtt`

---

## 产出（`records/<campaign>/`）

| 文件 | 用途 |
|------|------|
| `status.md` | 人读巡检 |
| `state.json` | 调度真相 |
| `patrol.log` | 值班进程日志 |
| `ticks.jsonl` | ops 审计 |
| `decisions.jsonl` | 入队决策 |
| `llm_chat.log` | Pi 对话 + SKIPPED |
| `token_usage.jsonl` | 每次巡逻的 token 明细 |
| `token_usage_summary.json` | campaign 累计 token（按模型） |
| `pi_agent.lock` | 忙锁 |

---

## 硬边界

1. 只改 whitelist 配置（`aea_enqueue`）  
2. 新尝试 = 新 run 目录；不中途 kill+relaunch  
3. **`max_runs` / `max_llm_calls` / `max_wall_hours` 为人设、启动时冻结进 `state.json`；Agent 改 campaign YAML 无效**  
4. 思考只发生在 Pi 被成功唤醒时  

---

## FAQ

**Q：为什么以前 tick 了也不唤醒 Pi？**  
A：`tick` 只运维。必须用 `./scripts/run.sh` 挂上定时器。

**Q：screen -ls 看不到？**  
A：`export SCREENDIR=$HOME/.screen`。

**Q：launch blocked: max_runs？**  
A：预算用尽。由**人**改高 `campaigns/<name>.yaml` 的 `budgets` 后，必须清 `records/<name>/state.json`（或删掉其中的 `frozen_budgets`）再开；Agent 改 YAML 不会解锁。

---

## 相关文档

- [CIFAR100_RESNET.md](CIFAR100_RESNET.md) — CV 长训  
- [ETTH1_FORECAST.md](ETTH1_FORECAST.md) — 时序长训  
- [PENDULUM_WORLD_MODEL.md](PENDULUM_WORLD_MODEL.md) — 世界模型长训  
- [CONTRACT.md](CONTRACT.md) — 项目契约  
- [MNIST_CNN.md](MNIST_CNN.md) — 短训冒烟（可选）  
- [LONG_TASK_SIM.md](LONG_TASK_SIM.md) — 流程压缩模拟  
- [README.md](README.md) — 索引  
