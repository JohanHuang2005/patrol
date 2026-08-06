# Occupancy-Energy V2 监督任务模板

真实离线 RL（BC / SAC / GTT-MOPO）监督模板。项目根在 AEA 仓库外：

`/home/huangyouhan/projects/gtt-occ-aea/aea_project`

完整实验计划见：

`/home/huangyouhan/projects/gtt-occ-aea/plans/occupancy_sac_mopo_plan.md`

## 推荐 NL（干跑验收）

```
监督 /home/huangyouhan/projects/gtt-occ-aea/aea_project，干跑，提高 eval_return，探索 whitelist 内 SAC 超参，空闲 GPU 自动选卡
```

## 推荐 NL（正式 SAC 探索）

```
监督 /home/huangyouhan/projects/gtt-occ-aea/aea_project，提高 eval_return，探索 algo.bc_loss_weight algo.actor_lr algo.critic_lr algo.gamma algo.batch_size algo.target_entropy，每 15 分钟巡逻，长跑
```

## 预期 plan 字段

| 字段 | 预期值 |
|------|--------|
| project_root | `/home/huangyouhan/projects/gtt-occ-aea/aea_project` |
| objective.primary_metric | `eval_return` |
| objective.higher_is_better | `true` |
| whitelist | 见 `aea.project.yaml`（SAC 优先子集） |

## 环境说明

- 解释器：mentor `/home/wangwenxuan/GTTworkspace/.venv`（launch 脚本写死，禁止 `uv sync`）
- 可写源码：`/home/huangyouhan/projects/gtt-occ-aea/checkout/`
- 数据/ckpt：`/media/wangwenxuan/GTTWorkspaceState/{datasets,checkpoints}`（symlink）
- 产物：`aea_project/runs/` + `gtt-occ-aea/runtime/`；不得写入 `/home/wangwenxuan/`

## 推荐路径

```bash
cd /home/huangyouhan/projects/auto-experiment-agentic
./scripts/aea.sh supervise start --text "监督 /home/huangyouhan/projects/gtt-occ-aea/aea_project，干跑，提高 eval_return" \
  --project-root /home/huangyouhan/projects/gtt-occ-aea/aea_project
# 人审 whitelist / seed / gpus 后：
./scripts/aea.sh plan approve --session <id>
./scripts/aea.sh run tick --session <id> --no-pi
```
