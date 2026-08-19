# 适配指南（把你的项目 / skill 接到 patrol）

> 别紧张：**多数情况不用改训练算法**，也不用把整个仓库推倒重来。  
> 常见路径是「加一个小契约文件 + 训练能读 overrides、写 metrics」——玩具项目 `examples/toy_project` 就是最小样板。

总入口：[../README.md](../README.md) / [../README.zh-CN.md](../README.zh-CN.md)。  
契约细节：[CONTRACT.md](CONTRACT.md)。Skill 插件：[CONTRIBUTING.md](CONTRIBUTING.md)。通知：[mcp.md](mcp.md)。

---

## 你属于哪一种？

| 场景 | 你要做什么 | 难度 |
|------|------------|------|
| **A. 用内置 `experiment` 监督现有训练** | 给项目加 `patrol.project.yaml`，launch 读 `overrides.txt`、写 `metrics.jsonl` | 低 |
| **B. 写自己的 skill** | 拷贝 `examples/external_skill_stub`，改名字与 `on_tick` | 低～中 |
| **C. 只要把服务器文件弄到桌面** | 用内置 `download` skill，几乎不用改代码 | 很低 |
| **D. 大仓目录很乱** | 不必整个搬家：指定一个「监督根目录」放契约与 runs 即可 | 看仓而定 |

下面按 A → B 展开。读完仍困惑，先跑通 `examples/toy_project` 干跑，再对照改自己的项目。

---

## A. 用 `experiment` 监督你的训练（最常见）

### 目标心智

patrol **不是**新的训练框架。它只是：

1. 按你的白名单起几次实验；
2. 读你写下的指标；
3. 空闲 GPU 时再试下一组配置；
4. 停下来后（可选）通知你。

训练怎么算 loss、用什么框架，仍然是你的事。

### 最小改动清单（通常 3 步）

1. **在项目根（或你指定的监督根）放 `patrol.project.yaml`**  
   - `primary_metric` / `higher_is_better`  
   - `whitelist`：允许自动改的超参名（如 `lr`、`width`）  
   - `launch.command`：怎么启动一次 run（占位符 `{run_dir}`、`{overrides_file}`、`{gpu}`…）

2. **启动脚本读 `overrides.txt`**  
   - 每行 `key=value`（patrol 写入）  
   - 没有的键用你的默认值

3. **训练过程写 `metrics.jsonl`**  
   - 每行一个 JSON，至少包含主指标字段，例如 `{"step": 10, "score": 0.42}`  
   - 建议同时打日志；用 `done_markers` / `fail_markers` 帮助判结束

完整字段与示例：[CONTRACT.md](CONTRACT.md)。可抄 `examples/toy_project/`。

### 目录可以长这样（不必重构整仓）

```text
my_train_repo/                 # 也可以是子目录 my_train_repo/patrol_root/
  patrol.project.yaml          # 必需
  scripts/run_one.py           # 或 yaml 里写的任意命令
  runs/                        # 每次试验一个子目录（可配置名）
    <run_id>/
      overrides.txt
      metrics.jsonl
      train.log
```

**大仓适配建议（放心，不用大搬家）：**

- 在现有仓库里**新建一个子目录**当 `project_root`（只放契约 + 包装脚本），训练代码用相对路径或环境变量指回原处。  
- 或保持算法仓不动，包装脚本 `cd` 到原入口再 `python -m ...`。  
- `runs/` 可以放在大容量盘，只要 yaml 里 `runs_root` 指对。

### 聊天怎么开

```text
监督 /path/to/my_project，提高 val_acc
```

干跑（不真占 GPU、指标占位）可加「干跑」。确认短计划后再批准。日常看 `report.md`；说「停止」后可收 Teams / 收件箱通知（需配置，见 [mcp.md](mcp.md)）。

### `experiment` 会替你管什么

