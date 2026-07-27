# 长任务监督模拟

用**加长的玩具训练 + 多轮 ops + 忙锁跳过**，在本机几分钟内走完「过夜巡逻」同构流程（不强制每次都打满 Pi，避免长时间占 LLM）。

对应可执行脚本：`scripts/sim_long_task.sh`  
Campaign：`campaigns/examples/long_task_sim.yaml`  
产物：`records/long_task_sim/`

---

## 模拟对应真实过夜的什么

| 模拟步骤 | 真实过夜 |
|----------|----------|
| `aea tick` 启动长 run | 第一次巡逻前/中的 ops：填 GPU、记下 `run_dir` |
| 等待 `metrics.jsonl` / `status.json=done` | 训练自行跑完（真实可能数十分钟～数小时） |
| 写入假 `pi_agent.lock` 再 `patrol-once` | 上一轮 Pi 未结束 → **SKIPPED** |
| `aea enqueue` + `tick` | Pi 思考后调用 `aea_enqueue` 再 `aea_tick` |
| 第二轮跑完、写 `SIMULATION.md` | 你回来看 `status.md` / `llm_chat.log` |

可选：脚本末尾加 `RUN_PI=1` 真唤醒一次 Pi（需 8012 可用，较慢）。

---

## 怎么跑

```bash
cd /home/huangyouhan/projects/auto-experiment-agentic
./scripts/sim_long_task.sh

# 可选：最后真跑一轮 Pi patrol
RUN_PI=1 ./scripts/sim_long_task.sh
```

看结果：

```bash
less records/long_task_sim/SIMULATION.md
less records/long_task_sim/status.md
less records/long_task_sim/llm_chat.log
```

---

## 时间线（脚本实际行为）

```text
T0  清空 records/long_task_sim，加载 long_task_sim.yaml
T1  tick① → launch baseline（steps 较多，模拟「长训」）
T2  轮询 run_dir，直到 status=done（中途可再 tick 盯梢）
T3  后台 sleep 占住 pid，写入 pi_agent.lock（伪造「Pi 仍在思考」）
T4  patrol-once → 必须 `skipped_busy`（不调真 Pi），写入 llm_chat.log
T5  杀占位进程、释放锁；enqueue 下一组 whitelist 配置；tick 启动子跑
T6  等待子跑结束；最终 tick；写 SIMULATION.md
```

注意：锁里的 `pid` 必须仍存活，否则 AEA 会当 stale lock 清掉并照常唤醒 Pi。

Campaign 默认：`max_runs: 3`，baseline `steps=80`；`patrol.interval_sec: 20` 仅作配置展示（本脚本用手动步骤驱动，不挂长 daemon）。

---

## 和真·Pi 巡逻的关系

真过夜请用：

```bash
./scripts/pi_patrol.sh campaigns/examples/long_task_sim.yaml --screen
# 或 GTT 长训：
./scripts/pi_patrol.sh campaigns/reacher_offline_long.yaml --screen
```

区别：真巡逻由定时器反复 `ops tick + pi -p`；本模拟把「长训等待 / 忙跳过 / 入队再训」压缩成一次可复现脚本，便于 demo 与回归。
