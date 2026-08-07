# Occupancy-Energy V2 监督任务模板

真实离线 RL（BC / SAC / MOPO）监督模板。项目根在 **patrol 仓库外**，请替换占位符：

- `<PROJECT_ROOT>` — 含 `patrol.project.yaml` 的实验项目根
- `<PLAN_DOC>` — 可选：你的实验计划文档路径
- `<PATROL_ROOT>` — 本仓库根（含 `scripts/patrol.sh`）

## 推荐 NL（干跑验收）

```
监督 <PROJECT_ROOT>，干跑，提高 eval_return，探索 whitelist 内 SAC 超参，空闲 GPU 自动选卡
```

## 推荐 NL（正式探索）

```
监督 <PROJECT_ROOT>，提高 eval_return，探索 algo.bc_loss_weight algo.actor_lr algo.critic_lr algo.gamma algo.batch_size algo.target_entropy，每 15 分钟巡逻，长跑
```

## 预期 plan 字段

| 字段 | 预期值 |
|------|--------|
| project_root | `<PROJECT_ROOT>` |
| objective.primary_metric | `eval_return` |
| objective.higher_is_better | `true` |
| whitelist | 见 `<PROJECT_ROOT>/patrol.project.yaml` |

## 环境说明（按你的实验室填写）

- 解释器 / launch：以项目 `patrol.project.yaml` 的 `launch.command` 为准
- 只读树：若需禁止 Agent 写入，设置 `PATROL_FORBIDDEN_WRITE_PREFIXES=/path/to/read_only_tree`
- 产物：通常写在 `<PROJECT_ROOT>/runs/`

## 推荐路径

在 Cursor/Codex/Claude 中用自然语言描述目标（Agent 加载 `patrol-caller`），或 CLI：

```bash
cd <PATROL_ROOT>
./scripts/patrol.sh supervise start --text "监督 <PROJECT_ROOT>，干跑，提高 eval_return" \
  --project-root <PROJECT_ROOT>
# 人审 whitelist / seed / gpus 后：
./scripts/patrol.sh plan approve --session <id>
./scripts/patrol.sh run tick --session <id> --no-pi
```