- 硬件空闲门槛、探索节奏、预算默认值（在 skill 的 `defaults.py`）  
- 只允许改白名单；连续同方向变差会要求换方向  
- 结束通知卡片上的 **Goal / Metric / Best**（`enrich_notify`）

你一般**不用改 patrol 源码**。

---

## B. 写自己的 skill（客户插件）

### 放心声明

- 类名以 `Skill` 结尾，实现几个钩子即可被发现。  
- **`enrich_notify` 是可选的**：不写也能加载；只有你想自定义 Teams 摘要时才加。  
- 同名外部 skill **覆盖**内置——方便在自己机器上试改，而不用 fork 整个 patrol。

### 30 秒骨架

```text
~/.patrol/skills/my-tune/
  skill.py      # 必需
  SKILL.md      # 可选，给人看
```

模板：[../examples/external_skill_stub/](../examples/external_skill_stub/)。

发现方式（任选）：

```bash
ln -sfn /path/to/my-tune ~/.patrol/skills/my-tune
# 或
export PATROL_SKILL_PATHS=$HOME/my-skills
# 或
./scripts/patrol.sh --skill-path /path/to/parent skills
```

聊天：

```text
用我的 my-tune skill，监督 /path/to/project，优化 score、val_acc
```

### 必做钩子 vs 可选

| 钩子 | 必须？ | 干什么 |
|------|--------|--------|
| `describe` / `draft_config` / `validate_config` | 是 | 名字、起草计划、批准前检查 |
| `on_tick` | 是 | 每次唤醒做什么 |
| `briefing` / `report_section` / `triggers` / `tools` | 是 | 给内层 Agent / 报告用（可先写短字符串） |
| `enrich_notify` | **否** | 返回 `facts` / `summary_bits` 丰富结束通知 |

核心发现逻辑对旧插件友好：缺 `enrich_notify` 仍会注册。

### 若 skill 是「监督实验」类

可参考内置 `experiment`：在 `draft_config` 里填 `project_root`、`objective`、`whitelist`、`seed`；`on_tick` 里调 Engine，或自己读 `metrics.jsonl`。策略默认值放在 skill 包内，**不要**写进 `src/patrol/*.py`。

### 若 skill 是「传文件」类

看 `download`：结束通知通常不必塞实验指标——`enrich_notify` 直接 `return {}` 即可。

---

## C. 通知（可选）

stop 后无 `running`/`quiet` 任务 → 发 `workloads_drained`。  
打满 `max_wakeups` / `max_wall_hours` → **立刻**发 `max_wakeups` / `max_wall_hours`（不等 drain；在飞任务仍会写在卡片的 active runs 里）。

- Teams：配 `PATROL_NOTIFY_TEAMS_WEBHOOK_URL`（见 [mcp.md](mcp.md)）  
- 本地收件箱：默认 `~/.patrol/notify_inbox.jsonl`  
- 卡片文案：由**当前 session 绑定的 skill** 决定（experiment 带最优结果；download 保持简洁）

先 `notify test` 验证通路，再跑真任务。

---

## D. 自检清单

- [ ] `./scripts/patrol.sh skills` 能看到你的 skill（若用了外部包）  
- [ ] 项目根有 `patrol.project.yaml`，`launch` 能单独跑通一次  
- [ ] 一次 run 目录里出现 `metrics.jsonl` 且含主指标  
- [ ] 聊天 start → 短计划合理 → approve → report 有行  
- [ ] （可选）`notify test` / stop 后 Teams 或 inbox 有消息  

卡住时：[TROUBLESHOOTING.md](TROUBLESHOOTING.md)。

---

## 版本说明

本指南对应 **v4.1** 行为：Original brief 进值班、队列堆积不 supersede、enqueue 不合并 parent overrides、`patrol_queue_cancel`；打满 `max_wakeups` / `max_wall_hours` 立即通知（不等 drain）。  
历史线：v1 最终 `v1.6` · v2 最终 `v2.2` · v3 最终 `v3.2` · v4 首发 `v4.0` · **v4.1** budget-stop notify。
