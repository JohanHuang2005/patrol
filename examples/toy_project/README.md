# toy_project

Minimal Experiment-skill demo (`score`, whitelist `lr/width/steps`).

```bash
# 外层推荐：
./scripts/patrol.sh supervise start --skill experiment --project-root examples/toy_project \
  --text "监督 examples/toy_project，提高 score，干跑"
# 人审后：--approve --daemon；查进度用 supervise report

# 或底层 plan start：
./scripts/patrol.sh plan start --skill experiment --project-root examples/toy_project \
  --text "监督 examples/toy_project，提高 score"
# 默认 gpus=[] = 任意空闲 GPU；需要限制时再写 gpus=[0]
```
